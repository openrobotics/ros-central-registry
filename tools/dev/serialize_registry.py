# Copyright 2026 Open Source Robotics Foundation, Inc.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""
Serialize a local dev workspace (created by //tools/dev:setup_workspace) into a
standalone Bazel Central Registry / ROS Central Registry directory:

    <output>/
      bazel_registry.json
      modules/
        <pkg>/
          metadata.json
          <version>/
            MODULE.bazel
            source.json
            overlay/...     (new files added on top of upstream)
            patches/...     (unified diffs against upstream commit)
        rosdep/
          ...
        rosdep-<key>/
          ...
        ros/
          <distro>.<release>.rcr.0/
            MODULE.bazel
            source.json

Usage:
    # Remote GitHub archive URLs (for publishing):
    bazel run //tools/dev:serialize_registry -- \\
        --workspace workspace_lyrical_release \\
        --output registry

    # Local file:// archives (for fast offline/local --registry=file:// testing):
    bazel run //tools/dev:serialize_registry -- \\
        --workspace workspace_lyrical_release \\
        --output registry \\
        --local-archives
"""

import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
from typing import Dict, List, Optional, Set, Tuple
from urllib.parse import urlparse

import requests

from tools.dev import recipes_lib as rl

DEFAULT_OUTPUT = "registry"
DEFAULT_RCR_REPO = "ros-infrastructure/ros-central-registry"
ARCHIVES_DIR = "_archives"

DATE_VERSIONED_PACKAGES = frozenset({
    "ros_core",
    "ros_base",
    "desktop",
    "perception",
    "simulation",
    "desktop_full",
})

_COPYRIGHT_HEADER = """# Copyright 2026 Open Source Robotics Foundation, Inc.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""

_SKIP_OVERLAY_SUFFIXES = (".rej", ".orig")
_SKIP_OVERLAY_NAMES = frozenset({"MODULE.bazel", "MODULE.bazel.lock", ".DS_Store"})

_SINGLE_VERSION_OVERRIDE_RE = re.compile(
    r'single_version_override\s*\(([^)]*)\)',
    re.DOTALL,
)
_LOCAL_PATH_OVERRIDE_RE = re.compile(
    r'local_path_override\s*\(\s*module_name\s*=\s*"([^"]+)"\s*,\s*path\s*=\s*"([^"]+)"\s*,?\s*\)',
)
_MODULE_CALL_RE = re.compile(r'(module\s*\([^)]*\))', re.DOTALL)
_BAZEL_DEP_CALL_RE = re.compile(r'bazel_dep\s*\(([^)]*)\)', re.DOTALL)
_PKG_XML_VERSION_RE = re.compile(r"<version>\s*([^<\s]+)\s*</version>")


@dataclass(frozen=True)
class ArchiveInfo:
    url: str
    strip_prefix: str
    integrity: str


def sri_sha256_bytes(data: bytes) -> str:
    """Compute a Bazel SRI integrity string ('sha256-<base64>') for raw bytes."""
    return "sha256-" + base64.b64encode(hashlib.sha256(data).digest()).decode()


def sri_sha256_file(path: Path) -> str:
    """Compute a Bazel SRI integrity string ('sha256-<base64>') for a file."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return "sha256-" + base64.b64encode(h.digest()).decode()


def _numeric_aware_key(text: str) -> Tuple:
    return tuple(int(p) if i % 2 else p for i, p in enumerate(re.split(r"(\d+)", text)))


def version_sort_key(version: str) -> Tuple[Tuple, int, int]:
    """Numeric-aware sort key matching RCR metadata.json conventions."""
    parts = version.split(".")
    if len(parts) >= 2 and parts[-2] == "rcr" and parts[-1].isdigit():
        return (_numeric_aware_key(".".join(parts[:-2])), 1, int(parts[-1]))
    return (_numeric_aware_key(version), 0, -1)


def parse_single_version_overrides(text: str) -> Dict[str, str]:
    """Extract {module_name: version} from single_version_override() calls."""
    pins: Dict[str, str] = {}
    for m in _SINGLE_VERSION_OVERRIDE_RE.finditer(text):
        body = m.group(1)
        name_m = re.search(r'module_name\s*=\s*"([^"]+)"', body)
        ver_m = re.search(r'version\s*=\s*"([^"]+)"', body)
        if name_m and ver_m:
            pins[name_m.group(1)] = ver_m.group(1)
    return pins


def parse_local_path_overrides(module_text: str) -> Dict[str, str]:
    """Extract {module_name: path} from local_path_override() calls."""
    return {m.group(1): m.group(2) for m in _LOCAL_PATH_OVERRIDE_RE.finditer(module_text)}


def rewrite_module_dot_bazel(
    text: str,
    module_version: str,
    dep_versions: Dict[str, str],
) -> str:
    """
    Rewrite a MODULE.bazel file for registry publication:
    - Set `version = "<module_version>"` inside `module(...)`.
    - For every `bazel_dep(name = "<dep>", ...)`, set or insert `version = "<ver>"`
      from `dep_versions` when `<dep>` is present in `dep_versions`.
    """
    def _rewrite_module_call(match: re.Match) -> str:
        block = match.group(1)
        if re.search(r'\bversion\s*=\s*"[^"]*"', block):
            return re.sub(
                r'(\bversion\s*=\s*)"[^"]*"',
                rf'\1"{module_version}"',
                block,
                count=1,
            )
        return re.sub(
            r'(\bname\s*=\s*"[^"]*",?)',
            rf'\1\n    version = "{module_version}",',
            block,
            count=1,
        )

    def _rewrite_dep_call(match: re.Match) -> str:
        full = match.group(0)
        body = match.group(1)
        name_m = re.search(r'\bname\s*=\s*"([^"]+)"', body)
        if not name_m:
            return full
        dep = name_m.group(1)
        if dep not in dep_versions:
            return full
        ver = dep_versions[dep]
        if re.search(r'\bversion\s*=\s*"[^"]*"', body):
            new_body = re.sub(r'(\bversion\s*=\s*)"[^"]*"', rf'\1"{ver}"', body, count=1)
            return f"bazel_dep({new_body})"
        # Insert version right after name = "<dep>" (single-line or multi-line).
        if "\n" in body:
            new_body = re.sub(
                r'(\bname\s*=\s*"[^"]*",?)',
                lambda nm: (
                    nm.group(1) if nm.group(1).endswith(",") else nm.group(1) + ","
                ) + f'\n    version = "{ver}",',
                body,
                count=1,
            )
        else:
            new_body = re.sub(
                r'(\bname\s*=\s*"[^"]*")',
                rf'\1, version = "{ver}"',
                body,
                count=1,
            )
        return f"bazel_dep({new_body})"

    out = _MODULE_CALL_RE.sub(_rewrite_module_call, text, count=1)
    out = _BAZEL_DEP_CALL_RE.sub(_rewrite_dep_call, out)
    return out


def archive_url_and_prefix(remote_url: str, sha: str) -> Tuple[str, str]:
    """
    Compute (archive_url, root_strip_prefix) for a git remote URL and commit SHA.
    Supports GitHub and GitLab hosts.
    """
    parsed = urlparse(remote_url)
    host = parsed.netloc
    path = parsed.path.strip("/").removesuffix(".git")
    parts = path.split("/")
    if not host or len(parts) < 2:
        raise ValueError(f"cannot derive archive URL from git remote: {remote_url}")
    repo_name = parts[-1]
    if host == "github.com":
        return f"https://github.com/{parts[0]}/{repo_name}/archive/{sha}.tar.gz", f"{repo_name}-{sha}"
    if "gitlab" in host:
        return f"https://{host}/{path}/-/archive/{sha}/{repo_name}-{sha}.tar.gz", f"{repo_name}-{sha}"
    raise ValueError(f"unsupported git host for remote archive URLs: {remote_url}")


def strip_patch_subpath(diff_text: str, subpath: str) -> str:
    """
    Rewrite unified diff paths from repo-relative (`a/<subpath>/...`) to
    package-relative (`a/...`) so `patch_strip = 1` applies inside `subpath`.
    """
    if not diff_text or subpath in ("", "."):
        return diff_text
    prefix = subpath.strip("/") + "/"
    out_lines: List[str] = []
    for line in diff_text.splitlines(keepends=True):
        if line.startswith("diff --git "):
            line = line.replace(f" a/{prefix}", " a/", 1).replace(f" b/{prefix}", " b/", 1)
        elif line.startswith("--- a/" + prefix):
            line = "--- a/" + line[len("--- a/" + prefix):]
        elif line.startswith("+++ b/" + prefix):
            line = "+++ b/" + line[len("+++ b/" + prefix):]
        elif line.startswith("rename from " + prefix):
            line = "rename from " + line[len("rename from " + prefix):]
        elif line.startswith("rename to " + prefix):
            line = "rename to " + line[len("rename to " + prefix):]
        out_lines.append(line)
    return "".join(out_lines)


def package_xml_version(pkg_dir: Path) -> str:
    """Read `<version>` from `<pkg_dir>/package.xml`."""
    pkg_xml = pkg_dir / "package.xml"
    if not pkg_xml.exists():
        return "0.0.0"
    m = _PKG_XML_VERSION_RE.search(pkg_xml.read_text(errors="replace"))
    return m.group(1) if m else "0.0.0"


def upstream_files_at_pin(repo_dir: Path, pin: str, subpath: str) -> Set[str]:
    """
    Set of POSIX paths relative to `subpath` that existed in git tree `pin`.
    """
    cmd = ["ls-tree", "-r", "--name-only", pin]
    if subpath not in ("", "."):
        cmd += ["--", subpath]
    r = rl.git(repo_dir, *cmd, check=False)
    if r.returncode != 0:
        return set()
    prefix = "" if subpath in ("", ".") else subpath.strip("/") + "/"
    files: Set[str] = set()
    for line in r.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        if prefix and line.startswith(prefix):
            files.add(line[len(prefix):])
        elif not prefix:
            files.add(line)
    return files


def extract_package_overlay_and_patch(
    repo_dir: Path,
    pin: str,
    subpath: str,
) -> Tuple[Dict[str, bytes], str]:
    """
    Extract (overlay_files, patch_text) for a package at `subpath` inside `repo_dir`
    relative to upstream commit `pin`.
    - `overlay_files`: {rel_posix_path: bytes} for files not in `pin` (excluding MODULE.bazel).
    - `patch_text`: unified diff (package-relative, patch_strip=1) for upstream files
      modified or deleted relative to `pin`.
    """
    pkg_dir = repo_dir if subpath in ("", ".") else repo_dir / subpath
    upstream = upstream_files_at_pin(repo_dir, pin, subpath)

    overlay: Dict[str, bytes] = {}
    for root, dirs, files in os.walk(pkg_dir):
        dirs[:] = sorted(d for d in dirs if d != ".git")
        for fname in sorted(files):
            if fname in _SKIP_OVERLAY_NAMES or fname.endswith(_SKIP_OVERLAY_SUFFIXES):
                continue
            fpath = Path(root) / fname
            rel = fpath.relative_to(pkg_dir).as_posix()
            if rel not in upstream:
                overlay[rel] = fpath.read_bytes()

    diff_cmd = ["diff", "--binary", "--diff-filter=MDT", pin, "--"]
    diff_cmd.append("." if subpath in ("", ".") else subpath)
    diff_res = rl.git(repo_dir, *diff_cmd, check=False)
    patch_text = strip_patch_subpath(diff_res.stdout, subpath) if diff_res.returncode == 0 else ""
    return overlay, patch_text


def create_deterministic_dir_tarball(src_dir: Path, dest_tar_gz: Path, prefix: str) -> str:
    """Create a deterministic .tar.gz of `src_dir` under `prefix/` and return its SRI hash."""
    dest_tar_gz.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(dest_tar_gz, "w:gz", format=tarfile.GNU_FORMAT) as tf:
        for root, dirs, files in os.walk(src_dir):
            dirs[:] = sorted(d for d in dirs if d != ".git")
            for fname in sorted(files):
                fpath = Path(root) / fname
                if fpath.is_symlink():
                    continue
                rel = fpath.relative_to(src_dir).as_posix()
                ti = tf.gettarinfo(str(fpath), arcname=f"{prefix}/{rel}")
                ti.uid = 0
                ti.gid = 0
                ti.uname = ""
                ti.gname = ""
                ti.mtime = 0
                with open(fpath, "rb") as fh:
                    tf.addfile(ti, fh)
    return sri_sha256_file(dest_tar_gz)


def create_empty_tarball(dest_tar_gz: Path) -> str:
    """Create a deterministic empty .tar.gz and return its SRI hash."""
    dest_tar_gz.parent.mkdir(parents=True, exist_ok=True)
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz", format=tarfile.GNU_FORMAT):
        pass
    dest_tar_gz.write_bytes(buf.getvalue())
    return sri_sha256_bytes(buf.getvalue())


def create_git_archive_tarball(repo_dir: Path, pin: str, dest_tar_gz: Path, prefix: str) -> str:
    """Create a .tar.gz from `git archive <pin>` and return its SRI hash."""
    dest_tar_gz.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["git", "-C", str(repo_dir), "archive", "--format=tar.gz", f"--prefix={prefix}/", "-o", str(dest_tar_gz), pin],
        check=True,
        capture_output=True,
    )
    return sri_sha256_file(dest_tar_gz)


def fetch_url_integrity(url: str, session: Optional[requests.Session] = None) -> str:
    """Download `url` and return its Bazel SRI sha256 integrity hash."""
    getter = session.get if session is not None else requests.get
    resp = getter(url, timeout=180, stream=True)
    resp.raise_for_status()
    h = hashlib.sha256()
    for chunk in resp.iter_content(chunk_size=65536):
        if chunk:
            h.update(chunk)
    return "sha256-" + base64.b64encode(h.digest()).decode()


def write_module_version(
    registry_dir: Path,
    module_name: str,
    version: str,
    module_dot_bazel: str,
    archive: ArchiveInfo,
    overlay: Optional[Dict[str, bytes]] = None,
    patch_text: str = "",
    homepage: str = "",
    repository: Optional[List[str]] = None,
) -> Path:
    """
    Write `modules/<module_name>/<version>/` (`MODULE.bazel`, `source.json`,
    optional `overlay/` and `patches/`) and update `modules/<module_name>/metadata.json`.
    """
    mod_root = registry_dir / "modules" / module_name
    ver_dir = mod_root / version
    if ver_dir.exists():
        shutil.rmtree(ver_dir)
    ver_dir.mkdir(parents=True, exist_ok=True)

    (ver_dir / "MODULE.bazel").write_text(module_dot_bazel)

    source: dict = {
        "integrity": archive.integrity,
        "url": archive.url,
    }
    if archive.strip_prefix:
        source["strip_prefix"] = archive.strip_prefix

    if overlay:
        overlay_hashes: Dict[str, str] = {}
        for rel in sorted(overlay):
            dest = ver_dir / "overlay" / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(overlay[rel])
            overlay_hashes[rel] = sri_sha256_bytes(overlay[rel])
        source["overlay"] = overlay_hashes

    if patch_text:
        patch_name = "0001-rcr.patch"
        patch_path = ver_dir / "patches" / patch_name
        patch_path.parent.mkdir(parents=True, exist_ok=True)
        patch_bytes = patch_text.encode("utf-8")
        patch_path.write_bytes(patch_bytes)
        source["patch_strip"] = 1
        source["patches"] = {patch_name: sri_sha256_bytes(patch_bytes)}

    (ver_dir / "source.json").write_text(json.dumps(source, indent=4) + "\n")

    metadata_path = mod_root / "metadata.json"
    if metadata_path.exists():
        metadata = json.loads(metadata_path.read_text())
    else:
        metadata = {
            "homepage": homepage or f"https://github.com/{DEFAULT_RCR_REPO}",
            "maintainers": [],
            "repository": repository or [],
            "versions": [],
            "yanked_versions": {},
        }
    if version not in metadata["versions"]:
        metadata["versions"].append(version)
        metadata["versions"].sort(key=version_sort_key)
    metadata_path.write_text(json.dumps(metadata, indent=4) + "\n")
    return ver_dir


def render_umbrella_ros_module(
    ros_version: str,
    ros_pkg_versions: Dict[str, str],
    rosdep_versions: Dict[str, str],
) -> str:
    """Render the umbrella `ros` module's MODULE.bazel pinning every serialized module."""
    lines = [
        _COPYRIGHT_HEADER.rstrip("\n"),
        "",
        "module(",
        '    name = "ros",',
        f'    version = "{ros_version}",',
        '    bazel_compatibility = [">=7.2.1"],',
        ")",
        "",
        "# Rosdep proxies",
    ]
    for name in sorted(rosdep_versions):
        lines.append(f'bazel_dep(name = "{name}", version = "{rosdep_versions[name]}")')
    lines += ["", "# ROS packages"]
    for name in sorted(ros_pkg_versions):
        lines.append(f'bazel_dep(name = "{name}", version = "{ros_pkg_versions[name]}")')
    return "\n".join(lines) + "\n"


def _detect_rcr_ref(repo_root: Path) -> str:
    r = rl.git(repo_root, "rev-parse", "HEAD", check=False)
    if r.returncode == 0 and r.stdout.strip():
        return r.stdout.strip()
    return "main"


def _detect_rcr_repo(repo_root: Path) -> str:
    r = rl.git(repo_root, "remote", "get-url", "origin", check=False)
    if r.returncode == 0 and r.stdout.strip():
        url = r.stdout.strip()
        m = re.search(r"github\.com[:/]([^/]+/[^/]+?)(?:\.git)?$", url)
        if m:
            return m.group(1)
    return DEFAULT_RCR_REPO


def serialize_workspace(
    workspace: Path,
    output_dir: Path,
    repo_root: Path,
    distro: str,
    release: Optional[str] = None,
    rcr_ref: Optional[str] = None,
    rcr_repo: Optional[str] = None,
    rosdep_version: Optional[str] = None,
    local_archives: bool = False,
    only: Optional[Set[str]] = None,
    jobs: int = 16,
) -> Dict[str, str]:
    """
    Serialize `workspace` into a Bazel registry at `output_dir`.
    Returns {module_name: version} for every module written.
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    registry_json = output_dir / "bazel_registry.json"
    if not registry_json.exists():
        registry_json.write_text('{\n  "mirrors": []\n}\n')

    ws_module_path = workspace / "MODULE.bazel"
    if not ws_module_path.exists():
        raise FileNotFoundError(f"workspace MODULE.bazel not found: {ws_module_path}")

    local_overrides = parse_local_path_overrides(ws_module_path.read_text())

    # Collect third-party version pins from overrides.MODULE.bazel and vendored.MODULE.bazel.
    dep_versions: Dict[str, str] = {}
    for fname in ("overrides.MODULE.bazel", "vendored.MODULE.bazel"):
        fpath = workspace / fname
        if fpath.exists():
            dep_versions.update(parse_single_version_overrides(fpath.read_text()))

    # Partition local_path_override modules into ROS packages (under src/) vs rosdep/shims.
    ros_pkgs: Dict[str, Tuple[Path, str, str]] = {}  # pkg -> (repo_dir, repo_name, subpath)
    rosdep_mods: Dict[str, Path] = {}  # mod_name -> abs_dir
    src_root = (workspace / "src").resolve()

    for mod_name, rel_path in sorted(local_overrides.items()):
        abs_dir = (workspace / rel_path).resolve()
        if not (abs_dir / "MODULE.bazel").exists():
            continue
        if abs_dir.is_relative_to(src_root):
            if only is not None and mod_name not in only:
                continue
            rel_to_src = abs_dir.relative_to(src_root)
            repo_name = rel_to_src.parts[0]
            repo_dir = src_root / repo_name
            subpath = "." if len(rel_to_src.parts) == 1 else Path(*rel_to_src.parts[1:]).as_posix()
            ros_pkgs[mod_name] = (repo_dir, repo_name, subpath)
        else:
            rosdep_mods[mod_name] = abs_dir

    # Assign versions for every module in the registry.
    date_compact = release.replace("-", "") if release else ""
    effective_rosdep_ver = rosdep_version or (
        f"0.0.0.{date_compact}.rcr.0" if date_compact else "0.0.0.rcr.0"
    )
    rosdep_versions: Dict[str, str] = {m: effective_rosdep_ver for m in rosdep_mods}

    ros_pkg_versions: Dict[str, str] = {}
    for pkg, (repo_dir, _repo_name, subpath) in ros_pkgs.items():
        pkg_dir = repo_dir if subpath == "." else repo_dir / subpath
        if release and pkg in DATE_VERSIONED_PACKAGES:
            ros_pkg_versions[pkg] = f"{distro}.{release}.rcr.0"
        else:
            ros_pkg_versions[pkg] = f"{package_xml_version(pkg_dir)}.rcr.0"

    dep_versions.update(rosdep_versions)
    dep_versions.update(ros_pkg_versions)

    # Resolve repo pins & prepare one archive per ROS repository.
    needed_repos: Dict[str, Path] = {
        repo_name: repo_dir for (repo_dir, repo_name, _subpath) in ros_pkgs.values()
    }
    repo_pins: Dict[str, str] = {}
    repo_urls: Dict[str, str] = {}
    for repo_name, repo_dir in sorted(needed_repos.items()):
        state = rl.read_state(repo_dir)
        pin = state.get("pin")
        if not pin:
            pin = rl.git(repo_dir, "rev-parse", "HEAD").stdout.strip()
        repo_pins[repo_name] = pin
        remote_res = rl.git(repo_dir, "remote", "get-url", "origin", check=False)
        repo_urls[repo_name] = remote_res.stdout.strip() if remote_res.returncode == 0 else ""

    session = requests.Session()
    archives_dir = output_dir / ARCHIVES_DIR

    def _prepare_repo_archive(repo_name: str) -> Tuple[str, ArchiveInfo]:
        repo_dir = needed_repos[repo_name]
        pin = repo_pins[repo_name]
        if local_archives:
            prefix = f"{repo_name}-{pin}"
            tar_path = archives_dir / f"{prefix}.tar.gz"
            integrity = create_git_archive_tarball(repo_dir, pin, tar_path, prefix)
            return repo_name, ArchiveInfo(url=tar_path.resolve().as_uri(), strip_prefix=prefix, integrity=integrity)
        url, prefix = archive_url_and_prefix(repo_urls[repo_name], pin)
        integrity = fetch_url_integrity(url, session=session)
        return repo_name, ArchiveInfo(url=url, strip_prefix=prefix, integrity=integrity)

    repo_archives: Dict[str, ArchiveInfo] = {}
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for repo_name, info in pool.map(_prepare_repo_archive, sorted(needed_repos)):
            repo_archives[repo_name] = info

    # Write ROS package modules.
    written: Dict[str, str] = {}
    for pkg in sorted(ros_pkgs):
        repo_dir, repo_name, subpath = ros_pkgs[pkg]
        pkg_dir = repo_dir if subpath == "." else repo_dir / subpath
        pin = repo_pins[repo_name]
        base_arch = repo_archives[repo_name]
        strip_prefix = base_arch.strip_prefix if subpath == "." else f"{base_arch.strip_prefix}/{subpath}"
        overlay, patch_text = extract_package_overlay_and_patch(repo_dir, pin, subpath)
        rewritten_module = rewrite_module_dot_bazel(
            (pkg_dir / "MODULE.bazel").read_text(),
            ros_pkg_versions[pkg],
            dep_versions,
        )
        write_module_version(
            registry_dir=output_dir,
            module_name=pkg,
            version=ros_pkg_versions[pkg],
            module_dot_bazel=rewritten_module,
            archive=ArchiveInfo(url=base_arch.url, strip_prefix=strip_prefix, integrity=base_arch.integrity),
            overlay=overlay,
            patch_text=patch_text,
            homepage=repo_urls[repo_name].removesuffix(".git") if repo_urls[repo_name] else "",
        )
        written[pkg] = ros_pkg_versions[pkg]

    # Prepare RCR archive (once) for remote mode, or per-module tarballs for --local-archives.
    effective_rcr_ref = rcr_ref or _detect_rcr_ref(repo_root)
    effective_rcr_repo = rcr_repo or _detect_rcr_repo(repo_root)
    rcr_repo_name = effective_rcr_repo.split("/")[-1]
    rcr_remote_url = f"https://github.com/{effective_rcr_repo}/archive/{effective_rcr_ref}.tar.gz"
    rcr_remote_integrity: Optional[str] = None
    if not local_archives and rosdep_mods:
        rcr_remote_integrity = fetch_url_integrity(rcr_remote_url, session=session)

    # Write rosdep / rosdep-* / rosdep-shim-* modules.
    for mod_name in sorted(rosdep_mods):
        mod_dir = rosdep_mods[mod_name]
        mod_ver = rosdep_versions[mod_name]
        if local_archives:
            prefix = f"{mod_name}-{mod_ver}"
            tar_path = archives_dir / f"{prefix}.tar.gz"
            integrity = create_deterministic_dir_tarball(mod_dir, tar_path, prefix)
            arch = ArchiveInfo(url=tar_path.resolve().as_uri(), strip_prefix=prefix, integrity=integrity)
        else:
            rel_from_root = mod_dir.relative_to(repo_root).as_posix()
            arch = ArchiveInfo(
                url=rcr_remote_url,
                strip_prefix=f"{rcr_repo_name}-{effective_rcr_ref}/{rel_from_root}",
                integrity=rcr_remote_integrity or "",
            )
        rewritten_module = rewrite_module_dot_bazel(
            (mod_dir / "MODULE.bazel").read_text(),
            mod_ver,
            dep_versions,
        )
        write_module_version(
            registry_dir=output_dir,
            module_name=mod_name,
            version=mod_ver,
            module_dot_bazel=rewritten_module,
            archive=arch,
        )
        written[mod_name] = mod_ver

    # Write umbrella `ros` module.
    ros_ver = f"{distro}.{release}.rcr.0" if release else f"{distro}.dev.rcr.0"
    if local_archives:
        empty_tar = archives_dir / "empty.tar.gz"
        empty_integrity = create_empty_tarball(empty_tar)
        ros_arch = ArchiveInfo(url=empty_tar.resolve().as_uri(), strip_prefix="", integrity=empty_integrity)
    else:
        if rcr_remote_integrity is None:
            rcr_remote_integrity = fetch_url_integrity(rcr_remote_url, session=session)
        ros_arch = ArchiveInfo(
            url=rcr_remote_url,
            strip_prefix=f"{rcr_repo_name}-{effective_rcr_ref}/distros/{distro}",
            integrity=rcr_remote_integrity,
        )
    write_module_version(
        registry_dir=output_dir,
        module_name="ros",
        version=ros_ver,
        module_dot_bazel=render_umbrella_ros_module(ros_ver, ros_pkg_versions, rosdep_versions),
        archive=ros_arch,
        overlay={"BUILD.bazel": (_COPYRIGHT_HEADER + 'package(default_visibility = ["//visibility:public"])\n').encode()},
    )
    written["ros"] = ros_ver
    return written


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--workspace", required=True, help="Path to dev workspace (relative to repo root or absolute).")
    parser.add_argument("--output", default=DEFAULT_OUTPUT, help=f"Output registry directory (default: {DEFAULT_OUTPUT}).")
    parser.add_argument("--distro", default=None, help="ROS distro name (auto-detected from .rcr-workspace.json if omitted).")
    parser.add_argument("--release", default=None, help="Release date tag (auto-detected from .rcr-workspace.json if omitted).")
    parser.add_argument("--rcr-ref", default=None, help="Git ref/SHA for ros-central-registry archive URLs (default: HEAD).")
    parser.add_argument("--rcr-repo", default=None, help=f"GitHub owner/repo for rosdep archive URLs (default: {DEFAULT_RCR_REPO}).")
    parser.add_argument("--rosdep-version", default=None, help="Version string for rosdep/rosdep-* modules.")
    parser.add_argument("--local-archives", action="store_true",
                        help="Generate local file:// .tar.gz archives under <output>/_archives/ for offline testing.")
    parser.add_argument("--only", action="append", help="Only serialize these ROS packages (repeatable).")
    parser.add_argument("--jobs", type=int, default=16, help="Parallel archive fetch/hash workers (default: 16).")
    args = parser.parse_args()

    repo_root = Path(os.environ.get("BUILD_WORKSPACE_DIRECTORY", ".")).resolve()
    ws_path = Path(args.workspace)
    workspace = ws_path.resolve() if ws_path.is_absolute() else (repo_root / ws_path).resolve()
    out_path = Path(args.output)
    output_dir = out_path.resolve() if out_path.is_absolute() else (repo_root / out_path).resolve()

    ws_meta_path = workspace / ".rcr-workspace.json"
    ws_meta = json.loads(ws_meta_path.read_text()) if ws_meta_path.exists() else {}
    distro = args.distro or ws_meta.get("distro")
    release = args.release if args.release is not None else ws_meta.get("release")
    if not distro:
        sys.exit("error: --distro is required when workspace has no .rcr-workspace.json")

    only = set(args.only) if args.only else None
    written = serialize_workspace(
        workspace=workspace,
        output_dir=output_dir,
        repo_root=repo_root,
        distro=distro,
        release=release,
        rcr_ref=args.rcr_ref,
        rcr_repo=args.rcr_repo,
        rosdep_version=args.rosdep_version,
        local_archives=args.local_archives,
        only=only,
        jobs=args.jobs,
    )
    print(f"Serialized {len(written)} modules into {output_dir} (umbrella: ros@{written['ros']}).")


if __name__ == "__main__":
    main()
