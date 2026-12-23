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
Point the BCR modules that ROS `*_vendor` packages wrap (Gazebo, sdformat,
DART) at the rosdep proxies, so a vendored library builds against the same
third-party libraries as the rest of the workspace: the distribution's own
packages on a system dependency source, the BCR modules on `bcr`.

    bazel run //tools/dev:vendor_shims

A vendored module names its third-party libraries with plain `bazel_dep`s
(`bazel_dep(name = "tinyxml2", ...)`) and uses them as `@tinyxml2`. Bzlmod
resolves a repository name through the module's own MODULE.bazel, so changing
that one line to

    bazel_dep(name = "rosdep-shim-tinyxml2", repo_name = "tinyxml2")

sends every `@tinyxml2//...` label in the module's BUILD files to a shim,
without touching the BUILD files. The shim holds an alias for each label of
the BCR module that a rosdep proxy wraps, pointing at the proxy's target
(`@rosdep-tinyxml2//:tinyxml2_library`), which follows the dependency source.

Reads distros/rosdep/vendored.yaml (the vendored modules and their versions)
and the proxies in distros/rosdep/, and writes:

    distros/rosdep/shims/<bcr module>/     one shim module per remapped library
    distros/rosdep/vendored/<module>.patch the MODULE.bazel change, per module
    distros/rosdep/vendored/overrides.MODULE.bazel
                                           pins each vendored module and applies
                                           its patch; setup_workspace includes it
"""

import argparse
import difflib
import os
import re
import shutil
import sys
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Set, Tuple

import requests
import yaml

ROSDEP_DIR = Path("distros") / "rosdep"
CONFIG_FILE = "vendored.yaml"
SHIMS_DIR = "shims"
VENDORED_DIR = "vendored"
# Hand-written patches that vendored.yaml's `patches` names.
PATCHES_DIR = "patches"
OVERRIDES_FILE = "overrides.MODULE.bazel"
SHIM_PREFIX = "rosdep-shim-"
BCR_URL = "https://bcr.bazel.build/modules/{name}/{version}/MODULE.bazel"
# Registries a workspace reads, in order, relative to the repository root.
LOCAL_REGISTRIES = (Path("modules"), Path("bcr_staging") / "modules")

COPYRIGHT = """# Copyright 2026 Open Source Robotics Foundation, Inc.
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

_SHARED_RE = re.compile(r'cc_shared_library\(\s*name = "([^"]+)"')
_ALIAS_RE = re.compile(r'alias\(\s*name = "([^"]+)",\s*actual = "(@[^"]+)"')
_BAZEL_DEP_RE = re.compile(r'^bazel_dep\(name = "([^"]+)"(.*?)\)', re.M)
_ATTR_RE = re.compile(r'(\w+) = ("[^"]*"|True|False)')

# (package, target name) within a BCR module.
Label = Tuple[str, str]
# (proxy module, target name).
ProxyTarget = Tuple[str, str]


def parse_label(label: str) -> Tuple[str, str, str]:
    """`@repo`, `@repo//pkg` or `@repo//pkg:name` -> (repo, package, name)."""
    repo, _, rest = label[1:].partition("//")
    if not rest:
        return repo, "", repo
    pkg, sep, name = rest.partition(":")
    return repo, pkg, name if sep else pkg.rsplit("/", 1)[-1]


def _preference(target: str) -> Tuple[int, int, str]:
    # A cc_library facade (`foo_library`) over a shared-library wrapper that
    # happens to alias the same label, then the shortest name.
    return (0 if target.endswith("_library") else 1, len(target), target)


def wrapped_labels(rosdep_dir: Path) -> Dict[str, Dict[Label, ProxyTarget]]:
    """
    For each BCR module, the labels the rosdep proxies wrap with an alias and
    the proxy target that wraps each. A proxy split by dependency source keeps
    its BCR targets in bcr/BUILD.bazel; an unsplit one in BUILD.bazel.
    """
    found: Dict[str, Dict[Label, List[ProxyTarget]]] = {}
    for proxy in sorted(rosdep_dir.glob("rosdep-*")):
        build = proxy / "bcr" / "BUILD.bazel"
        if not build.exists():
            build = proxy / "BUILD.bazel"
        if not build.exists():
            continue
        for target, actual in _ALIAS_RE.findall(build.read_text()):
            repo, pkg, name = parse_label(actual)
            if repo.startswith("rosdep"):
                continue
            found.setdefault(repo, {}).setdefault((pkg, name), []).append((proxy.name, target))
    return {
        repo: {label: min(targets, key=lambda t: _preference(t[1])) for label, targets in labels.items()}
        for repo, labels in found.items()
    }


def shared_targets(rosdep_dir: Path) -> Dict[str, Set[str]]:
    """Per proxy, the targets that are a shared library: a cc_shared_library, or an alias of a BCR `*_shared` target."""
    shared: Dict[str, Set[str]] = {}
    for proxy in sorted(rosdep_dir.glob("rosdep-*")):
        build = proxy / "bcr" / "BUILD.bazel"
        if not build.exists():
            build = proxy / "BUILD.bazel"
        if not build.exists():
            continue
        text = build.read_text()
        names = set(_SHARED_RE.findall(text))
        names |= {target for target, actual in _ALIAS_RE.findall(text) if parse_label(actual)[2].endswith("_shared")}
        shared[proxy.name] = names
    return shared


def shared_counterpart(label: str, shared: Dict[str, Set[str]],
                       explicit: Optional[Dict[str, str]] = None) -> Optional[str]:
    """
    The shared library that goes with a proxy's library facade
    (`@rosdep-foo//:foo_library` -> `@rosdep-foo//:foo`), or None when the
    target is itself a shared library or has none (header-only libraries).
    """
    if explicit and label in explicit:
        return explicit[label]
    proxy, _, target = label[1:].partition("//:")
    names = shared.get(proxy, set())
    if target in names:
        return None
    base = target[:-len("_library")] if target.endswith("_library") else target
    for candidate in (base, base + "_shared", target + "_shared"):
        if candidate != target and candidate in names:
            return f"@{proxy}//:{candidate}"
    return None


def shim_labels(repo: str, wrapped: Dict[Label, ProxyTarget], extra: Dict[str, str]) -> Dict[Label, str]:
    """
    The aliases a shim holds: every wrapped label, the module's default target
    (`@repo`) when exactly one library facade stands for it, and the labels
    vendored.yaml adds by hand (`aliases`: label within the module -> target).
    """
    labels: Dict[Label, str] = {label: f"@{proxy}//:{target}" for label, (proxy, target) in wrapped.items()}
    if ("", repo) not in labels:
        libraries = sorted({(proxy, target) for (pkg, _), (proxy, target) in wrapped.items()
                            if pkg == "" and target.endswith("_library")})
        if len(libraries) == 1:
            labels[("", repo)] = f"@{libraries[0][0]}//:{libraries[0][1]}"
    for label, actual in (extra or {}).items():
        _, pkg, name = parse_label(f"@{repo}//{label}" if label else f"@{repo}")
        labels[(pkg, name)] = actual
    return labels


def render_shim(repo: str, labels: Dict[Label, str], shared: Optional[Dict[str, Set[str]]] = None,
                explicit: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    """
    A shim module's files, by path relative to its directory. A label whose
    proxy target has a shared library becomes a cc_dynamic_facade, so the
    vendored module links that shared library instead of the library's objects.
    """
    shared = shared or {}
    explicit = explicit or {}
    repos = {actual[1:].split("//")[0] for actual in labels.values()}
    repos |= {explicit[actual][1:].split("//")[0] for actual in labels.values() if actual in explicit}
    proxies = sorted(repos)
    module = [
        COPYRIGHT.rstrip("\n"),
        "",
        "# Generated by //tools/dev:vendor_shims. DO NOT EDIT.",
        "",
        "module(",
        f'    name = "{SHIM_PREFIX}{repo}",',
        '    version = "0.0.0",',
        ")",
        "",
        'bazel_dep(name = "rosdep", version = "0.0.0")',
    ] + [f'bazel_dep(name = "{p}", version = "0.0.0")' if p.startswith("rosdep") else f'bazel_dep(name = "{p}")'
         for p in proxies]
    files = {"MODULE.bazel": "\n".join(module) + "\n"}
    by_package: Dict[str, Dict[str, str]] = {}
    for (pkg, name), actual in labels.items():
        by_package.setdefault(pkg, {})[name] = actual
    for pkg, aliases in sorted(by_package.items()):
        counterparts = {name: shared_counterpart(actual, shared, explicit) for name, actual in aliases.items()}
        lines = [
            COPYRIGHT.rstrip("\n"),
            "",
            "# Generated by //tools/dev:vendor_shims. DO NOT EDIT.",
            f"# Stands in for the BCR module `{repo}` in the vendored modules (see",
            "# distros/rosdep/vendored.yaml): its labels, answered by the rosdep proxies.",
            "",
        ]
        if any(counterparts.values()):
            lines += ['load("@rosdep//cc:defs.bzl", "cc_dynamic_facade")', ""]
        lines.append('package(default_visibility = ["//visibility:public"])')
        for name in sorted(aliases):
            if counterparts[name]:
                lines += ["", "cc_dynamic_facade(", f'    name = "{name}",', f'    library = "{aliases[name]}",',
                          f'    shared = "{counterparts[name]}",', ")"]
            else:
                lines += ["", "alias(", f'    name = "{name}",', f'    actual = "{aliases[name]}",', ")"]
        files[os.path.join(pkg, "BUILD.bazel")] = "\n".join(lines) + "\n"
    return files


def rewrite_module(text: str, shims: Set[str], keep: Set[str]) -> str:
    """Point each `bazel_dep` that has a shim at it, keeping the name the module uses."""
    def sub(m: re.Match) -> str:
        name, rest = m.group(1), m.group(2)
        if name not in shims or name in keep:
            return m.group(0)
        attrs = dict(_ATTR_RE.findall(rest))
        attrs.pop("version", None)
        repo_name = attrs.pop("repo_name", f'"{name}"')
        extra = "".join(f", {k} = {v}" for k, v in attrs.items())
        return f'bazel_dep(name = "{SHIM_PREFIX}{name}", repo_name = {repo_name}{extra})'
    return _BAZEL_DEP_RE.sub(sub, text)


def render_patch(old: str, new: str) -> str:
    return "".join(difflib.unified_diff(
        old.splitlines(keepends=True), new.splitlines(keepends=True), "a/MODULE.bazel", "b/MODULE.bazel"))


def module_deps(text: str) -> List[str]:
    return [name for name, _ in _BAZEL_DEP_RE.findall(text)]


def read_module_file(repo_root: Path, name: str, version: str, fetch: Callable[[str], str]) -> str:
    """MODULE.bazel of a module version, from the first registry a workspace would find it in."""
    for registry in LOCAL_REGISTRIES:
        path = repo_root / registry / name / version / "MODULE.bazel"
        if path.exists():
            return path.read_text()
    return fetch(BCR_URL.format(name=name, version=version))


def render_overrides(versions: Dict[str, str], patched: Iterable[str],
                     extra_patches: Optional[Dict[str, List[str]]] = None) -> str:
    patched = set(patched)
    extra_patches = extra_patches or {}
    lines = [
        COPYRIGHT.rstrip("\n"),
        "",
        "# Generated by //tools/dev:vendor_shims from distros/rosdep/vendored.yaml. DO NOT EDIT.",
        "#",
        "# The BCR modules ROS *_vendor packages wrap, pinned, with their third-party",
        "# dependencies pointed at the rosdep proxies (distros/rosdep/shims/).",
    ]
    for name in sorted(versions):
        lines += ["", "single_version_override(", f'    module_name = "{name}",']
        patches = ([f"{name}.patch"] if name in patched else []) + list(extra_patches.get(name, []))
        if len(patches) == 1:
            lines += ["    patch_strip = 1,", f'    patches = ["//{VENDORED_DIR}:{patches[0]}"],']
        elif patches:
            lines += ["    patch_strip = 1,", "    patches = ["]
            lines += [f'        "//{VENDORED_DIR}:{p}",' for p in patches]
            lines += ["    ],"]
        lines += [f'    version = "{versions[name]}",', ")"]
    return "\n".join(lines) + "\n"


def generate(config: dict, rosdep_dir: Path, repo_root: Path,
             fetch: Callable[[str], str]) -> Tuple[Dict[str, Dict[str, str]], Dict[str, str], str, Dict[str, List[str]]]:
    """
    Returns (shim files by BCR module, patch by vendored module, overrides
    text, and for each vendored module the dependencies left on the BCR).
    """
    versions: Dict[str, str] = {str(k): str(v) for k, v in (config.get("modules") or {}).items()}
    keep = set(config.get("keep") or []) | set(versions)
    extra = config.get("aliases") or {}
    keep_in = {str(k): set(v or []) for k, v in (config.get("keep_in") or {}).items()}
    wrapped = wrapped_labels(rosdep_dir)
    available = {repo: shim_labels(repo, wrapped.get(repo, {}), extra.get(repo, {}))
                 for repo in set(wrapped) | set(extra)}
    available = {repo: labels for repo, labels in available.items() if labels and repo not in keep}

    used: Set[str] = set()
    patches: Dict[str, str] = {}
    left: Dict[str, List[str]] = {}
    for name, version in sorted(versions.items()):
        text = read_module_file(repo_root, name, version, fetch)
        deps = module_deps(text)
        used |= {d for d in deps if d in available and d not in keep_in.get(name, set())}
        kept = keep | keep_in.get(name, set())
        left[name] = sorted(d for d in deps
                            if (d not in available and d not in keep) or d in keep_in.get(name, set()))
        patch = render_patch(text, rewrite_module(text, set(available), kept))
        if patch:
            patches[name] = patch
    shared = shared_targets(rosdep_dir)
    qt_shim_needed = any("qt" in module_deps(read_module_file(repo_root, n, v, fetch))
                         and "qt" not in keep and "qt" not in keep_in.get(n, set())
                         for n, v in versions.items())
    if qt_shim_needed:
        available["qt"] = {}
        used.add("qt")
        for name, version in sorted(versions.items()):
            text = read_module_file(repo_root, name, version, fetch)
            kept = keep | keep_in.get(name, set())
            patch = render_patch(text, rewrite_module(text, set(available), kept))
            if patch:
                patches[name] = patch
    shims = {}
    for repo in sorted(used):
        if repo == "qt":
            shims["qt"] = {
                "MODULE.bazel": (
                    f"{COPYRIGHT}\n# Generated by //tools/dev:vendor_shims. DO NOT EDIT.\n\n"
                    'module(\n    name = "rosdep-shim-qt",\n    version = "0.0.0",\n)\n\n'
                    'bazel_dep(name = "rosdep-qt6-base-dev", version = "0.0.0")\n'
                ),
                "BUILD.bazel": (
                    f"{COPYRIGHT}\n# Generated by //tools/dev:vendor_shims. DO NOT EDIT.\n\n"
                    'package(default_visibility = ["//visibility:public"])\n\n'
                    'exports_files(["qt.bzl"])\n'
                ),
                "qt.bzl": (
                    f"{COPYRIGHT}\n# Generated by //tools/dev:vendor_shims. DO NOT EDIT.\n\n"
                    'load(\n    "@rosdep-qt6-base-dev//:qt.bzl",\n'
                    '    _qt_cc_binary = "qt_cc_binary",\n'
                    '    _qt_cc_library = "qt_cc_library",\n'
                    '    _qt_cc_shared_library = "qt_cc_shared_library",\n'
                    '    _qt_cc_test = "qt_cc_test",\n'
                    '    _qt_resource_via_qrc = "qt_resource_via_qrc",\n'
                    '    _qt_ui_library = "qt_ui_library",\n)\n\n'
                    "qt_cc_binary = _qt_cc_binary\n"
                    "qt_cc_library = _qt_cc_library\n"
                    "qt_cc_shared_library = _qt_cc_shared_library\n"
                    "qt_cc_test = _qt_cc_test\n"
                    "qt_resource_via_qrc = _qt_resource_via_qrc\n"
                    "qt_ui_library = _qt_ui_library\n"
                ),
            }
        else:
            shims[repo] = render_shim(repo, available[repo], shared, config.get("shared") or {})
            if repo == "qtbase":
                shims["qtbase"]["qt.bzl"] = (
                    f"{COPYRIGHT}\n# Generated by //tools/dev:vendor_shims. DO NOT EDIT.\n\n"
                    'load(\n    "@rosdep-qt6-base-dev//:qt.bzl",\n'
                    '    _qt_moc_file = "qt_moc_file",\n'
                    '    _qt_rcc_file = "qt_rcc_file",\n)\n\n'
                    "qt_moc_file = _qt_moc_file\n"
                    "qt_rcc_file = _qt_rcc_file\n"
                )
    extra_patches = {str(k): list(v or []) for k, v in (config.get("patches") or {}).items()}
    unknown = sorted(set(extra_patches) - set(versions))
    if unknown:
        raise ValueError(f"`patches` names modules that aren't in `modules`: {', '.join(unknown)}")
    return shims, patches, render_overrides(versions, patches, extra_patches), left


_PIN_RE = re.compile(r'single_version_override\(\s*module_name = "([^"]+)"')


def already_pinned(versions: Iterable[str], overrides: Dict[str, str]) -> Dict[str, List[str]]:
    """
    Vendored modules that a distribution's overrides.MODULE.bazel (name ->
    text) also pins. A module can have one override, and the vendored one
    carries the patch, so the version belongs in vendored.yaml alone.
    """
    wanted = set(versions)
    clashes: Dict[str, List[str]] = {}
    for name, text in sorted(overrides.items()):
        for module in sorted(set(_PIN_RE.findall(text)) & wanted):
            clashes.setdefault(module, []).append(name)
    return clashes


def write_tree(directory: Path, files: Dict[str, str]) -> None:
    if directory.exists():
        shutil.rmtree(directory)
    for rel, text in files.items():
        path = directory / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


def _fetch(url: str) -> str:
    r = requests.get(url, timeout=60)
    r.raise_for_status()
    return r.text


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.parse_args()
    repo_root = Path(os.environ.get("BUILD_WORKSPACE_DIRECTORY", ".")).resolve()
    rosdep_dir = repo_root / ROSDEP_DIR
    config = yaml.safe_load((rosdep_dir / CONFIG_FILE).read_text()) or {}
    distro_overrides = {str(p.relative_to(repo_root)): p.read_text()
                        for p in sorted((repo_root / "distros").glob(f"*/{OVERRIDES_FILE}"))}
    clashes = already_pinned(config.get("modules") or {}, distro_overrides)
    if clashes:
        sys.exit("error: these vendored modules are also pinned by a distribution; remove that "
                 f"single_version_override (the version in {CONFIG_FILE} applies to every distribution):\n"
                 + "\n".join(f"  {m}: {', '.join(files)}" for m, files in sorted(clashes.items())))
    shims, patches, overrides, left = generate(config, rosdep_dir, repo_root, _fetch)

    shims_dir = rosdep_dir / SHIMS_DIR
    if shims_dir.exists():
        shutil.rmtree(shims_dir)
    for repo, files in shims.items():
        write_tree(shims_dir / repo, files)
    vendored = {f"{name}.patch": text for name, text in patches.items()}
    vendored["BUILD.bazel"] = COPYRIGHT + "\n# Generated by //tools/dev:vendor_shims. DO NOT EDIT.\n\nexports_files(glob([\"*.patch\"]))\n"
    vendored[OVERRIDES_FILE] = overrides
    for files in list((config.get("patches") or {}).values()) + list((config.get("archive_patches") or {}).values()):
        for name in files or []:
            vendored[name] = (rosdep_dir / PATCHES_DIR / name).read_text()
    write_tree(rosdep_dir / VENDORED_DIR, vendored)

    print(f"{len(shims)} shims: {', '.join(shims)}")
    print(f"{len(patches)} vendored modules patched: {', '.join(sorted(patches))}")
    for name, deps in sorted(left.items()):
        if deps:
            print(f"  {name}: still on the BCR: {', '.join(deps)}")


if __name__ == "__main__":
    sys.exit(main())
