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
Set up a Bazel workspace that builds a ROS distribution variant from upstream
development branches (see distros/README.md).

    bazel run //tools/dev:setup_workspace -- --distro lyrical --variant ros_core
    cd workspace_dev && bazel build --config=ros_core

1. Checks out distros/<distro>/repos/<variant>.repos with vcs2l into
   <workspace>/src/ (repositories already there are left to step 2).
2. Turns each repository's recipe (distros/<distro>/recipes/<repo>/) into a
   local `rcr/<distro>` branch on top of its pin: one commit with the overlay,
   then one commit per patch.
3. Writes the workspace: MODULE.bazel (toolchains, include() of the
   distribution's overrides.MODULE.bazel, and a bazel_dep + local_path_override
   for every package with Bazel files and every rosdep proxy), .bazelrc,
   .bazelignore, downloader.cfg, BUILD.bazel, platforms/ and one
   ros-<layer>.txt target file per layer.

A clone with uncommitted changes, or commits not yet saved to its recipe with
//tools/dev:save_recipes, is never reset. If its pin moved, `--rebase`
rebases its branch onto the new pin instead; otherwise it is left alone and
reported. `--force` resets it anyway.

Never prompts. A patch that doesn't apply, or a rebase that conflicts, is left
in progress in that clone and reported, and the exit code is non-zero.
`--report <file>` writes the same facts as JSON.
"""

import argparse
import json
import os
import platform
import re
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set, Tuple

import yaml

from tools.dev import workspace_templates as ci
from tools.dev import recipes_lib as rl

DEFAULT_WORKSPACE = "workspace_dev"
SRC_DIR = "src"
ROSDEP_DIR = Path("distros") / "rosdep"
WORKSPACE_MODULE_NAME = "rcr-dev-workspace"
OVERRIDES_FILE = "overrides.MODULE.bazel"
# Written by //tools/dev:vendor_shims: the shim modules that answer for BCR
# libraries inside the vendored modules (Gazebo, ...), and the pins and
# MODULE.bazel patches that point those modules at them.
SHIMS_DIR = "shims"
VENDORED_DIR = "vendored"
VENDORED_OVERRIDES_FILE = "vendored.MODULE.bazel"
SHIM_PREFIX = "rosdep-shim-"
# The proxy whose toolchains/ package holds the per-source protobuf toolchains
# (written by //tools/dev:split_rosdep_os).
PROTO_TOOLCHAIN_PROXY = "rosdep-protobuf-dev"
# The proxy whose toolchains/ package holds the per-source Qt6 codegen toolchains
# (moc/uic/rcc matching each OS's locked Qt6 or bcr's rules_qt).
QT_TOOLCHAIN_PROXY = "rosdep-qt6-base-dev"
# The RCR module that still provides the ament, Python and Rust rules.
INFRA_MODULES = ()


@dataclass
class RepoReport:
    name: str
    pin: str
    action: str = ""            # cloned, applied, unchanged, rebased, skipped, failed
    detail: str = ""
    old_pin: Optional[str] = None
    patches_applied: List[str] = field(default_factory=list)
    patch_failed: Optional[str] = None
    packages: Dict[str, str] = field(default_factory=dict)        # name -> path
    without_bazel: List[str] = field(default_factory=list)
    # Source files no BUILD file mentions, often added upstream after the recipe was written.
    unreferenced: Dict[str, List[str]] = field(default_factory=dict)


EXTRA_REPOS_FILE = "extra.repos"
_ROSDISTRO_SHA = re.compile(r"^# rosdistro: https://github.com/ros/rosdistro/blob/([0-9a-f]{40})/", re.M)


def package_repositories(distro: str, layer_file: Path) -> Dict[str, str]:
    """
    package -> repository, from the distribution.yaml commit the layer file
    was generated from (recorded in its header).
    """
    from tools.dev import rosdistro_fetch as rosdistro_lib
    from tools.dev import update_distros
    m = _ROSDISTRO_SHA.search(layer_file.read_text())
    distribution = rosdistro_lib.fetch_distribution_yaml_at_ref(distro, m.group(1) if m else "master")
    repo_of, _urls = update_distros.released_packages(distribution)
    return repo_of


_GITHUB_ARCHIVE = re.compile(r"^https://github\.com/([^/]+)/([^/]+)/archive/([0-9a-f]{40})\.tar\.gz$")


def module_source_repo(modules_dir: Path, module: str) -> Optional[Tuple[str, dict]]:
    """
    (repository name, vcs2l entry) for a module whose latest version is a
    GitHub archive of a commit, so a package that isn't in rosdistro can still
    be checked out at the commit the RCR builds.
    """
    from tools.dev.generate_rosdep import latest_modules
    version = latest_modules(modules_dir).get(module)
    if not version:
        return None
    source = json.loads((modules_dir / module / version / "source.json").read_text())
    m = _GITHUB_ARCHIVE.match(source.get("url", ""))
    if not m:
        return None
    owner, repo, sha = m.groups()
    return repo, {"type": "git", "url": f"https://github.com/{owner}/{repo}.git", "version": sha}


def render_extra_repos(names: List[str], all_repos: Dict[str, dict], header: Optional[List[str]] = None) -> str:
    """A vcs2l file pinning extra repositories the Bazel files need."""
    lines = (header or ["# Generated by //tools/dev:setup_workspace: repositories outside the variant that its",
                        "# Bazel files depend on."]) + ["repositories:"]
    for name in sorted(names):
        entry = all_repos[name]
        lines += [f"  {name}:", f"    type: {entry.get('type', 'git')}", f"    url: {entry['url']}",
                  f"    version: {entry['version']}"]
    return "\n".join(lines) + "\n"


def run_vcs_import_repos(repos: Dict[str, dict], src: Path) -> None:
    """Clone every repository in `repos` that isn't in `src` yet."""
    src.mkdir(parents=True, exist_ok=True)
    import tempfile
    with tempfile.NamedTemporaryFile("w", suffix=".repos", delete=False) as flat:
        flat.write(render_flat_repos(repos))
    # vcs2l's GitClient.get_git_version() crashes on non-numeric version parts
    # such as `2.98.0.rc2...`; filter to leading numeric components.
    vcs_shim = (
        "import re, subprocess, sys; "
        "from vcs2l.clients.git import GitClient; "
        "GitClient.get_git_version = classmethod(lambda cls: "
        "[int(x) for x in re.findall(r'\\d+', subprocess.check_output(['git', '--version']).decode().split()[2])[:3]]); "
        "from vcs2l.commands.vcs import main; sys.exit(main())"
    )
    try:
        cmd = [sys.executable, "-c", vcs_shim,
               "import", "--input", flat.name, "--skip-existing", "--retry", "3", str(src)]
        result = subprocess.run(cmd, capture_output=True, text=True,
                                env=dict(os.environ, GIT_TERMINAL_PROMPT="0"))
    finally:
        os.unlink(flat.name)
    if result.returncode != 0:
        raise rl.RecipeError(f"vcs import failed:\n{result.stdout}\n{result.stderr}")


def run_vcs_import(layer_file: Path, src: Path) -> None:
    """
    Clone every repository the layer names (including what it `extends`) that
    isn't in `src` yet. The layered file is flattened first: the vcs2l release
    in the lock (1.1.7) doesn't follow `extends` and would only clone the
    layer's own entries.
    """
    run_vcs_import_repos(rl.read_layer(layer_file), src)


def apply_release_pins(
    layer_repos: Dict[str, dict],
    release_repos: Dict[str, dict],
    all_layer: bool = False,
) -> Tuple[Dict[str, dict], List[str]]:
    """
    Overlay exact release commit pins from `distros/<distro>/releases/<date>.repos`
    onto `layer_repos`. For the full `rosdistro` layer (`all_layer=True`), returns
    all repositories in `release_repos`; for a variant layer, keeps the variant's
    repository set and overrides each entry present in `release_repos`.
    Returns (pinned_repos, fallback_names) where `fallback_names` lists variant
    repositories absent from `release_repos` that fell back to their dev pin.
    """
    if all_layer:
        return dict(release_repos), []
    pinned: Dict[str, dict] = {}
    fallbacks: List[str] = []
    for name, entry in layer_repos.items():
        if name in release_repos:
            pinned[name] = release_repos[name]
        else:
            pinned[name] = entry
            fallbacks.append(name)
    return pinned, sorted(fallbacks)


def render_flat_repos(repos: Dict[str, dict]) -> str:
    """A plain vcs2l file (no `extends`) for `repos`."""
    lines = ["repositories:"]
    for name in sorted(repos):
        entry = repos[name]
        lines += [f"  {name}:", f"    type: {entry.get('type', 'git')}", f"    url: {entry['url']}",
                  f"    version: {entry['version']}"]
    return "\n".join(lines) + "\n"


def sync_repo(repo_dir: Path, name: str, pin: str, recipe_dir: Path, branch: str,
              rebase: bool, force: bool) -> RepoReport:
    """Bring one clone to `pin` + its recipe, without losing unsaved work."""
    report = RepoReport(name=name, pin=pin)
    state = rl.read_state(repo_dir)
    report.old_pin = state.get("pin")
    unsaved = rl.unsaved_work(repo_dir, recipe_dir)
    recipe_changed = state.get("recipe") != rl.recipe_hash(recipe_dir)
    if state and unsaved is None and state.get("pin") == pin and not recipe_changed and not force:
        report.action = "unchanged"
        return report
    if unsaved and not force:
        if state.get("pin") == pin:
            report.action = "skipped"
            report.detail = f"{unsaved}; left as it is"
            return report
        if not rebase:
            report.action = "skipped"
            report.detail = f"{unsaved}; its pin moved to {pin[:12]}, run with --rebase to move it"
            return report
        if rl.is_dirty(repo_dir) or rl.operation_in_progress(repo_dir):
            report.action = "failed"
            report.detail = f"{unsaved}; commit or stash before rebasing"
            return report
        rl.ensure_commit(repo_dir, pin)
        r = rl.git(repo_dir, "rebase", "--onto", pin, state["pin"], check=False)
        if r.returncode != 0:
            report.action = "failed"
            report.detail = ("rebase stopped on a conflict; resolve it and run `git rebase --continue`, "
                             "then save_recipes:\n" + (r.stdout + r.stderr).strip())
            return report
        report.action = "rebased"
        return report
    result = rl.apply_recipe(repo_dir, recipe_dir, pin, branch)
    report.patches_applied = result.applied
    if result.failed:
        report.action = "failed"
        report.patch_failed = result.failed
        report.detail = (f"{result.failed} does not apply; `git am` is in progress in {repo_dir}: "
                         f"fix it and run `git am --continue`, then save_recipes.\n{result.detail}")
        return report
    if (repo_dir / ".gitmodules").is_file():
        rl.git(repo_dir, "submodule", "update", "--init", "--recursive", check=False)
    rl.write_state(repo_dir, pin, recipe_dir)
    report.action = "applied" if (result.overlay_files or result.applied) else "pinned"
    return report


# ---------------------------------------------------------------------------
# Workspace files
# ---------------------------------------------------------------------------


ROSDEP_PIP = """
## PYTHON REQUIREMENTS FOR THE BCR DEPENDENCY SOURCE (distros/<distro>/requirements.txt)

# The rosdep-python3-* proxies' bcr branches take packages from this hub.
pip = use_extension("@rules_python//python/extensions:pip.bzl", "pip")

[
    pip.parse(
        hub_name = "rosdep_pip",
        python_version = v,
        requirements_lock = "//:requirements.txt",
        target_platforms = [
            "linux_aarch64",
            "linux_x86_64",
            "osx_aarch64",
            "osx_x86_64",
        ],
    )
    for v in PYTHON_VERSIONS
]

use_repo(pip, "rosdep_pip")
"""


def render_module(packages: Dict[str, str], proxies: Dict[str, str], infra_versions: Dict[str, str],
                  overrides: bool, requirements: bool = False, vendored: bool = False,
                  proto_toolchains: bool = False,
                  qt_toolchains: bool = False) -> str:
    """
    MODULE.bazel for the workspace. `packages` and `proxies` map module name to
    its path relative to the workspace root.
    """
    lines = [ci.get_copyright_header().rstrip("\n"), ci.render_module_header(WORKSPACE_MODULE_NAME).rstrip("\n"), ""]
    if overrides:
        lines += [
            "## KNOWN-GOOD THIRD-PARTY VERSIONS (copied from distros/<distro>/overrides.MODULE.bazel)",
            "",
            f'include("//:{OVERRIDES_FILE}")',
            "",
        ]
    if vendored:
        lines += [
            "## VENDORED MODULES, POINTED AT THE ROSDEP PROXIES (copied from distros/rosdep/vendored/)",
            "",
            f'include("//:{VENDORED_OVERRIDES_FILE}")',
            "",
        ]
    lines += ["## RCR INFRASTRUCTURE (rules not yet moved out of the registry)", ""]
    for name in sorted(infra_versions):
        lines.append(f'bazel_dep(name = "{name}", version = "{infra_versions[name]}")')
    for title, modules in (("ROSDEP PROXIES (distros/rosdep/)", proxies),
                           ("PACKAGES (src/, with their recipes applied)", packages)):
        lines += ["", f"## {title}", ""]
        for name in sorted(modules):
            lines += [
                f'bazel_dep(name = "{name}")',
                f'local_path_override(module_name = "{name}", path = "{modules[name]}")',
            ]
    if proto_toolchains:
        # Ahead of protobuf's own from-source toolchains, which match any
        # platform: a system dependency source generates and links protobuf C++
        # with its own protoc and libprotobuf.
        lines += [
            "",
            "## PROTOBUF TOOLCHAINS FOR THE SYSTEM DEPENDENCY SOURCES",
            "",
            f'register_toolchains("@{PROTO_TOOLCHAIN_PROXY}//toolchains:all")',
        ]
    if qt_toolchains:
        lines += [
            "",
            "## QT6 CODEGEN TOOLCHAINS (per-OS locked moc/uic/rcc, bcr rules_qt fallback)",
            "",
            f'register_toolchains("@{QT_TOOLCHAIN_PROXY}//toolchains:all")',
        ]
    text = "\n".join(lines) + "\n" + ci.render_module_toolchains()
    return text + ROSDEP_PIP if requirements else text


def unpinned_proxy_deps(proxy_dirs: Dict[str, Path], overrides_text: str) -> Dict[str, List[str]]:
    """
    Libraries that rosdep proxies declare without a version (they rely on the
    distribution's overrides.MODULE.bazel to pin them) but that the overrides
    don't pin: {module: [proxies needing it]}.
    """
    from tools.dev.generate_rosdep import parse_pins, versionless_deps

    pinned = set(parse_pins(overrides_text))
    missing: Dict[str, List[str]] = {}
    for name, d in sorted(proxy_dirs.items()):
        module = d / "MODULE.bazel"
        for dep in versionless_deps(module.read_text()) if module.exists() else []:
            if dep not in pinned:
                missing.setdefault(dep, []).append(name)
    return missing


# Flags the dev workspace needs because distros/<distro>/overrides.MODULE.bazel
# moves the hermetic LLVM toolchain to upstream main (which the system
# dependency sources need for libstdc++) without the RCR's llvm patches.
UPSTREAM_LLVM_FLAGS = """\
# Upstream hermetic-llvm (see distros/<distro>/overrides.MODULE.bazel):
# - It enables supports_dynamic_linker on Linux, so every cc_library would also
#   link its own lib<name>.so, colliding with the cc_shared_library targets the
#   recipes give the same file name. 0.8.25 didn't have the feature.
# - Its header search paths are execroot-relative, which cargo build scripts
#   (cc-rs, run from CARGO_MANIFEST_DIR) can't resolve; the RCR patched this.
common --features=-supports_dynamic_linker
common --host_features=-supports_dynamic_linker
common --@@rules_rs++rules_rust+rules_rust//cargo/settings:experimental_symlink_execroot=true"""


def dep_sources(rosdep_dir: Path) -> List[str]:
    """
    The system dependency sources the rosdep module defines (one lock manifest
    each). A manifest with `dependency_source: false` only locks a root
    filesystem (the base that closure tests run in) and is not a source.
    """
    out = []
    for p in sorted((rosdep_dir / "rosdep" / "platforms").glob("*.yaml")):
        if (yaml.safe_load(p.read_text()) or {}).get("dependency_source", True):
            out.append(p.stem)
    return out


DEP_SOURCE_CPUS = ("x86_64", "aarch64")

# REP 2000 supported OS dependency sources per ROS 2 distribution.
# `bcr` (the default hermetic from-source build) is supported for every distro.
DISTRO_SOURCES: Dict[str, Tuple[str, ...]] = {
    "humble": ("ubuntu-jammy",),
    "jazzy": ("rhel-9", "ubuntu-noble"),
    "lyrical": ("debian-trixie", "fedora-44", "fedora-45", "rhel-10", "ubuntu-resolute"),
    "rolling": ("debian-trixie", "fedora-44", "fedora-45", "rhel-10", "ubuntu-resolute"),
}


# Modules in distros/rosdep/vendored/overrides.MODULE.bazel that are only
# brought into the dependency graph by ROS gz_*_vendor packages (absent in
# Humble and in non-simulation variants). Bazel rejects single_version_override
# for modules not present in the dependency graph.
GZ_VENDOR_ONLY_MODULES = frozenset({
    "dartsim", "freeimage", "gz-common", "gz-fuel-tools", "gz-gui", "gz-math",
    "gz-msgs", "gz-physics", "gz-plugin", "gz-rendering", "gz-sensors",
    "gz-sim", "gz-tools", "gz-transport", "gz-utils", "ode", "sdformat",
})

# Subset of GZ_VENDOR_ONLY_MODULES used directly by ros_gz packages when
# gz_*_vendor packages are absent (e.g. Humble).
ROS_GZ_DIRECT_MODULES = frozenset({
    "gz-math", "gz-msgs", "gz-transport", "gz-utils",
})

ROS_GZ_PACKAGES = frozenset({"ros_gz_bridge", "ros_gz_image", "ros_gz_sim"})


def filter_vendored_overrides(text: str, packages: Dict[str, str]) -> str:
    """Drop Gazebo-only vendored overrides that are not in the dependency graph."""
    if any(p.startswith("gz_") and p.endswith("_vendor") for p in packages):
        return text
    if any(p in ROS_GZ_PACKAGES for p in packages):
        drop = GZ_VENDOR_ONLY_MODULES - ROS_GZ_DIRECT_MODULES
    elif "rviz_default_plugins" in packages:
        drop = GZ_VENDOR_ONLY_MODULES - frozenset({"gz-math", "gz-utils"})
    else:
        drop = GZ_VENDOR_ONLY_MODULES
    blocks = re.split(r"\n(?=(?:single_version_override|archive_override|git_override|local_path_override)\()", text)
    kept = []
    for block in blocks:
        m = re.search(r'module_name\s*=\s*"([^"]+)"', block)
        if m and m.group(1) in drop:
            continue
        kept.append(block)
    return "\n".join(kept)


def distro_dep_sources(distro: str, rosdep_dir: Path) -> List[str]:
    """Dependency sources supported by `distro` that exist in `rosdep_dir`."""
    available = dep_sources(rosdep_dir)
    allowed = DISTRO_SOURCES.get(distro)
    if allowed is None:
        return available
    allowed_set = set(allowed)
    return [s for s in available if s in allowed_set]


def host_cpu() -> str:
    """The host's CPU in @platforms//cpu terms."""
    machine = platform.machine().lower()
    return {"amd64": "x86_64", "arm64": "aarch64"}.get(machine, machine)


def container_sources(rosdep_dir: Path) -> List[str]:
    """Sources whose lock file has a root filesystem to run tests in (@rosdep//container:<source>)."""
    out = []
    for lock in sorted((rosdep_dir / "rosdep" / "platforms").glob("*.lock.json")):
        if json.loads(lock.read_text()).get("rootfs"):
            out.append(lock.name[:-len(".lock.json")])
    sources = set(dep_sources(rosdep_dir))
    return [s for s in out if s in sources]


def render_dep_source_configs(sources: List[str], host: str = "x86_64", containers: Iterable[str] = ()) -> str:
    """
    Configs per system dependency source. `--config=<source>-<cpu>` targets
    that source's platform for one CPU; `--config=<source>` is the host's CPU.
    Each platform (in the rosdep module) selects the proxies' system branches
    and the matching C and C++ runtimes, and goes in the output directory name
    so each source and CPU keeps its own outputs. Only the host CPU's platform
    is also an execution platform (after the host one, so build actions stay
    on the host): tests need an execution platform with all of the target's
    constraints. A source with a root filesystem (`containers`) runs its tests
    inside it with --run_under, on either CPU: a foreign CPU's tests run under
    qemu-user, so it gets the execution platform too.
    """
    lines = []
    for source in sources:
        for cpu in DEP_SOURCE_CPUS:
            platform_label = f"@rosdep//platforms:{source}-{cpu}"
            config = f"{source}-{cpu}"
            lines += [
                f"common:{config} --platforms={platform_label}",
                f"common:{config} --experimental_platform_in_output_dir",
                # The source's proto toolchain runs the protoc release of its
                # own libprotobuf, which protobuf otherwise rejects for not
                # being the Bazel module's release.
                f"common:{config} --@protobuf//bazel/flags:allow_nonstandard_protoc",
            ]
            if cpu == host or source in containers:
                lines.append(f"common:{config} --extra_execution_platforms=//platforms:linux,{platform_label}")
            if source in containers:
                # Tests run inside the distribution's own root filesystem, a
                # foreign architecture's under qemu-user.
                lines.append(f"test:{config} --run_under=@rosdep//container:{source}")
        if host in DEP_SOURCE_CPUS:
            lines.append(f"common:{source} --config={source}-{host}")
    return "\n".join(lines)


# Portable builds: binaries link every ROS package and rosdep proxy statically
# instead of through shared libraries (see @rosdep//:linkage). Opt-in, and only
# meaningful with the bcr dependency source.
PORTABLE_CONFIG = """\
# Portable (fully statically linked) binaries: --config=portable. Unlike
# --dynamic_mode=off, this removes the shared-library boundaries themselves
# (collect_transitive_dynamic_deps collects nothing), so only use it with the
# bcr source and dependencies whose licences allow static linking.
common:portable --@rosdep//:linkage=static"""


def render_bazelrc(distro: str, layers: List[str], tmpdir: str, repo_root: Path,
                   sources: Optional[List[str]] = None, containers: Iterable[str] = (),
                   packages: Optional[Iterable[str]] = None) -> str:
    variants = "\n".join(f"common:{layer} --target_pattern_file=ros-{layer}.txt" for layer in layers)
    pkg_set = set(packages) if packages is not None else None
    prefix_lines = [
        "# Distribution install prefix (drives ament_package, ros_workspace, and @rosdep//packaging).",
        f"common --@rosdep//packaging:prefix=opt/ros/{distro}",
    ]
    if pkg_set is None or "ament_package" in pkg_set:
        prefix_lines.append(f"common --@ament_package//bazel:install_prefix=/opt/ros/{distro}")
    if pkg_set is not None and "ros_workspace" in pkg_set:
        prefix_lines.append(f"common --@ros_workspace//:install_prefix=/opt/ros/{distro}")
    variants += "\n\n" + "\n".join(prefix_lines)
    variants += "\n\n" + UPSTREAM_LLVM_FLAGS
    variants += "\n\n" + PORTABLE_CONFIG
    if sources:
        variants += ("\n\n# Dependency sources: build against system packages instead of BCR sources\n"
                     "# (distros/README.md, \"Dependency sources\").\n" + render_dep_source_configs(sources, host_cpu(), containers))
    text = ci.render_bazelrc(distro, variants, tmpdir)
    # The CI workspace sits directly under the repository root; this one can be
    # anywhere, so point the registries at the repository by absolute path.
    text = text.replace("file:///%workspace%/..", f"file://{repo_root}")
    return text.replace("common --vendor_dir=vendor\n", "")


def render_bazelignore() -> str:
    return ci.render_bazelignore() + f"{SRC_DIR}\n"


SOURCE_SUFFIXES = (".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp", ".hxx", ".py", ".msg", ".srv", ".action")


def unreferenced_sources(package_dir: Path) -> List[str]:
    """
    Source files upstream builds that no BUILD or .bzl file in the package
    mentions. Upstream adds files the recipe's explicit file lists then miss
    (a new source, a new test, a new Python module); this is a cheap hint at
    where to look. A C/C++ or interface file counts as built upstream if
    CMakeLists.txt names it (or its stem, as test macros do); a Python file if
    it sits in a Python package (a directory with __init__.py) outside test/.
    Packages whose BUILD files use glob() are skipped.
    """
    cmake = (package_dir / "CMakeLists.txt").read_text(errors="replace") \
        if (package_dir / "CMakeLists.txt").exists() else ""
    build_text = ""
    for path in package_dir.rglob("*"):
        if path.is_file() and (path.name in ("BUILD", "BUILD.bazel") or path.suffix == ".bzl"):
            build_text += path.read_text(errors="replace")
    if not build_text or "glob(" in build_text:
        return []
    missing = []
    for path in sorted(package_dir.rglob("*")):
        if path.is_file() and path.suffix in SOURCE_SUFFIXES and ".git" not in path.parts:
            rel = path.relative_to(package_dir)
            if rel.parts[0] in ("doc", "docs", "example", "examples"):
                continue
            if path.suffix == ".py":
                upstream_builds = (path.parent / "__init__.py").exists() and rel.parts[0] != "test"
            else:
                upstream_builds = path.name in cmake or re.search(rf"\b{re.escape(path.stem)}\b", cmake)
            if not upstream_builds:
                continue
            # A file counts as mentioned by name ("a.cpp"), by stem ("a", as macros that
            # loop over test names use) or by path without extension.
            if not any(token in build_text for token in (
                    f"{path.name}\"", f"\"{path.stem}\"", f"/{path.stem}\"")):
                missing.append(str(rel))
    return missing


_BAZEL_DEP_NAME = re.compile(r'(?m)^\s*bazel_dep\(\s*name = "([^"]+)"')


def outside_workspace(module_files: Dict[str, Path], ros_modules: set) -> Dict[str, List[str]]:
    """
    Packages that (directly or transitively) depend on a ROS package that isn't
    in the workspace, mapped to the missing packages. Bazel would take those
    from the RCR registry, whose modules still use @rosdistro//cc targets, so
    the same library could end up linked twice: these are left out of the
    variant target files.
    """
    deps = {name: set(_BAZEL_DEP_NAME.findall(path.read_text())) for name, path in module_files.items()}
    missing_direct = {name: sorted(d for d in ds if d in ros_modules and d not in module_files)
                      for name, ds in deps.items()}
    result: Dict[str, List[str]] = {}

    def missing(name: str, seen: set) -> set:
        if name in seen:
            return set()
        seen.add(name)
        found = set(missing_direct.get(name, ()))
        for d in deps.get(name, ()):
            if d in module_files:
                found |= missing(d, seen)
        return found

    for name in module_files:
        m = missing(name, set())
        if m:
            result[name] = sorted(m)
    return result


def needed_modules(roots: set, module_files: Dict[str, Path], ros_modules: set) -> set:
    """ROS packages reachable from `roots` through bazel_deps that the workspace lacks."""
    needed: set = set()
    seen: set = set()
    stack = list(roots)
    while stack:
        name = stack.pop()
        if name in seen or name not in module_files:
            continue
        seen.add(name)
        for dep in _BAZEL_DEP_NAME.findall(module_files[name].read_text()):
            if dep in module_files:
                stack.append(dep)
            elif dep in ros_modules:
                needed.add(dep)
    return needed


def write_if_changed(path: Path, text: str) -> None:
    if not path.exists() or path.read_text() != text:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


def latest_version(modules_dir: Path, name: str) -> str:
    versions = [v.name for v in (modules_dir / name).iterdir() if v.is_dir() and v.name != "0.0.0"]
    from tools.dev.generate_rosdep import _version_key
    return max(versions, key=_version_key)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--distro", required=True)
    parser.add_argument("--variant", required=True,
                        help="Layer to check out: ros_core, ros_base, desktop, perception, simulation, "
                             "desktop_full or rosdistro.")
    parser.add_argument("--release", default=None,
                        help="Dated rosdistro release tag (e.g. 2026-10-05) pinned in "
                             "distros/<distro>/releases/<release>.repos.")
    parser.add_argument("--workspace", default=DEFAULT_WORKSPACE,
                        help=f"Workspace directory, relative to the repository root (default {DEFAULT_WORKSPACE}).")
    parser.add_argument("--repo", action="append", help="Only sync these repositories (repeatable).")
    parser.add_argument("--rebase", action="store_true",
                        help="Rebase clones with unsaved work onto their new pins.")
    parser.add_argument("--force", action="store_true",
                        help="Reset clones to their pin and recipe even if that loses work.")
    parser.add_argument("--no-checkout", action="store_true", help="Don't clone missing repositories.")
    parser.add_argument("--tmpdir", default=os.environ.get("TMPDIR", "/tmp"))
    parser.add_argument("--report", type=Path, help="Write a JSON report here.")
    args = parser.parse_args()

    repo_root = Path(os.environ.get("BUILD_WORKSPACE_DIRECTORY", ".")).resolve()
    distro_dir = repo_root / "distros" / args.distro
    layer_file = distro_dir / "repos" / f"{args.variant}.repos"
    if not layer_file.exists():
        sys.exit(f"error: {layer_file} does not exist")
    workspace = (repo_root / args.workspace).resolve()
    src = workspace / SRC_DIR
    repos = rl.read_layer(layer_file)
    layers = rl.layer_chain(layer_file)
    branch = rl.branch_name(args.distro)
    all_repos = rl.distro_pins(distro_dir)
    release_file: Optional[Path] = None
    if args.release:
        release_file = distro_dir / "releases" / f"{args.release}.repos"
        if not release_file.exists():
            sys.exit(
                f"error: {release_file} does not exist; generate it first with:\n"
                f"  bazel run //tools/dev:resolve_release -- --distro {args.distro} --release {args.release}"
            )
        release_repos = rl.read_layer(release_file)
        repos, fallbacks = apply_release_pins(repos, release_repos, all_layer=(args.variant == rl.ALL_REPOS_LAYER))
        all_repos.update(release_repos)
        if fallbacks:
            print(f"Note: {len(fallbacks)} variant repo(s) absent from {release_file.name}, "
                  f"using dev pins: {', '.join(fallbacks)}")

    try:
        if not args.no_checkout:
            src_desc = (
                f"{layer_file.relative_to(repo_root)} @ {release_file.relative_to(repo_root)}"
                if release_file else str(layer_file.relative_to(repo_root))
            )
            print(f"Checking out {len(repos)} repositories from {src_desc} ...")
            run_vcs_import_repos(repos, src)
    except rl.RecipeError as e:
        sys.exit(f"error: {e}")

    rosdistro_repos = rl.read_layer(distro_dir / "repos" / f"{rl.ALL_REPOS_LAYER}.repos")
    bazel_repos_file = distro_dir / "repos" / rl.BAZEL_REPOS_FILE
    # Recomputed from scratch every run, so repositories stop being added once
    # nothing needs them.
    bazel_repos: Dict[str, dict] = {}
    extra_file = workspace / EXTRA_REPOS_FILE
    extra: List[str] = []
    from tools.dev.generate_rosdep import latest_modules
    ros_modules = set(latest_modules(repo_root / "modules")) - set(INFRA_MODULES)
    foreign_variants = {"ros_core", "ros_base", "desktop", "perception", "simulation", "desktop_full"} - set(layers)
    repo_of: Optional[Dict[str, str]] = None
    selected = set(args.repo) if args.repo else None
    synced: Dict[str, RepoReport] = {}

    def sync_all(names: List[str]) -> None:
        """Apply recipes to clones not synced yet this run (so their Bazel files exist)."""
        for name in names:
            if name in synced:
                continue
            pin = str(all_repos[name]["version"]) if name in all_repos else str(repos[name]["version"])
            repo_dir = src / name
            if not (repo_dir / ".git").exists():
                synced[name] = RepoReport(name=name, pin=pin, action="missing", detail="not checked out")
                continue
            if selected is not None and name not in selected:
                synced[name] = RepoReport(name=name, pin=pin, action="not selected")
                continue
            try:
                synced[name] = sync_repo(repo_dir, name, pin, distro_dir / "recipes" / name, branch,
                                         args.rebase, args.force)
            except rl.RecipeError as e:
                synced[name] = RepoReport(name=name, pin=pin, action="failed", detail=str(e))

    if args.no_checkout and extra_file.exists():
        # Keep the extra repositories a previous run added, without cloning anything new.
        extra = sorted(n for n in rl.read_layer(extra_file) if n in all_repos and n not in repos)
    for _ in range(10):
        if extra and not args.no_checkout:
            write_if_changed(extra_file, render_extra_repos(extra, all_repos))
            try:
                run_vcs_import(extra_file, src)
            except rl.RecipeError as e:
                sys.exit(f"error: {e}")
        sync_all(sorted(repos) + extra)
        found: Dict[str, Path] = {}
        for name in list(repos) + extra:
            repo_dir = src / name
            if (repo_dir / ".git").exists():
                for pkg, path in rl.find_packages(repo_dir).items():
                    if (repo_dir / path / "MODULE.bazel").exists():
                        found[pkg] = repo_dir / path / "MODULE.bazel"
        # Only the variant's own packages are roots: an extra repository is there for
        # the packages something needs, not for everything else it holds.
        layer_packages = {pkg for name in repos for pkg in rl.find_packages(src / name)
                          if (src / name / ".git").exists()}
        roots = {p for p in found if p in layer_packages and p not in foreign_variants}
        needed = needed_modules(roots, found, ros_modules)
        if not needed or args.no_checkout:
            break
        if repo_of is None:
            repo_of = package_repositories(args.distro, layer_file)
        wanted = set()
        for m in needed:
            if m in repo_of and repo_of[m] in all_repos:
                wanted.add(repo_of[m])
            elif m not in repo_of:
                found_repo = module_source_repo(repo_root / "modules", m)
                if found_repo:
                    name, entry = found_repo
                    if name not in rosdistro_repos:
                        bazel_repos[name] = entry
                        all_repos[name] = entry
                    wanted.add(name)
        new = sorted(wanted - set(repos) - set(extra))
        if not new:
            break
        print(f"Bazel files need {len(needed)} more packages; adding repositories {', '.join(new)}")
        extra = sorted(set(extra) | set(new))
    for name in extra:
        repos[name] = all_repos[name]
    if not args.no_checkout:
        if not bazel_repos and bazel_repos_file.exists():
            bazel_repos_file.unlink()
        if bazel_repos:
            write_if_changed(bazel_repos_file, render_extra_repos(sorted(bazel_repos), bazel_repos, [
                "# Generated by //tools/dev:setup_workspace -- do not edit by hand.",
                "# Repositories outside rosdistro that this distribution's Bazel files depend on,",
                "# pinned to the commits the RCR modules in ./modules build.",
            ]))
        if extra:
            write_if_changed(extra_file, render_extra_repos(extra, all_repos))
        elif extra_file.exists():
            extra_file.unlink()

    reports: List[RepoReport] = []
    for name in sorted(repos):
        report = synced[name]
        repo_dir = src / name
        if report.action != "missing":
            report.packages = rl.find_packages(repo_dir)
            report.without_bazel = sorted(p for p, path in report.packages.items()
                                          if not (repo_dir / path / "MODULE.bazel").exists())
            for pkg, path in report.packages.items():
                if pkg not in report.without_bazel:
                    missing = unreferenced_sources(repo_dir / path)
                    if missing:
                        report.unreferenced[pkg] = missing
        reports.append(report)

    # Workspace files.
    packages: Dict[str, str] = {}
    by_layer: Dict[str, List[str]] = {}
    layer_repos: Dict[str, Set[str]] = {}
    for layer in layers:
        filter_file = distro_dir / "repos" / f"{layer}.txt"
        if filter_file.exists():
            layer_repos[layer] = {
                line.strip() for line in filter_file.read_text().splitlines()
                if line.strip() and not line.lstrip().startswith("#")
            }
        else:
            layer_repos[layer] = set(rl.read_layer(distro_dir / "repos" / f"{layer}.repos"))
    for r in reports:
        for pkg, path in r.packages.items():
            if pkg in r.without_bazel:
                continue
            packages[pkg] = os.path.relpath(src / r.name / path, workspace)
            for layer, names in layer_repos.items():
                if r.name in names:
                    by_layer.setdefault(layer, []).append(pkg)
    excluded = outside_workspace({p: workspace / path / "MODULE.bazel" for p, path in packages.items()},
                                 ros_modules)
    rosdep_dir = repo_root / ROSDEP_DIR
    proxies = {d.name: os.path.relpath(d, workspace)
               for d in sorted([rosdep_dir / "rosdep"] + list(rosdep_dir.glob("rosdep-*")))
               if (d / "MODULE.bazel").exists()}
    real_proxies = dict(proxies)
    proxies.update({SHIM_PREFIX + d.name: os.path.relpath(d, workspace)
                    for d in sorted((rosdep_dir / SHIMS_DIR).glob("*")) if (d / "MODULE.bazel").exists()})
    vendored_src = rosdep_dir / VENDORED_DIR
    has_vendored = (vendored_src / OVERRIDES_FILE).exists()
    has_proto_toolchains = (rosdep_dir / PROTO_TOOLCHAIN_PROXY / "toolchains" / "BUILD.bazel").exists()
    has_qt_toolchains = (rosdep_dir / QT_TOOLCHAIN_PROXY / "toolchains" / "BUILD.bazel").exists()
    infra = {name: latest_version(repo_root / "modules", name) for name in INFRA_MODULES}

    overrides_src = distro_dir / OVERRIDES_FILE
    has_overrides = overrides_src.exists()
    pins_text = (overrides_src.read_text() if has_overrides else "") + (
        (vendored_src / OVERRIDES_FILE).read_text() if has_vendored else "")
    missing = unpinned_proxy_deps({name: workspace / path for name, path in real_proxies.items()}, pins_text)
    if missing:
        sys.exit("error: these rosdep proxies depend on libraries without a version, and "
                 f"{overrides_src.relative_to(repo_root)} doesn't pin them with single_version_override "
                 "(`bazel run //tools/dev:generate_rosdep -- write` adds pins):\n"
                 + "\n".join(f"  {m}: needed by {', '.join(ps)}" for m, ps in sorted(missing.items())))
    if has_overrides:
        write_if_changed(workspace / OVERRIDES_FILE, overrides_src.read_text())
    requirements_src = distro_dir / "requirements.txt"
    has_requirements = requirements_src.exists()
    if has_requirements:
        write_if_changed(workspace / "requirements.txt", requirements_src.read_text())
    if has_vendored:
        write_if_changed(
            workspace / VENDORED_OVERRIDES_FILE,
            filter_vendored_overrides((vendored_src / OVERRIDES_FILE).read_text(), packages),
        )
        for f in sorted(vendored_src.iterdir()):
            if f.name != OVERRIDES_FILE:
                write_if_changed(workspace / VENDORED_DIR / f.name, f.read_text())
    write_if_changed(workspace / "MODULE.bazel", render_module(
        packages, proxies, infra, has_overrides, has_requirements, has_vendored, has_proto_toolchains, has_qt_toolchains))
    supported_sources = distro_dep_sources(args.distro, rosdep_dir)
    supported_containers = [s for s in container_sources(rosdep_dir) if s in set(supported_sources)]
    write_if_changed(workspace / ".bazelrc", render_bazelrc(args.distro, layers, args.tmpdir, repo_root,
                                                            supported_sources, supported_containers,
                                                            packages=packages))
    write_if_changed(workspace / ".bazelignore", render_bazelignore())
    write_if_changed(workspace / "downloader.cfg", ci.render_downloader_config())
    write_if_changed(workspace / ci.WORKSPACE_PLATFORMS_DIR / "BUILD.bazel", ci.render_platforms_build_file())
    underlays = [layer for layer in layers if layer in packages]  # layers with a metapackage
    write_if_changed(workspace / "BUILD.bazel",
                     ci.get_copyright_header() + ci.render_underlay_build_file(underlays))
    has_closure_test = ci.CLOSURE_TEST_PACKAGE in packages and ci.CLOSURE_TEST_PACKAGE not in excluded
    if has_closure_test:
        write_if_changed(
            workspace / "closure" / "BUILD.bazel",
            ci.render_closure_build_file(has_fastrtps_dynamic="rmw_fastrtps_dynamic_cpp" in packages),
        )
    for layer in layers:
        patterns = [f"@{p}//..." for p in sorted(by_layer.get(layer, [])) if p not in excluded]
        if has_closure_test and ci.CLOSURE_TEST_PACKAGE in by_layer.get(layer, []):
            patterns.append("//closure/...")
        write_if_changed(workspace / f"ros-{layer}.txt", "\n".join(patterns) + "\n")
    write_if_changed(
        workspace / ".rcr-workspace.json",
        json.dumps(
            {
                "distro": args.distro,
                "variant": args.variant,
                "release": args.release,
            },
            indent=2,
        ) + "\n",
    )

    # Report.
    failed = [r for r in reports if r.action in ("failed", "missing")]
    for r in reports:
        if r.action not in ("unchanged", "not selected"):
            print(f"  {r.name}: {r.action}" + (f" -- {r.detail}" if r.detail else ""))
    without = sorted(p for r in reports for p in r.without_bazel)
    unreferenced = {p: m for r in reports for p, m in r.unreferenced.items()}
    if unreferenced:
        print(f"  {sum(len(m) for m in unreferenced.values())} source files in {len(unreferenced)} packages "
              "aren't mentioned by any BUILD file (see --report for the list); new upstream files may need adding")
    for pkg in sorted(excluded):
        print(f"  {pkg}: left out of the target files; depends on {', '.join(excluded[pkg])}, "
              "which isn't in the workspace")
    print(f"Workspace at {workspace}: {len(packages)} packages with Bazel files, "
          f"{len(without)} without, {len(proxies)} rosdep proxies.")
    if args.report:
        args.report.write_text(json.dumps({
            "distro": args.distro, "variant": args.variant, "workspace": str(workspace),
            "repositories": [asdict(r) for r in reports],
            "packages_without_bazel": without,
            "packages_depending_outside_workspace": excluded,
        }, indent=2) + "\n")
    if failed:
        print(f"{len(failed)} repositories need attention: {', '.join(r.name for r in failed)}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
