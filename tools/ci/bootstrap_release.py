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
Bootstrap a new upstream ros/rosdistro tag into the RCR, starting from an
existing ros release (by default the newest one for the distro).

Packages are discovered by scanning each released repository's upstream
source archive for package.xml markers (see rosdistro_lib), not from
distribution.yaml's per-repository package lists, so packages a repository
doesn't release (e.g. test-only packages) are found too. Every package
gets a new "<package.xml version>.rcr.N" version (ros, rosdistro and the
variants get "<distro>.<date>.rcr.N"), fetched from that source archive:

- a package the base release has starts from that version's MODULE.bazel,
  with only its RCR bazel_deps added, removed or re-pinned, and carries its
  patches/ and overlay/ forward (they may then need rebasing by hand);
- a package new to the registry gets a 0.0.0 stub plus a MODULE.bazel-only
  version rendered from the bootstrap template, with no BUILD files yet;
- a package the base release has but the new tag doesn't is dropped.

A markdown report of what changed is written next to the archive cache.
"""

import argparse
import base64
import concurrent.futures
import dataclasses
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.parse
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

import requests

from tools.ci import bzlmod_lib
from tools.ci import rosdistro_lib

# BCR dependencies every module gets, matching the current registry-wide
# convention (see any real modules/<pkg>/<version>/MODULE.bazel).
BCR_DEPS = {
    "bazel_skylib": "1.9.2",
    "cmake_configure_file": "0.2.0",
    "google_benchmark": "1.9.5",
    "googletest": "1.18.0.bcr.1",
    "llvm": "0.8.25",
    "platforms": "1.1.0",
    "protobuf": "36.2",
    "rules_build_error": "0.11.0",
    "rules_cc": "0.2.26",
    "rules_cc_autoconf": "0.24.0",
    "rules_foreign_cc": "0.16.0",
    "rules_img": "0.3.22",
    "rules_license": "1.0.0",
    "rules_pkg": "1.3.0",
    "rules_python": "2.4.5",
    "rules_rs": "0.1.0",
    "rules_shell": "0.8.0",
}

# From-source Qt 6 modules (staged under bcr_staging/modules/ until they land
# in the BCR), replacing the prebuilt rules_qt binaries. Every module gets
# them so any package can depend on @qtbase//:widgets, @qtdeclarative//:quick,
# ... directly. Keep in sync with tools/ci/setup_workspace.py:QT_MODULES.
QT_VERSION = "6.10.2.rcr.0"
QT_MODULES = (
    "qt",
    "qtbase",
    "qtsvg",
    "qtlanguageserver",
    "qtimageformats",
    "qtshadertools",
    "qtdeclarative",
    "qtwebsockets",
    "qtwebchannel",
    "qthttpserver",
    "qtnetworkauth",
    "qtserialport",
    "qtserialbus",
    "qtsensors",
    "qt5compat",
    "qtcharts",
    "qtpositioning",
    "qtlocation",
    "qtconnectivity",
    "qtlottie",
    "qtquicktimeline",
    "qtvirtualkeyboard",
    "qtremoteobjects",
    "qtscxml",
    "qtquick3d",
    "qtquick3dphysics",
    "qtgraphs",
    "qtdatavis3d",
    "qt3d",
    "qtmultimedia",
    "qtspeech",
    "qtwayland",
    "qtwebview",
    "qtgrpc",
    "qttools",
    "qttranslations",
)
BCR_DEPS.update({name: QT_VERSION for name in QT_MODULES})

BOOTSTRAP_TRAILER = """
# Setup Python
python = use_extension("@rules_python//python/extensions:python.bzl", "python")
python.toolchain(
    is_default = True,
    python_version = "3.12",
)

# Setup Pip
pip_ros = use_extension("@rosdistro//python:defs.bzl", "pip_ros")
use_repo(pip_ros, "pip_ros")
"""

# Previous vintages of BOOTSTRAP_TRAILER.  A MODULE.bazel whose trailer
# matches one of these is a plain carry-forward from an older bootstrap and
# is safe to re-render; anything else is treated as a hand edit and left
# alone (see parse_module_dot_bazel / refresh_module_dot_bazel).
_SINGLE_PLATFORM_QT = """qt = use_extension("@rules_qt//extension:qt.bzl", "fetch")
qt.install(
    name = "qt_linux_x86_64",
    build_file = "@rules_qt//extension:qt/6.8.3/linux_x86_64.BUILD",
    os = "linux",
    version = "6.8.3",
)
use_repo(qt, "qt_linux_x86_64")
"""
_RULES_QT_BOOTSTRAP_TRAILER = """
# Setup Python
python = use_extension("@rules_python//python/extensions:python.bzl", "python")
python.toolchain(
    is_default = True,
    python_version = "3.12",
)

# Setup Pip
pip_ros = use_extension("@rosdistro//python:defs.bzl", "pip_ros")
use_repo(pip_ros, "pip_ros")

# Setup Qt6
qt = use_extension("@rules_qt//extension:qt.bzl", "fetch")
qt.install(
    name = "qt_linux_x86_64",
    build_file = "@rules_qt//extension:qt/6.8.3/linux_x86_64.BUILD",
    os = "linux_x86_64",
    version = "6.8.3",
)
qt.install(
    name = "qt_linux_aarch64",
    build_file = "@rules_qt//extension:qt/6.8.3/linux_aarch64.BUILD",
    os = "linux_aarch64",
    version = "6.8.3",
)
qt.install(
    name = "qt_mac_aarch64",
    build_file = "@rules_qt//extension:qt/6.8.3/mac_aarch64.BUILD",
    os = "macos",
    version = "6.8.3",
)
qt.install(
    name = "qt_mac_x86_64",
    build_file = "@rules_qt//extension:qt/6.8.3/mac_aarch64.BUILD",
    os = "macos",
    version = "6.8.3",
)
qt.install(
    name = "qt_windows_x86_64",
    build_file = "@rules_qt//extension:qt/6.8.3/windows_x86_64.BUILD",
    os = "windows",
    version = "6.8.3",
    windows_architecture = "win64_msvc2022",
)
use_repo(qt, "qt_linux_aarch64", "qt_linux_x86_64", "qt_mac_aarch64", "qt_mac_x86_64", "qt_windows_x86_64")

register_toolchains("@rules_qt//tools:all")
"""

LEGACY_BOOTSTRAP_TRAILERS = (
    # rules_qt (prebuilt Qt 6.8.3), multi-platform.
    _RULES_QT_BOOTSTRAP_TRAILER,
    # rules_qt (prebuilt Qt 6.8.3), linux_x86_64 only.
    _RULES_QT_BOOTSTRAP_TRAILER[: _RULES_QT_BOOTSTRAP_TRAILER.index("qt = use_extension")]
    + _SINGLE_PLATFORM_QT
    + _RULES_QT_BOOTSTRAP_TRAILER[_RULES_QT_BOOTSTRAP_TRAILER.index("\nregister_toolchains"):],
)

# "rosdistro" pins third-party (non-ROS) native deps and the real pip hub
# every other module's pip_ros proxy forwards to -- it gets a fixed custom
# body instead of the generic RCR-deps-from-package.xml treatment, since it
# has no package.xml of its own.
ROSDISTRO_CUSTOM_BODY = """
# Third party deps
bazel_dep(name = "assimp", version = "6.0.3")
bazel_dep(name = "boost.endian", version = "1.90.0.bcr.1")
bazel_dep(name = "bullet", version = "3.26.0-rc0.bcr.2")
bazel_dep(name = "console_bridge", version = "1.0.1")
bazel_dep(name = "cppcheck", version = "2.20.0")
bazel_dep(name = "cpplint", version = "2.0.2")
bazel_dep(name = "curl", version = "8.12.0")
bazel_dep(name = "cyclonedds", version = "0.10.5")
bazel_dep(name = "eigen", version = "5.0.1.bcr.1")
bazel_dep(name = "fastcdr", version = "2.3.5.bcr.0")
bazel_dep(name = "fastdds", version = "3.4.2.bcr.1.rcr.0")
bazel_dep(name = "gz-common", version = "7.1.1")
bazel_dep(name = "gz-fuel-tools", version = "11.0.0")
bazel_dep(name = "gz-math", version = "9.1.0")
bazel_dep(name = "gz-msgs", version = "12.0.1")
bazel_dep(name = "gz-physics", version = "9.2.0")
bazel_dep(name = "gz-plugin", version = "4.0.0")
bazel_dep(name = "gz-rendering", version = "10.0.1")
bazel_dep(name = "gz-sensors", version = "10.0.1")
bazel_dep(name = "gz-sim", version = "10.2.0")
bazel_dep(name = "gz-transport", version = "15.0.2")
bazel_dep(name = "gz-utils", version = "4.0.0")
bazel_dep(name = "libyaml", version = "0.2.5")
bazel_dep(name = "lz4", version = "1.9.4")
bazel_dep(name = "mcap", version = "1.4.0")
bazel_dep(name = "mimick", version = "0.9.0.bcr.0")
bazel_dep(name = "ogre", version = "1.12.10.rcr.0")
bazel_dep(name = "opencv", version = "4.13.0.bcr.5")
bazel_dep(name = "orocos-kdl", version = "1.5.3")
bazel_dep(name = "pybind11_bazel", version = "3.0.1")
bazel_dep(name = "sdl2", version = "2.32.0.bcr.beta.5")
bazel_dep(name = "spdlog", version = "1.17.0")
bazel_dep(name = "sqlite3", version = "3.51.2.bcr.1")
bazel_dep(name = "tinyxml2", version = "10.0.0")
bazel_dep(name = "uncrustify", version = "0.82.0")
bazel_dep(name = "yaml-cpp", version = "0.9.0")
bazel_dep(name = "zenoh-cpp", version = "1.8.0")
bazel_dep(name = "zlib", version = "1.3.1.bcr.5")
bazel_dep(name = "zstd", version = "1.5.6")

# Setup python
python = use_extension("@rules_python//python/extensions:python.bzl", "python")
python.toolchain(
    is_default = True,
    python_version = "3.12",
)

# Setup pip
pip = use_extension("@rules_python//python/extensions:pip.bzl", "pip")
pip.parse(
    hub_name = "pip_ros",
    python_version = "3.12",
    requirements_lock = "requirements.txt",
)
use_repo(pip, "pip_ros")

# Set up llvm for clang-format and clang-tidy
llvm = use_extension("@llvm//extensions:llvm.bzl", "llvm")
use_repo(llvm, "llvm-project")
"""


def render_stub_module_dot_bazel(module_name: str) -> str:
    """
    A "0.0.0" placeholder MODULE.bazel: just the module() block, no
    BCR/RCR deps or bootstrap trailer at all -- matches every existing
    0.0.0 stub in the registry (e.g. modules/rosdistro/0.0.0/MODULE.bazel).
    Its only purpose is to be a resolvable placeholder version (see
    tools/ci/setup_workspace.py's BAZELRC_TEMPLATE comment on
    --check_direct_dependencies=off), so it deliberately carries no
    dependencies of its own.
    """
    return (
        bzlmod_lib.get_copyright_header()
        + "# ROS package information\n"
        + "module(\n"
        + f'    name = "{module_name}",\n'
        + '    version = "0.0.0",\n'
        + '    bazel_compatibility = [">=7.2.1"],\n'
        + ")\n"
    )


def render_module_dot_bazel(
    module_name: str,
    version: str,
    rcr_deps: Dict[str, str],
    distro: str,
    date: str,
    custom_body: Optional[str] = None,
) -> str:
    lines = [bzlmod_lib.get_copyright_header()]
    lines.append("# ROS package information\n")
    lines.append("module(\n")
    lines.append(f'    name = "{module_name}",\n')
    lines.append(f'    version = "{version}",\n')
    lines.append('    bazel_compatibility = [">=7.2.1"],\n')
    lines.append(")\n")
    lines.append("\n# BCR dependencies\n")
    for dep_name in sorted(BCR_DEPS.keys()):
        lines.append(f'bazel_dep(name = "{dep_name}", version = "{BCR_DEPS[dep_name]}")\n')
    if custom_body is not None:
        lines.append(custom_body)
    else:
        lines.append("\n# RCR Dependencies\n")
        all_rcr = dict(rcr_deps)
        # Every module depends on rosdistro, whether or not package.xml says
        # so. Callers normally supply its resolved pin (the .rcr.0 version,
        # same as every other RCR dep); fall back to the .rcr.0 tag otherwise.
        all_rcr.setdefault("rosdistro", f"{distro}.{date}.rcr.0")
        for dep_name in sorted(all_rcr.keys()):
            lines.append(f'bazel_dep(name = "{dep_name}", version = "{all_rcr[dep_name]}")\n')
        lines.append(BOOTSTRAP_TRAILER)
    return "".join(lines)


### Re-rendering existing MODULE.bazel files against the current template

_BAZEL_DEP_RE = re.compile(r'^bazel_dep\(\s*name\s*=\s*"([^"]+)"\s*,\s*version\s*=\s*"([^"]+)"\s*\)\s*$')
_MODULE_RE = re.compile(r'module\(\s*name\s*=\s*"([^"]+)"\s*,\s*version\s*=\s*"([^"]+)"')
_ROSDISTRO_VERSION_RE = re.compile(r"^([a-z]+)\.(\d{4}-\d{2}-\d{2})\.rcr\.\d+$")
BCR_SECTION = "# BCR dependencies"
RCR_SECTION = "# RCR Dependencies"
TRAILER_START = "# Setup Python"


@dataclasses.dataclass
class ParsedModule:
    """A bootstrap-shaped MODULE.bazel, pulled apart (see parse_module_dot_bazel)."""
    name: str
    version: str
    bcr_deps: Dict[str, str]
    rcr_deps: Dict[str, str]
    trailer_matches: bool
    trailer_is_legacy: bool
    unrecognized: List[str]

    @property
    def dropped_bcr_deps(self) -> Dict[str, str]:
        return {k: v for k, v in self.bcr_deps.items() if k not in BCR_DEPS}

    @property
    def stale_bcr_deps(self) -> Dict[str, str]:
        return {k: v for k, v in self.bcr_deps.items() if k in BCR_DEPS and v != BCR_DEPS[k]}

    @property
    def missing_bcr_deps(self) -> List[str]:
        return sorted(set(BCR_DEPS) - set(self.bcr_deps))

    @property
    def boilerplate_is_current(self) -> bool:
        return (
            self.bcr_deps == BCR_DEPS
            and self.trailer_matches
            and not self.unrecognized
        )


def parse_module_dot_bazel(text: str) -> ParsedModule:
    """
    Pull apart a MODULE.bazel produced by render_module_dot_bazel (any
    vintage of its template; see LEGACY_BOOTSTRAP_TRAILERS).  Raises ValueError if there is no module()
    block; anything else it doesn't understand is collected in
    `unrecognized` so callers can refuse to rewrite rather than guess.
    bazel_dep()s found *after* the trailer (older tooling appended RCR deps
    there) are treated as RCR deps.
    """
    m = _MODULE_RE.search(text)
    if not m:
        raise ValueError("no module(name=..., version=...) block")
    name, version = m.group(1), m.group(2)
    close = text.index("\n)\n", m.end()) + len("\n)\n")

    bcr: Dict[str, str] = {}
    rcr: Dict[str, str] = {}
    unrecognized: List[str] = []
    trailer_lines: List[str] = []
    section = None
    in_trailer = False
    for line in text[close:].split("\n"):
        stripped = line.strip()
        if in_trailer:
            dep = _BAZEL_DEP_RE.match(stripped)
            if dep:
                rcr[dep.group(1)] = dep.group(2)
            else:
                trailer_lines.append(line)
            continue
        if stripped == TRAILER_START:
            in_trailer = True
            trailer_lines.append(line)
            continue
        if not stripped:
            continue
        if stripped == BCR_SECTION:
            section = "bcr"
            continue
        if stripped == RCR_SECTION:
            section = "rcr"
            continue
        dep = _BAZEL_DEP_RE.match(stripped)
        if dep:
            (bcr if section == "bcr" else rcr)[dep.group(1)] = dep.group(2)
            continue
        unrecognized.append(stripped)

    trailer = "\n".join(trailer_lines).strip()
    trailer_matches = in_trailer and trailer == BOOTSTRAP_TRAILER.strip()
    trailer_is_legacy = in_trailer and any(trailer == t.strip() for t in LEGACY_BOOTSTRAP_TRAILERS)
    return ParsedModule(name, version, bcr, rcr, trailer_matches, trailer_is_legacy, unrecognized)


def refresh_module_dot_bazel(text: str, new_version: Optional[str] = None) -> Tuple[str, ParsedModule]:
    """
    Re-render an existing MODULE.bazel with today's BCR_DEPS and
    BOOTSTRAP_TRAILER, keeping its module() block (optionally with a new
    version) and its RCR bazel_dep pins exactly as they are.  Returns
    (new_text, parsed); new_text == text when the file is already current.
    Raises ValueError when the file can't be safely re-rendered: content
    the parser doesn't recognise, a hand-edited extension trailer, a
    custom-body module (rosdistro), or no rosdistro pin to derive the
    distro/date from.
    """
    parsed = parse_module_dot_bazel(text)
    if parsed.unrecognized:
        raise ValueError("unrecognized content: " + "; ".join(parsed.unrecognized[:3]))
    if not (parsed.trailer_matches or parsed.trailer_is_legacy):
        raise ValueError("module-extension trailer matches neither BOOTSTRAP_TRAILER nor a known legacy vintage")
    m = _ROSDISTRO_VERSION_RE.match(parsed.rcr_deps.get("rosdistro", ""))
    if not m:
        raise ValueError(f"no parseable rosdistro pin (got {parsed.rcr_deps.get('rosdistro')!r})")
    rendered = render_module_dot_bazel(
        parsed.name, new_version or parsed.version, parsed.rcr_deps, distro=m.group(1), date=m.group(2)
    )
    return rendered, parsed


### Editing an existing MODULE.bazel in place

_MODULE_VERSION_RE = re.compile(r'(\bmodule\(\s*name\s*=\s*"[^"]+"\s*,\s*version\s*=\s*")([^"]+)(")', re.S)
_BAZEL_DEP_LINE_RE = re.compile(r'^bazel_dep\(\s*name\s*=\s*"([^"]+)"')
_VERSION_ATTR_RE = re.compile(r'(version\s*=\s*")([^"]+)(")')


def set_module_version(text: str, version: str) -> str:
    """Replace the version in a MODULE.bazel's module() block."""
    new_text, n = _MODULE_VERSION_RE.subn(lambda m: m.group(1) + version + m.group(3), text, count=1)
    if n != 1:
        raise ValueError("no module(name=..., version=...) block")
    return new_text


def edit_module_dot_bazel(text: str, version: str, rcr_deps: Dict[str, str], rcr_names: Set[str]) -> str:
    """
    Start from an existing MODULE.bazel and bring it up to date in place:
    set the module's `version`, and add, remove or re-pin the bazel_dep()s
    on RCR modules (any name in `rcr_names`) so they are exactly `rcr_deps`.
    Everything else -- BCR deps, module extensions, overrides, comments --
    is left exactly as it is.

    RCR bazel_deps are kept sorted by name: the existing ones are rewritten
    in place as one block at the position of the first of them, with new
    ones merged in. With no existing RCR bazel_dep, they go after the
    "# RCR Dependencies" header if there is one, otherwise after the last
    bazel_dep (or at the end of the file).
    """
    text = set_module_version(text, version)
    lines = text.split("\n")
    kept: List[str] = []
    rcr_lines: Dict[str, str] = {}
    first_rcr = None
    for line in lines:
        m = _BAZEL_DEP_LINE_RE.match(line.strip())
        if m and m.group(1) in rcr_names:
            name = m.group(1)
            if first_rcr is None:
                first_rcr = len(kept)
            if name in rcr_deps:
                rcr_lines[name] = _VERSION_ATTR_RE.sub(lambda v: v.group(1) + rcr_deps[name] + v.group(3), line, count=1)
            continue
        kept.append(line)
    for name, dep_version in rcr_deps.items():
        rcr_lines.setdefault(name, f'bazel_dep(name = "{name}", version = "{dep_version}")')
    block = [rcr_lines[name] for name in sorted(rcr_lines)]
    if not block:
        return "\n".join(kept)

    if first_rcr is not None:
        insert_at = first_rcr
    elif RCR_SECTION in (line.strip() for line in kept):
        insert_at = [line.strip() for line in kept].index(RCR_SECTION) + 1
    else:
        dep_indices = [i for i, line in enumerate(kept) if _BAZEL_DEP_LINE_RE.match(line.strip())]
        if dep_indices:
            insert_at = dep_indices[-1] + 1
        else:
            while kept and kept[-1] == "":
                kept.pop()
            kept += ["", RCR_SECTION]
            insert_at = len(kept)
            block = block + [""]
    return "\n".join(kept[:insert_at] + block + kept[insert_at:])


def read_rcr_pins(module_dot_bazel: Path, modules_dir: Path) -> Dict[str, str]:
    """The bazel_dep()s in a MODULE.bazel that name an RCR module (one under modules/)."""
    pins = {}
    for line in module_dot_bazel.read_text().split("\n"):
        m = _BAZEL_DEP_LINE_RE.match(line.strip())
        if m and (modules_dir / m.group(1)).is_dir():
            v = _VERSION_ATTR_RE.search(line)
            if v:
                pins[m.group(1)] = v.group(2)
    return pins


### Finding every package's sources

def archive_cache_path(cache_dir: Path, url: str) -> Path:
    digest = hashlib.sha256(url.encode()).hexdigest()[:16]
    return cache_dir / "archives" / f"{digest}.tar.gz"


def fetch_archive(url: str, cache_dir: Path, attempts: int = 5) -> bytes:
    """
    Download (or read from the cache) an archive, returning its bytes.
    Connection problems are retried with backoff: a bootstrap downloads
    hundreds of archives, and one transient timeout shouldn't abort it.
    """
    path = archive_cache_path(cache_dir, url)
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        for attempt in range(attempts):
            try:
                response = requests.get(url, timeout=(30, 600))
                response.raise_for_status()
                break
            except (requests.ConnectionError, requests.Timeout) as exc:
                if attempt == attempts - 1:
                    raise
                delay = 2 ** attempt * 5
                print(f"  ! {url}: {type(exc).__name__}; retrying in {delay}s", file=sys.stderr)
                time.sleep(delay)
        tmp = path.with_suffix(".part")
        tmp.write_bytes(response.content)
        tmp.replace(path)
    return path.read_bytes()


def integrity_of(data: bytes) -> str:
    return "sha256-" + base64.b64encode(hashlib.sha256(data).digest()).decode()


@dataclasses.dataclass
class ResolvedPackage:
    """A package of the release, and where its sources come from."""
    name: str
    version: str  # from package.xml
    dependencies: Set[str]
    url: str
    integrity: str
    strip_prefix: str
    repo: str
    released: bool  # listed in distribution.yaml's release packages
    source_kind: str  # "source", "gbp" or "gbp-release"

    def source_json(self) -> dict:
        return {"integrity": self.integrity, "url": self.url, "strip_prefix": self.strip_prefix}


def _strip_prefix(top_dir: str, path: str) -> str:
    return f"{top_dir}/{path}" if path else top_dir


def _repo_path(pkg: "ResolvedPackage") -> str:
    """A resolved package's directory relative to its archive's top directory."""
    parts = pkg.strip_prefix.split("/", 1)
    return parts[1] if len(parts) > 1 else ""


def _packages_from_archive(
    repo: rosdistro_lib.RepoRelease, archive: rosdistro_lib.SourceArchive, data: bytes
) -> Tuple[List[ResolvedPackage], List[Tuple[str, str]]]:
    scanned = rosdistro_lib.scan_source_archive(data)
    integrity = integrity_of(data)
    released = set(repo.released_packages)
    packages = [
        ResolvedPackage(
            name=p.name, version=p.version, dependencies=p.dependencies, url=archive.url,
            integrity=integrity, strip_prefix=_strip_prefix(scanned.top_dir, p.path),
            repo=repo.name, released=p.name in released, source_kind=archive.kind,
        )
        for p in scanned.packages
    ]
    return packages, scanned.skipped


def validate_released_packages(repo: rosdistro_lib.RepoRelease, packages: List[ResolvedPackage]) -> Optional[str]:
    """
    Problems with an archive that suggest it isn't the released tree: a
    released package missing, or a released package's package.xml version
    not matching the release. Returns a description, or None if it's fine.
    """
    by_name = {p.name: p for p in packages}
    missing = sorted(n for n in repo.released_packages if n not in by_name)
    wrong = sorted(
        f"{n} {by_name[n].version}" for n in repo.released_packages
        if n in by_name and by_name[n].version != repo.upstream_version
    )
    ros1 = sorted(
        n for n in repo.released_packages
        if n in by_name and by_name[n].dependencies & rosdistro_lib.ROS1_ONLY_DEPENDENCIES
    )
    problems = []
    if ros1:
        problems.append(f"ROS 1 packages: {', '.join(ros1[:5])}")
    if missing:
        problems.append(f"released packages not found: {', '.join(missing[:5])}")
    if wrong:
        problems.append(f"package.xml versions differ from {repo.upstream_version}: {', '.join(wrong[:5])}")
    return "; ".join(problems) or None


def _safe_tags(url: Optional[str]) -> Optional[Set[str]]:
    if not url or not rosdistro_lib.github_owner_repo(url):
        return None
    try:
        return rosdistro_lib.list_remote_tags(url)
    except (subprocess.SubprocessError, OSError):
        return None


def resolve_repo_packages(
    repo: rosdistro_lib.RepoRelease, cache_dir: Path
) -> Tuple[List[ResolvedPackage], List[str], List[Tuple[str, str]]]:
    """
    Find a repository's packages and their sources for this release:
    the upstream source archive at the release's tag if one exists and
    holds the released packages at the released version, otherwise
    ros2-gbp's "upstream/<version>" snapshot, otherwise each released
    package's own ros2-gbp release tag. Returns (packages, notes, skipped).
    """
    notes: List[str] = []
    source_tags = _safe_tags(repo.source_url)
    gbp_tags = _safe_tags(repo.release_url)
    archive = rosdistro_lib.choose_source_archive(repo, source_tags, gbp_tags)
    if archive is not None and archive.kind == "source":
        data = fetch_archive(archive.url, cache_dir)
        packages, skipped = _packages_from_archive(repo, archive, data)
        problem = validate_released_packages(repo, packages)
        if problem is None:
            missing = rosdistro_lib.missing_submodules(data, [_repo_path(p) for p in packages])
            if not missing:
                return packages, notes, skipped
            # GitHub tag archives lack submodule contents; ros2-gbp's snapshot
            # has them, if there is one.
            gbp = rosdistro_lib.choose_source_archive(repo, None, gbp_tags)
            if gbp is not None:
                gbp_data = fetch_archive(gbp.url, cache_dir)
                if rosdistro_lib.archive_has_files_under(gbp_data, missing):
                    gbp_packages, gbp_skipped = _packages_from_archive(repo, gbp, gbp_data)
                    if validate_released_packages(repo, gbp_packages) is None:
                        notes.append(
                            f"{repo.name}: using ros2-gbp {gbp.tag}; source tag {archive.tag} lacks "
                            f"git submodules {', '.join(missing)}"
                        )
                        return gbp_packages, notes, gbp_skipped
            notes.append(f"{repo.name}: source tag {archive.tag} lacks git submodules {', '.join(missing)}")
            return packages, notes, skipped
        notes.append(f"{repo.name}: source tag {archive.tag} rejected ({problem})")
        archive = rosdistro_lib.choose_source_archive(repo, None, gbp_tags)
    if archive is not None:
        packages, skipped = _packages_from_archive(repo, archive, fetch_archive(archive.url, cache_dir))
        problem = validate_released_packages(repo, packages)
        if problem is None:
            notes.append(f"{repo.name}: using ros2-gbp {archive.tag}")
            return packages, notes, skipped
        notes.append(f"{repo.name}: ros2-gbp {archive.tag} rejected ({problem})")

    # Last resort: each released package's own release tag (one package per archive).
    owner_repo = rosdistro_lib.github_owner_repo(repo.release_url)
    if owner_repo is None:
        notes.append(f"{repo.name}: no usable source archive; skipped")
        return [], notes, []
    packages = []
    for pkg in repo.released_packages:
        tag = repo.release_tag_template.format(package=pkg, version=repo.release_version)
        url = rosdistro_lib.github_archive_url(*owner_repo, tag)
        single = rosdistro_lib.SourceArchive(url, "gbp-release", tag)
        found, _ = _packages_from_archive(repo, single, fetch_archive(url, cache_dir))
        packages += [p for p in found if p.name == pkg]
    notes.append(f"{repo.name}: using per-package ros2-gbp release tags")
    return packages, notes, []


@dataclasses.dataclass
class SourceResolution:
    packages: Dict[str, ResolvedPackage]
    notes: List[str]
    skipped: List[str]


def resolve_all_packages(distribution: dict, cache_dir: Path, workers: int = 16) -> SourceResolution:
    """Resolve every package of a release (see resolve_repo_packages), plus EXTRA_PACKAGES."""
    repos = rosdistro_lib.resolve_repositories(distribution)
    packages: Dict[str, ResolvedPackage] = {}
    notes: List[str] = []
    skipped: List[str] = []
    results = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
        futures = {executor.submit(resolve_repo_packages, repo, cache_dir): name for name, repo in repos.items()}
        for future in concurrent.futures.as_completed(futures):
            results[futures[future]] = future.result()
    for repo_name in sorted(results):
        found, repo_notes, repo_skipped = results[repo_name]
        notes += repo_notes
        skipped += [f"{repo_name}/{path}: {reason}" for path, reason in repo_skipped]
        for pkg in found:
            if pkg.name in rosdistro_lib.IGNORED_PACKAGES:
                continue
            other = packages.get(pkg.name)
            if other is not None:
                # Prefer the repository that actually releases the package.
                keep, drop = (pkg, other) if pkg.released and not other.released else (other, pkg)
                notes.append(f"{pkg.name}: found in {other.repo} and {pkg.repo}; using {keep.repo}")
                pkg = keep
            packages[pkg.name] = pkg

    # Hand-pinned packages that aren't part of any rosdistro release.
    for name, extra in rosdistro_lib.EXTRA_PACKAGES.items():
        data = fetch_archive(extra.url, cache_dir)
        scanned = rosdistro_lib.scan_source_archive(data)
        match = next((p for p in scanned.packages if p.name == name), None)
        # The hand-pinned version wins: these archives' package.xml versions
        # don't track what the registry has already published.
        packages[name] = ResolvedPackage(
            name=name, version=extra.version,
            dependencies=set(extra.dependencies or ()), url=extra.url, integrity=integrity_of(data),
            strip_prefix=_strip_prefix(scanned.top_dir, match.path if match else ""),
            repo="(extra)", released=True, source_kind="source",
        )
    return SourceResolution(packages, notes, skipped)


### Planning and writing the release

def base_module_version(name: str, package_version: str, distro: str, date: str) -> str:
    """The version a module gets before its ".rcr.N" suffix."""
    if name in rosdistro_lib.DATE_VERSIONED_PACKAGES:
        return f"{distro}.{date}"
    return package_version


def next_free_version(package_dir: Path, base: str) -> str:
    """"<base>.rcr.N" for the lowest N above every existing <base>.rcr.* version."""
    taken = []
    if package_dir.is_dir():
        for item in package_dir.iterdir():
            if item.is_dir() and item.name.startswith(base + ".rcr."):
                suffix = item.name[len(base) + len(".rcr."):]
                if suffix.isdigit():
                    taken.append(int(suffix))
    return f"{base}.rcr.{max(taken) + 1 if taken else 0}"


def previous_version(package_dir: Path, base_pins: Dict[str, str], name: str) -> Optional[str]:
    """
    The version a package's new version starts from: the one the base
    release pins, or -- for a package the base release doesn't include but
    the registry has -- its newest non-0.0.0 version.
    """
    pinned = base_pins.get(name)
    if pinned and (package_dir / pinned / "MODULE.bazel").is_file():
        return pinned
    if not package_dir.is_dir():
        return None
    candidates = [
        item.name for item in package_dir.iterdir()
        if item.is_dir() and item.name != "0.0.0" and (item / "MODULE.bazel").is_file()
    ]
    return max(candidates, key=bzlmod_lib.version_sort_key) if candidates else None


def filter_dependencies(name: str, deps: Set[str], release: Set[str]) -> Set[str]:
    """A package's package.xml dependencies that are RCR modules of this release."""
    raw = set(deps) | rosdistro_lib.EXTRA_PACKAGE_DEPS.get(name, set())
    return {d for d in raw if d in release and d not in rosdistro_lib.FORBIDDEN_DEPS and d != name}


def package_xml_dependencies_of_source(source: dict, cache_dir: Path) -> Optional[Set[str]]:
    """
    The dependencies declared by the (unpatched) package.xml at the root of
    a module's source archive, or None if there isn't one to read.
    """
    if "url" not in source:
        return None
    data = fetch_archive(source["url"], cache_dir)
    prefix = source.get("strip_prefix", "")
    wanted = f"{prefix}/package.xml" if prefix else "package.xml"
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:*") as tar:
        try:
            member = tar.getmember(wanted)
        except KeyError:
            return None
        handle = tar.extractfile(member)
        if handle is None:
            return None
        return rosdistro_lib.parse_package_xml_dependencies(handle.read().decode("utf-8"))


@dataclasses.dataclass
class PreviousDependencies:
    """What a carried-forward package depended on in the version it starts from."""
    rcr_pins: Set[str]  # the RCR bazel_deps of its previous MODULE.bazel
    package_xml: Optional[Set[str]]  # its previous upstream package.xml dependencies, if known
    # RCR modules its overlay/ or patches/ refer to (as "@<name>//..." labels).
    referenced: Set[str] = dataclasses.field(default_factory=set)


_LABEL_REPO_RE = re.compile(r"@([A-Za-z0-9_.\-]+)//")


def referenced_repos(version_dir: Path) -> Set[str]:
    """Every repository a module version's overlay/ and patches/ refer to as "@<repo>//"."""
    found: Set[str] = set()
    for subdir in ("overlay", "patches"):
        root = version_dir / subdir
        if not root.is_dir():
            continue
        for path in root.rglob("*"):
            if path.is_file():
                found |= set(_LABEL_REPO_RE.findall(path.read_text(errors="replace")))
    return found


def gather_previous_dependencies(
    modules_dir: Path, names: Set[str], base_release: str, cache_dir: Path, workers: int = 16,
) -> Dict[str, PreviousDependencies]:
    """PreviousDependencies for every package in `names` that carries forward a previous version."""
    base_pins = read_rcr_pins(modules_dir / "ros" / base_release / "MODULE.bazel", modules_dir)

    def gather(name: str) -> Optional[Tuple[str, PreviousDependencies]]:
        previous = previous_version(modules_dir / name, base_pins, name)
        if previous is None:
            return None
        previous_dir = modules_dir / name / previous
        source_path = previous_dir / "source.json"
        package_xml = None
        if source_path.is_file():
            try:
                package_xml = package_xml_dependencies_of_source(json.loads(source_path.read_text()), cache_dir)
            except Exception as exc:  # noqa: BLE001 - an unreadable archive just means "unknown"
                print(f"  ! {name} {previous}: can't read its package.xml ({exc})", file=sys.stderr)
        pins = set(read_rcr_pins(previous_dir / "MODULE.bazel", modules_dir))
        return name, PreviousDependencies(
            rcr_pins=pins, package_xml=package_xml, referenced=referenced_repos(previous_dir) & pins,
        )

    result: Dict[str, PreviousDependencies] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
        for item in executor.map(gather, sorted(n for n in names if n != "ros")):
            if item is not None:
                result[item[0]] = item[1]
    return result


def merge_dependencies(new_package_xml: Set[str], previous: Optional[PreviousDependencies]) -> Set[str]:
    """
    The dependencies a carried-forward package's new MODULE.bazel should
    declare (before filter_dependencies): everything its new package.xml
    declares, plus every RCR bazel_dep its previous MODULE.bazel had --
    including ones added by hand or alongside a patch, which no package.xml
    knows about -- except the ones upstream dropped from package.xml since
    and that the package's overlay/patches don't still refer to.
    When the previous package.xml can't be read, nothing is considered
    dropped.
    """
    if previous is None:
        return set(new_package_xml)
    dropped = (previous.package_xml or set()) - set(new_package_xml) - previous.referenced
    return set(new_package_xml) | (previous.rcr_pins - dropped)


@dataclasses.dataclass
class PackagePlan:
    name: str
    version: str
    previous: Optional[str]  # version carried forward from, or None for a new package
    rcr_deps: Dict[str, str]
    source: dict
    homepage_url: str
    new_package: bool  # not in the registry at all yet (gets a 0.0.0 stub)


def plan_release(
    modules_dir: Path, resolution: SourceResolution, base_release: str, distro: str, date: str,
    rosdistro_source: dict, previous_deps: Optional[Dict[str, PreviousDependencies]] = None,
) -> Tuple[Dict[str, PackagePlan], List[str]]:
    """
    Decide every module version of the new release. Returns the plans
    (including rosdistro and ros) and the names the base release had that
    the new one drops. `previous_deps` (see gather_previous_dependencies)
    carries forward RCR bazel_deps that aren't in package.xml.
    """
    previous_deps = previous_deps or {}
    base_pins = read_rcr_pins(modules_dir / "ros" / base_release / "MODULE.bazel", modules_dir)
    names = set(resolution.packages) | {"rosdistro"}
    versions: Dict[str, str] = {}
    for name in names:
        pkg = resolution.packages.get(name)
        base = base_module_version(name, pkg.version if pkg else "", distro, date)
        versions[name] = next_free_version(modules_dir / name, base)
    versions["ros"] = next_free_version(modules_dir / "ros", f"{distro}.{date}")

    plans: Dict[str, PackagePlan] = {}
    for name in sorted(names):
        pkg = resolution.packages.get(name)
        if name == "rosdistro":
            # rosdistro has no package.xml; it keeps the RCR deps it had (e.g. on
            # magic_enum and sophus, which double as third-party libraries).
            dep_names = filter_dependencies(name, merge_dependencies(set(), previous_deps.get(name)), names)
            deps = {d: versions[d] for d in dep_names}
            source, url = dict(rosdistro_source), rosdistro_source["url"]
        else:
            merged = merge_dependencies(pkg.dependencies, previous_deps.get(name))
            dep_names = filter_dependencies(name, merged, names) | {"rosdistro"}
            deps = {d: versions[d] for d in dep_names}
            source, url = pkg.source_json(), pkg.url
        package_dir = modules_dir / name
        plans[name] = PackagePlan(
            name=name, version=versions[name], previous=previous_version(package_dir, base_pins, name),
            rcr_deps=deps, source=source, homepage_url=url, new_package=not package_dir.is_dir(),
        )
    plans["ros"] = PackagePlan(
        name="ros", version=versions["ros"], previous=base_release,
        rcr_deps={n: versions[n] for n in names}, source=dict(rosdistro_source),
        homepage_url=rosdistro_source["url"], new_package=False,
    )
    removed = sorted(n for n in base_pins if n not in names and n != "ros")
    return plans, removed


def write_package(modules_dir: Path, plan: PackagePlan, rcr_names: Set[str], distro: str, date: str) -> None:
    """Materialize one planned module version (and a 0.0.0 stub for a new package)."""
    package_dir = modules_dir / plan.name
    new_dir = package_dir / plan.version
    if plan.new_package:
        stub_dir = package_dir / "0.0.0"
        stub_dir.mkdir(parents=True, exist_ok=True)
        (stub_dir / "MODULE.bazel").write_text(render_stub_module_dot_bazel(plan.name))
        with open(stub_dir / "source.json", "w") as f:
            json.dump(plan.source, f, indent=4)
            f.write("\n")
        write_metadata_json_if_missing(package_dir, plan.homepage_url, "0.0.0")
    new_dir.mkdir(parents=True, exist_ok=False)
    source = dict(plan.source)
    if plan.previous is not None:
        previous_dir = package_dir / plan.previous
        text = (previous_dir / "MODULE.bazel").read_text()
        (new_dir / "MODULE.bazel").write_text(edit_module_dot_bazel(text, plan.version, plan.rcr_deps, rcr_names))
        for subdir in ("patches", "overlay"):
            if (previous_dir / subdir).is_dir():
                shutil.copytree(previous_dir / subdir, new_dir / subdir)
        previous_source = json.loads((previous_dir / "source.json").read_text())
        if "patch_strip" in previous_source:
            source["patch_strip"] = previous_source["patch_strip"]
    else:
        (new_dir / "MODULE.bazel").write_text(
            render_module_dot_bazel(plan.name, plan.version, plan.rcr_deps, distro, date)
        )
    with open(new_dir / "source.json", "w") as f:
        json.dump(source, f, indent=4)
        f.write("\n")
    if (new_dir / "patches").is_dir() or (new_dir / "overlay").is_dir():
        bzlmod_lib.regenerate_integrity_hashes(new_dir)
    write_metadata_json_if_missing(package_dir, plan.homepage_url, plan.version)


def rosdistro_source_json(distro: str, date: str, cache_dir: Path) -> dict:
    url = f"https://github.com/ros/rosdistro/archive/refs/tags/{distro}/{date}.tar.gz"
    data = fetch_archive(url, cache_dir)
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:*") as tar:
        top_dir = tar.getmembers()[0].name.split("/", 1)[0]
    return {"integrity": integrity_of(data), "url": url, "strip_prefix": top_dir}


def render_report(
    distro: str, date: str, base_release: str, plans: Dict[str, PackagePlan], removed: List[str],
    resolution: SourceResolution,
) -> str:
    new = sorted(n for n, p in plans.items() if p.previous is None)
    regressions = sorted(
        f"{n}: {p.previous} -> {p.version}" for n, p in plans.items()
        if p.previous is not None and bzlmod_lib.version_sort_key(p.version) < bzlmod_lib.version_sort_key(p.previous)
    )
    by_kind: Dict[str, int] = {}
    for pkg in resolution.packages.values():
        by_kind[pkg.source_kind] = by_kind.get(pkg.source_kind, 0) + 1
    lines = [
        f"# Bootstrap report: {distro}/{date} (from ros {base_release})",
        "",
        f"- Modules in the release: {len(plans)}",
        f"- Carried forward from the base release: {len(plans) - len(new)}",
        f"- New packages (0.0.0 stub + MODULE.bazel-only version): {len(new)}",
        f"- Dropped from the base release: {len(removed)}",
        "- Sources: " + ", ".join(f"{k} {v}" for k, v in sorted(by_kind.items())),
        "",
        "## New packages",
        *[f"- {n} {plans[n].version} ({resolution.packages[n].repo})" for n in new if n in resolution.packages],
        "",
        "## Dropped packages",
        *[f"- {n}" for n in removed],
        "",
        "## Version regressions (new version sorts below the one it replaces; check these)",
        *[f"- {r}" for r in regressions],
        "",
        "## Source notes",
        *[f"- {n}" for n in resolution.notes],
        "",
        "## Skipped package.xml files",
        *[f"- {s}" for s in resolution.skipped],
        "",
    ]
    return "\n".join(lines)


def latest_release(modules_dir: Path, distro: str) -> Optional[str]:
    """The newest ros/<distro>.<date>.rcr.N version in the registry."""
    ros_dir = modules_dir / "ros"
    versions = [
        item.name for item in ros_dir.iterdir()
        if item.is_dir() and item.name.startswith(f"{distro}.")
    ] if ros_dir.is_dir() else []
    return max(versions, key=bzlmod_lib.version_sort_key) if versions else None


def bootstrap_one_tag(
    modules_dir: Path, cache_dir: Path, distro: str, date: str, base_release: str, dry_run: bool
) -> str:
    """
    Bootstrap <distro>/<date> as ros <distro>.<date>.rcr.N, starting from
    ros `base_release`. Returns a markdown report of what changed.
    """
    print(f"Bootstrapping {distro}/{date} from ros {base_release}...")
    distribution = rosdistro_lib.fetch_distribution_yaml(distro, date)
    resolution = resolve_all_packages(distribution, cache_dir)
    rosdistro_source = rosdistro_source_json(distro, date, cache_dir)
    names = set(resolution.packages) | {"rosdistro"}
    print(f"  Reading the previous dependencies of {len(names)} packages...")
    previous_deps = gather_previous_dependencies(modules_dir, names, base_release, cache_dir)
    plans, removed = plan_release(
        modules_dir, resolution, base_release, distro, date, rosdistro_source, previous_deps
    )
    report = render_report(distro, date, base_release, plans, removed, resolution)
    new = sum(1 for p in plans.values() if p.previous is None)
    print(f"  {len(plans)} modules: {len(plans) - new} carried forward, {new} new; {len(removed)} dropped.")
    if dry_run:
        return report
    # RCR modules are what the base release pins, plus everything in the new
    # one -- not merely anything under modules/, which could shadow a BCR dep.
    rcr_names = set(read_rcr_pins(modules_dir / "ros" / base_release / "MODULE.bazel", modules_dir)) | set(plans)
    for name in sorted(plans):
        write_package(modules_dir, plans[name], rcr_names, distro, date)
    print(f"Done with {distro}/{date}: ros {plans['ros'].version}.")
    return report


def derive_homepage(module_url: str) -> str:
    parsed = urllib.parse.urlparse(module_url)
    if parsed.netloc == "github.com":
        parts = parsed.path.strip("/").split("/")
        if len(parts) >= 2:
            return urllib.parse.urlunparse((parsed.scheme, parsed.netloc, "/" + "/".join(parts[:2]), "", "", ""))
    return module_url


def write_metadata_json_if_missing(pkg_dir: Path, module_url: str, version: str) -> None:
    metadata_path = pkg_dir / "metadata.json"
    if metadata_path.exists():
        bzlmod_lib.add_version_to_metadata_json(metadata_path, version)
        return
    metadata = {
        "homepage": derive_homepage(module_url),
        "maintainers": [
            {
                "email": "simmers@google.com",
                "github": "asymingt",
                "github_user_id": 37671,
                "name": "Andrew Symington",
            }
        ],
        "versions": [version],
        "yanked_versions": {},
    }
    pkg_dir.mkdir(parents=True, exist_ok=True)
    with open(metadata_path, "w") as f:
        json.dump(metadata, f, indent=4)
        f.write("\n")


def already_bootstrapped_dates(modules_dir: Path, distro: str) -> Set[str]:
    result = set()
    ros_dir = modules_dir / "ros"
    if not ros_dir.exists():
        return result
    for item in ros_dir.iterdir():
        if not item.is_dir():
            continue
        base = bzlmod_lib.get_base_version(item.name)
        parts = base.split(".")
        if len(parts) == 2 and parts[0] == distro:
            result.add(base)
    return result


def select_tags(new_dates: List[str], only_latest: bool) -> List[str]:
    """
    Narrows the oldest-first list of not-yet-bootstrapped tag dates to the
    ones a run should actually process. By default that's all of them (the
    nightly job's behaviour); with only_latest it's just the newest one, so
    a manual catch-up run after a gap can skip straight to the current tag
    instead of materializing every superseded-on-arrival intermediate
    release.
    """
    if only_latest and new_dates:
        return new_dates[-1:]
    return list(new_dates)


def main():
    parser = argparse.ArgumentParser(
        description="Bootstrap new upstream ros/rosdistro tags for a distro into the RCR."
    )
    parser.add_argument("--distro", required=True, help="ROS distro to scan, e.g. lyrical")
    parser.add_argument("--dry-run", action="store_true", help="Print what would happen, write nothing")
    parser.add_argument(
        "--only-latest", action="store_true",
        help="Bootstrap only the newest new tag, skipping any intermediate tags",
    )
    parser.add_argument(
        "--date", help="Bootstrap this <distro>/<date> tag, instead of every tag newer than the latest release",
    )
    parser.add_argument(
        "--base-release",
        help="ros module version to start from, e.g. lyrical.2026-10-05.rcr.2 (default: the newest one)",
    )
    args = parser.parse_args()

    repo_root = Path(os.environ.get("BUILD_WORKSPACE_DIRECTORY", ".")).resolve()
    modules_dir = repo_root / "modules"
    cache_dir = repo_root / ".cache"

    if args.date:
        selected = [args.date]
    else:
        bootstrapped = already_bootstrapped_dates(modules_dir, args.distro)
        new_dates = rosdistro_lib.list_new_tags(args.distro, bootstrapped)
        if not new_dates:
            print(f"Nothing to bootstrap -- {args.distro} has no new tags beyond {sorted(bootstrapped)}.")
            return
        selected = select_tags(new_dates, args.only_latest)
        print(f"Found {len(new_dates)} new tag(s): {new_dates}; bootstrapping {selected}")

    for date in selected:
        base_release = args.base_release or latest_release(modules_dir, args.distro)
        if base_release is None:
            sys.exit(f"No existing {args.distro} release to start from; pass --base-release.")
        report = bootstrap_one_tag(modules_dir, cache_dir, args.distro, date, base_release, args.dry_run)
        report_path = cache_dir / f"bootstrap-{args.distro}-{date}.md"
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(report)
        print(f"Report: {report_path}")


if __name__ == "__main__":
    main()
