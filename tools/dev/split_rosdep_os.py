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
Split rosdep proxy modules (distros/rosdep/rosdep-<key>/) into BCR + per-OS
subpackages by resolving keys against upstream ros/rosdistro's rosdep metadata
(rosdep/base.yaml + rosdep/python.yaml) plus minimal overrides in
distros/rosdep/os_overrides.yaml.

Three steps:

    # 1. Sync resolved OS packages and pip_packages into platforms/<source>.yaml:
    bazel run //tools/dev:split_rosdep_os -- sync-platforms

    # 2. Re-lock the OS manifests so <source>.lock.json has the dependency closure:
    bazel run //tools/dev:lock_system -- ubuntu-resolute ...

    # 3. Generate bcr/, <source>/, root BUILD.bazel, and updated MODULE.bazel:
    bazel run //tools/dev:split_rosdep_os -- write
"""

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

import requests
import yaml

ROSDEP_DIR = Path("distros") / "rosdep"
OS_OVERRIDES_FILE = ROSDEP_DIR / "os_overrides.yaml"
PLATFORMS_DIR = ROSDEP_DIR / "rosdep" / "platforms"

ROSDEP_YAML_URLS = (
    "https://raw.githubusercontent.com/ros/rosdistro/master/rosdep/base.yaml",
    "https://raw.githubusercontent.com/ros/rosdistro/master/rosdep/python.yaml",
)

SOURCES = (
    "debian-trixie",
    "fedora-44",
    "fedora-45",
    "rhel-9",
    "rhel-10",
    "ubuntu-jammy",
    "ubuntu-noble",
    "ubuntu-resolute",
)

# Map each Bazel dependency source to (rosdep os_name, rosdep codename).
SOURCE_ROSDEP_OS: Dict[str, Tuple[str, str]] = {
    "debian-trixie": ("debian", "trixie"),
    "fedora-44": ("fedora", "44"),
    "fedora-45": ("fedora", "45"),
    "rhel-9": ("rhel", "9"),
    "rhel-10": ("rhel", "10"),
    "ubuntu-jammy": ("ubuntu", "jammy"),
    "ubuntu-noble": ("ubuntu", "noble"),
    "ubuntu-resolute": ("ubuntu", "resolute"),
}

# The key whose proxy also carries the protobuf toolchains: generated C++ has to
# match the libprotobuf it links, so each source that locks a `protoc` (see
# lock_system) gets a toolchain using that protoc and the source's runtime.
PROTO_TOOLCHAIN_KEY = "protobuf-dev"
PROTO_TOOLCHAIN_RUNTIME = "protobuf"
# What the generated Python imports: the python3-protobuf proxy.
PROTO_TOOLCHAIN_PY_RUNTIME = "@rosdep-python3-protobuf//:protobuf_python"

# The well-known types and descriptor protos: a distribution's libprotobuf
# already holds their C++, so the toolchain must not generate it again.
PROTO_RUNTIME_PROTOS = (
    "any_proto",
    "api_proto",
    "compiler_plugin_proto",
    "descriptor_proto",
    "duration_proto",
    "empty_proto",
    "field_mask_proto",
    "source_context_proto",
    "struct_proto",
    "timestamp_proto",
    "type_proto",
    "wrappers_proto",
)

# Proxies managed by hand (do not overwrite automatically).
HAND_MANAGED_PROXIES = {
    "gtest",
    "python3-orjson",
    "python3-torch",
    "python3-yaml",
    "tinyxml2",
}

# Base system packages that are already provided by the OS rootfs / toolchain
# and do not need to be pulled as Python runfiles or library data deps.
_BASE_SYSTEM_PREFIXES = (
    "libc6",
    "libc-",
    "libgcc",
    "libstdc++",
    "glibc",
    "gcc-",
    "libpython3",
    "python3.1",
    "python3-libs",
    "python3-minimal",
    "python3-base",
    "python3-stdlib",
    "bash",
    "coreutils",
    "dash",
    "debconf",
    "dpkg",
    "sed",
    "tar",
    "tzdata",
    "zlib1g",
    "zlib-ng",
    "ca-certificates",
    "openssl",
)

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


def source_ident(source: str) -> str:
    """Repository identifier suffix for a source: `ubuntu-resolute` -> `ubuntu_resolute`."""
    return source.replace("-", "_")


def proxy_dir_name(key: str) -> str:
    return "rosdep-" + re.sub(r"[^a-z0-9._-]", "_", key.lower())


def fetch_rosdep_db(urls: Iterable[str] = ROSDEP_YAML_URLS) -> Dict[str, Any]:
    """Fetch and merge upstream ros/rosdistro rosdep YAML databases."""
    merged: Dict[str, Any] = {}
    for url in urls:
        resp = requests.get(url, timeout=60)
        resp.raise_for_status()
        data = yaml.safe_load(resp.text) or {}
        merged.update(data)
    return merged


def _expand_rpm_macros(pkg: str) -> str:
    return pkg.replace("%{python3_pkgversion}", "3")


def resolve_rosdep_entry(
    entry: Optional[Dict[str, Any]],
    source: str,
    is_python: bool,
) -> Dict[str, Any]:
    """
    Resolve one rosdep DB entry for `source` into our normalized source config:
      - `{"packages": [...]}` (for Python) or `{"dev": [...]}` (for C/C++)
      - `{"pip": "<pkg>"}` (when rosdep specifies a pip installer for a Python key)
      - `{"incompatible": True}` (when rosdep has no mapping for this OS)
    """
    if not entry:
        return {"incompatible": True}
    os_name, codename = SOURCE_ROSDEP_OS[source]
    val = entry.get(os_name)
    if val is None:
        return {"incompatible": True}

    def extract_pkgs(v: Any) -> Optional[Dict[str, Any]]:
        if isinstance(v, list):
            pkgs = [_expand_rpm_macros(str(p)) for p in v if p]
            if not pkgs:
                return None
            return {"packages": pkgs} if is_python else {"dev": pkgs}
        if isinstance(v, dict):
            if codename in v:
                return extract_pkgs(v[codename])
            if "*" in v:
                return extract_pkgs(v["*"])
            if "pip" in v and is_python:
                pip_val = v["pip"]
                pip_pkgs = pip_val.get("packages") if isinstance(pip_val, dict) else pip_val
                if isinstance(pip_pkgs, list) and pip_pkgs:
                    return {"pip": str(pip_pkgs[0])}
            if "packages" in v:
                return extract_pkgs(v["packages"])
        return None

    res = extract_pkgs(val)
    return res if res is not None else {"incompatible": True}


def parse_bcr_target_names(build_text: str) -> List[str]:
    """Extract top-level rule target names from a BUILD.bazel file."""
    return list(dict.fromkeys(re.findall(r'^\s*name\s*=\s*"([^"]+)"', build_text, re.M)))


def build_spec_from_rosdep(
    rosdep_db: Dict[str, Any],
    overrides: Dict[str, Any],
    rosdep_dir: Path = ROSDEP_DIR,
) -> Dict[str, Dict[str, Any]]:
    """
    Construct the full proxy split spec by combining:
      - upstream rosdep YAML (`rosdep_db`),
      - minimal overrides (`overrides["package_overrides"]`, `overrides["cc_targets"]`),
      - existing proxy directories under `rosdep_dir`.
    """
    pkg_overrides = overrides.get("package_overrides") or {}
    cc_targets_map = overrides.get("cc_targets") or {}
    spec: Dict[str, Dict[str, Any]] = {}

    # 1. Python proxies: discover automatically from rosdep-python3-* dirs that
    #    have either a rosdep DB entry or an explicit package_override.
    for pdir in sorted(rosdep_dir.iterdir()):
        if not pdir.is_dir() or not pdir.name.startswith("rosdep-python3-"):
            continue
        key = pdir.name[len("rosdep-"):]
        if key in HAND_MANAGED_PROXIES:
            continue
        entry = rosdep_db.get(key)
        ov = pkg_overrides.get(key) or {}
        if not entry and not ov:
            continue
        # Skip python proxies whose only mapping is incompatible everywhere (e.g. pyside6/sip until configured).
        bcr_file = pdir / "bcr" / "BUILD.bazel"
        src_file = bcr_file if bcr_file.exists() else (pdir / "BUILD.bazel")
        targets = parse_bcr_target_names(src_file.read_text())
        if not targets:
            continue
        sources: Dict[str, Dict[str, Any]] = {}
        for source in SOURCES:
            if source in ov:
                sources[source] = dict(ov[source])
            else:
                sources[source] = resolve_rosdep_entry(entry, source, is_python=True)
        # Skip keys that aren't mapped on any of Ubuntu/Debian/Fedora (e.g. torch).
        if all(sources[s].get("incompatible") for s in ("ubuntu-resolute", "debian-trixie", "fedora-44", "fedora-45")):
            continue
        spec[key] = {"kind": "python", "targets": targets, "sources": sources}

    # 2. C/C++ proxies: every key listed in overrides["cc_targets"].
    for key, raw_targets in sorted(cc_targets_map.items()):
        if key in HAND_MANAGED_PROXIES:
            continue
        pdir = rosdep_dir / proxy_dir_name(key)
        if not pdir.is_dir():
            continue
        bcr_file = pdir / "bcr" / "BUILD.bazel"
        src_file = bcr_file if bcr_file.exists() else (pdir / "BUILD.bazel")
        bcr_names = parse_bcr_target_names(src_file.read_text())

        targets_cfg: Dict[str, Dict[str, Any]] = {}
        default_cfg = raw_targets.get("_default")
        if default_cfg is not None:
            for name in bcr_names:
                targets_cfg[name] = dict(raw_targets.get(name, default_cfg))
        else:
            for name, cfg in raw_targets.items():
                targets_cfg[name] = dict(cfg)

        entry = rosdep_db.get(key)
        ov = pkg_overrides.get(key) or {}
        sources = {}
        for source in SOURCES:
            if source in ov:
                sources[source] = dict(ov[source])
            else:
                sources[source] = resolve_rosdep_entry(entry, source, is_python=False)
        spec[key] = {"kind": "cc", "targets": targets_cfg, "sources": sources}

    return spec


def load_lock(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text())


def _is_base_system(pkg: str) -> bool:
    if pkg in ("python3", "python3-dev", "python3-devel", "sh", "filesystem", "setup"):
        return True
    if pkg.startswith("openssl") and pkg[len("openssl"):][:1].isdigit():
        # A compatibility package beside the base one (openssl3-libs on a
        # Fedora whose own OpenSSL is newer): the root filesystem lacks it.
        return False
    return any(pkg == p or pkg.startswith(p) for p in _BASE_SYSTEM_PREFIXES)


def _is_dev_pkg(pkg: str) -> bool:
    return pkg.endswith("-dev") or pkg.endswith("-devel") or pkg.endswith("-headers")


def _is_python_pkg(pkg: str) -> bool:
    return pkg.startswith("python3-") and not _is_base_system(pkg)


def _is_shared_lib_pkg(pkg: str) -> bool:
    if _is_base_system(pkg) or _is_dev_pkg(pkg) or _is_python_pkg(pkg):
        return False
    return True


def _resolve_root_name(lock: Dict[str, Any], pkg: str, arch_pkgs: Dict[str, Any]) -> str:
    if pkg in arch_pkgs:
        return pkg
    mapped = (lock.get("resolved_roots") or {}).get(pkg)
    if mapped and mapped in arch_pkgs:
        return mapped
    # Fallback for older locks generated before `resolved_roots` existed.
    compat_fallbacks = {
        "SDL2-devel": "sdl2-compat-devel",
        "zlib-devel": "zlib-ng-compat-devel",
        "python3-lark-parser": "python3-lark",
    }
    fb = compat_fallbacks.get(pkg)
    if fb and fb in arch_pkgs:
        return fb
    return pkg


def dependency_closure_by_arch(
    lock: Dict[str, Any],
    roots: Iterable[str],
) -> Tuple[List[str], Dict[str, List[str]]]:
    """
    Compute the transitive dependency closure of `roots` in `lock`.
    Returns `(common_pkgs, arch_only_pkgs)` where `common_pkgs` exists on all
    architectures and `arch_only_pkgs` maps Bazel CPU constraint
    (`@platforms//cpu:x86_64`, `@platforms//cpu:aarch64`) to packages present
    only on that architecture (e.g. `libvpl2` on amd64).
    """
    pkgs_by_arch = lock.get("packages") or {}
    if not pkgs_by_arch:
        return sorted(set(roots)), {}

    arch_to_cpu = {
        "amd64": "@platforms//cpu:x86_64",
        "x86_64": "@platforms//cpu:x86_64",
        "arm64": "@platforms//cpu:aarch64",
        "aarch64": "@platforms//cpu:aarch64",
    }
    per_arch: Dict[str, Set[str]] = {}
    for arch, arch_pkgs in pkgs_by_arch.items():
        visited: Set[str] = set()
        stack = [_resolve_root_name(lock, r, arch_pkgs) for r in roots]
        while stack:
            pkg = stack.pop()
            if pkg in visited:
                continue
            if pkg not in arch_pkgs:
                raise KeyError(f"Package {pkg!r} not found in lock for arch {arch!r}")
            visited.add(pkg)
            if _is_base_system(pkg):
                continue
            for dep in arch_pkgs[pkg].get("depends") or []:
                if dep in arch_pkgs and dep not in visited:
                    stack.append(dep)
        per_arch[arch] = visited

    common = set.intersection(*per_arch.values()) if per_arch else set()
    arch_only: Dict[str, List[str]] = {}
    for arch, pkgs in sorted(per_arch.items()):
        extra = sorted(pkgs - common)
        cpu = arch_to_cpu.get(arch)
        if extra and cpu:
            arch_only[cpu] = extra
    return sorted(common), arch_only


def dependency_closure(
    lock: Dict[str, Any],
    roots: Iterable[str],
) -> List[str]:
    common, _ = dependency_closure_by_arch(lock, roots)
    return common


def sync_platform_yaml(
    platform_path: Path,
    extra_packages: Iterable[str],
    extra_pip: Iterable[str],
) -> Tuple[int, int]:
    """
    Add any missing `extra_packages` to `packages:` and `extra_pip` to
    `pip_packages:` in a platform manifest YAML, preserving comments where possible.
    Returns (added_packages_count, added_pip_count).
    """
    text = platform_path.read_text()
    data = yaml.safe_load(text) or {}
    existing_pkgs = list(data.get("packages") or [])
    existing_pip = list(data.get("pip_packages") or [])

    new_pkgs = sorted(set(existing_pkgs) | set(extra_packages))
    new_pip = sorted(set(existing_pip) | set(extra_pip))
    added_pkgs = len(new_pkgs) - len(set(existing_pkgs))
    added_pip = len(new_pip) - len(set(existing_pip))

    if added_pkgs == 0 and added_pip == 0:
        return 0, 0

    lines = text.splitlines(keepends=True)

    def replace_list_block(lines_in: List[str], key: str, items: List[str]) -> List[str]:
        out: List[str] = []
        i = 0
        found = False
        while i < len(lines_in):
            line = lines_in[i]
            if re.match(rf"^{re.escape(key)}:\s*$", line):
                found = True
                out.append(line)
                i += 1
                while i < len(lines_in) and re.match(r"^\s+-\s+", lines_in[i]):
                    i += 1
                for item in items:
                    out.append(f"  - {item}\n")
                continue
            out.append(line)
            i += 1
        if not found and items:
            inserted = False
            final: List[str] = []
            for line in out:
                final.append(line)
                if not inserted and re.match(r"^python:\s*", line):
                    final.append(f"{key}:\n")
                    for item in items:
                        final.append(f"  - {item}\n")
                    inserted = True
            if not inserted:
                final.append(f"{key}:\n")
                for item in items:
                    final.append(f"  - {item}\n")
            return final
        return out

    if added_pkgs:
        lines = replace_list_block(lines, "packages", new_pkgs)
    if added_pip:
        lines = replace_list_block(lines, "pip_packages", new_pip)
    platform_path.write_text("".join(lines))
    return added_pkgs, added_pip


def sync_all_platforms(
    spec: Dict[str, Dict[str, Any]],
    platforms_dir: Path = PLATFORMS_DIR,
) -> Dict[str, Tuple[int, int]]:
    results: Dict[str, Tuple[int, int]] = {}
    for source in SOURCES:
        pkgs: Set[str] = set()
        pips: Set[str] = set()
        for entry in spec.values():
            src_cfg = (entry.get("sources") or {}).get(source)
            if not src_cfg or src_cfg.get("incompatible") or src_cfg.get("bcr_fallback"):
                continue
            for p in src_cfg.get("packages") or []:
                pkgs.add(p)
            for p in src_cfg.get("dev") or []:
                pkgs.add(p)
            for p in src_cfg.get("runtime") or []:
                pkgs.add(p)
            if src_cfg.get("pip"):
                pips.add(src_cfg["pip"])
        p_path = platforms_dir / f"{source}.yaml"
        results[source] = sync_platform_yaml(p_path, pkgs, pips)
    return results


def render_root_build(key: str, target_names: List[str]) -> str:
    lines = [
        COPYRIGHT.rstrip("\n"),
        "",
        f"# rosdep key: {key}. Generated by //tools/dev:split_rosdep_os.",
        "",
        'package(default_visibility = ["//visibility:public"])',
    ]
    for name in target_names:
        lines.extend([
            "",
            "alias(",
            f'    name = "{name}",',
            "    actual = select({",
        ])
        for source in SOURCES:
            lines.append(f'        "@rosdep//:{source}": "//{source}:{name}",')
        lines.extend([
            f'        "//conditions:default": "//bcr:{name}",',
            "    }),",
            ")",
        ])
    return "\n".join(lines) + "\n"


def render_python_source_build(
    source: str,
    target_names: List[str],
    src_cfg: Dict[str, Any],
    lock: Dict[str, Any],
) -> str:
    ident = source_ident(source)
    lines = [COPYRIGHT.rstrip("\n"), ""]

    if src_cfg.get("incompatible"):
        lines.extend([
            'load("@rules_python//python:defs.bzl", "py_library")',
            "",
            'package(default_visibility = ["//:__subpackages__"])',
        ])
        for name in target_names:
            lines.extend([
                "",
                "py_library(",
                f'    name = "{name}",',
                '    target_compatible_with = ["@platforms//:incompatible"],',
                ")",
            ])
        return "\n".join(lines) + "\n"

    if src_cfg.get("pip"):
        pip_pkg = src_cfg["pip"].lower().replace("-", "_").replace(".", "_")
        lines.append('package(default_visibility = ["//:__subpackages__"])')
        primary = target_names[0]
        lines.extend([
            "",
            "alias(",
            f'    name = "{primary}",',
            f'    actual = "@rosdep_pip_{ident}//{pip_pkg}",',
            f'    target_compatible_with = ["@rosdep//:{source}"],',
            ")",
        ])
        for extra in target_names[1:]:
            lines.extend([
                "",
                "alias(",
                f'    name = "{extra}",',
                f'    actual = "@rosdep_pip_{ident}//{pip_pkg}:{extra}",',
                f'    target_compatible_with = ["@rosdep//:{source}"],',
                ")",
            ])
        return "\n".join(lines) + "\n"

    raw_roots = list(src_cfg.get("packages") or [])
    first_arch = next(iter((lock.get("packages") or {}).values()), {})
    roots = [_resolve_root_name(lock, r, first_arch) for r in raw_roots]
    closure, arch_only = dependency_closure_by_arch(lock, roots)
    py_pkgs = sorted(set(roots) | {p for p in closure if _is_python_pkg(p)})
    # Libraries only one architecture's packages need (libquadmath, for
    # libgfortran on x86_64).
    arch_data_pkgs = {cpu: [p for p in pkgs if _is_shared_lib_pkg(p)] for cpu, pkgs in arch_only.items()}
    arch_data_pkgs = {cpu: pkgs for cpu, pkgs in arch_data_pkgs.items() if pkgs}
    data_pkgs = sorted(
        {p for p in closure if p not in py_pkgs and _is_shared_lib_pkg(p)}
        | set(src_cfg.get("extra_data_pkgs") or [])
    )

    lines.extend([
        'load("@rosdep//:defs.bzl", "rosdep_system_py_library")',
        "",
        'package(default_visibility = ["//:__subpackages__"])',
        "",
        "rosdep_system_py_library(",
        f'    name = "{target_names[0]}",',
        "    srcs = [",
    ])
    for p in py_pkgs:
        lines.append(f'        "@rosdep_{ident}//{p}:files",')
    lines.append("    ],")
    if data_pkgs or arch_data_pkgs:
        lines.append("    data = [")
        for p in data_pkgs:
            lines.append(f'        "@rosdep_{ident}//{p}:libs",')
        if arch_data_pkgs:
            lines.append("    ] + select({")
            for cpu, pkgs in sorted(arch_data_pkgs.items()):
                lines.append(f'        "{cpu}": [')
                for p in pkgs:
                    lines.append(f'            "@rosdep_{ident}//{p}:libs",')
                lines.append("        ],")
            lines.append('        "//conditions:default": [],')
            lines.append("    }),")
        else:
            lines.append("    ],")
    lines.append("    runtime_packages = [")
    for p in roots:
        lines.append(f'        "{p}",')
    lines.extend([
        "    ],",
        f'    target_compatible_with = ["@rosdep//:{source}"],',
        ")",
    ])
    for extra in target_names[1:]:
        lines.extend([
            "",
            "alias(",
            f'    name = "{extra}",',
            f'    actual = "//bcr:{extra}",',
            f'    target_compatible_with = ["@rosdep//:{source}"],',
            ")",
        ])
    return "\n".join(lines) + "\n"


def render_cc_source_build(
    source: str,
    targets_cfg: Dict[str, Dict[str, Any]],
    src_cfg: Dict[str, Any],
    lock: Dict[str, Any],
) -> str:
    ident = source_ident(source)
    lines = [COPYRIGHT.rstrip("\n"), ""]

    if src_cfg.get("bcr_fallback"):
        lines.extend([
            'package(default_visibility = ["//:__subpackages__"])',
        ])
        for name in targets_cfg:
            lines.extend([
                "",
                "alias(",
                f'    name = "{name}",',
                f'    actual = "//bcr:{name}",',
                f'    target_compatible_with = ["@rosdep//:{source}"],',
                ")",
            ])
        return "\n".join(lines) + "\n"

    if src_cfg.get("incompatible"):
        lines.extend([
            'load("@rules_cc//cc:defs.bzl", "cc_library")',
            "",
            'package(default_visibility = ["//:__subpackages__"])',
        ])
        for name in targets_cfg:
            lines.extend([
                "",
                "cc_library(",
                f'    name = "{name}",',
                '    target_compatible_with = ["@platforms//:incompatible"],',
                ")",
            ])
        return "\n".join(lines) + "\n"

    first_arch = next(iter((lock.get("packages") or {}).values()), {})
    dev_pkgs = [_resolve_root_name(lock, r, first_arch) for r in (src_cfg.get("dev") or [])]
    explicit_runtime = [_resolve_root_name(lock, r, first_arch) for r in (src_cfg.get("runtime") or [])]
    closure, arch_only = dependency_closure_by_arch(lock, dev_pkgs + explicit_runtime)
    # Not the C library's own headers (libc6-dev, glibc-devel): the toolchain's
    # sysroot provides those, and a second copy in a library's module map makes
    # <ctype.h> belong to that library under layering_check.
    hdr_pkgs = sorted(set(dev_pkgs) | {p for p in closure if _is_dev_pkg(p) and not _is_base_system(p)})
    if explicit_runtime:
        runtime_pkgs = sorted(
            set(explicit_runtime)
            | {p for p in closure if p not in hdr_pkgs and not _is_base_system(p) and not _is_python_pkg(p)}
        )
        lib_pkgs = sorted(set(explicit_runtime) | {p for p in closure if _is_shared_lib_pkg(p)})
    else:
        runtime_pkgs = sorted(
            p for p in closure if p not in hdr_pkgs and not _is_base_system(p) and not _is_python_pkg(p)
        )
        lib_pkgs = runtime_pkgs
    arch_lib_pkgs = {
        cpu: [p for p in pkgs if _is_shared_lib_pkg(p)]
        for cpu, pkgs in arch_only.items()
    }
    arch_lib_pkgs = {cpu: pkgs for cpu, pkgs in arch_lib_pkgs.items() if pkgs}

    includes = src_cfg.get("includes")
    defines = src_cfg.get("defines")

    has_tools = any(t.get("tool") for t in targets_cfg.values())
    if has_tools:
        lines.append('load("@rosdep//:defs.bzl", "rosdep_system_library", "rosdep_system_tool")')
    else:
        lines.append('load("@rosdep//:defs.bzl", "rosdep_system_library")')
    if any(t.get("empty") or t.get("incompatible") for t in targets_cfg.values()):
        lines.append('load("@rules_cc//cc:defs.bzl", "cc_library")')
    lines.extend([
        "",
        'package(default_visibility = ["//:__subpackages__"])',
    ])

    for name, tcfg in targets_cfg.items():
        if tcfg.get("tool"):
            tool_pkgs = sorted(set(hdr_pkgs) | {p for p in closure if p.endswith("-tools") or p.endswith("-dev-tools")})
            ld_pkg = "libc6" if "libc6" in first_arch else "glibc"
            tool_lib_pkgs = sorted(
                {
                    p for p in closure
                    if not p.endswith("-filesystem")
                    and p not in ("filesystem", "setup", "basesystem", "tzdata")
                    and not _is_dev_pkg(p)
                    and not _is_python_pkg(p)
                }
                | {ld_pkg}
            )
            lines.extend([
                "",
                "rosdep_system_tool(",
                f'    name = "{name}",',
                "    files = [",
            ])
            for p in tool_pkgs:
                lines.append(f'        "@rosdep_{ident}//{p}:files",')
            lines.extend([
                "    ],",
                f'    ld_files = ["@rosdep_{ident}//{ld_pkg}:files"],',
                "    libs = [",
            ])
            for p in tool_lib_pkgs:
                lines.append(f'        "@rosdep_{ident}//{p}:libs",')
            if arch_only:
                lines.append("    ] + select({")
                for cpu, pkgs in sorted(arch_only.items()):
                    lines.append(f'        "{cpu}": [')
                    for p in pkgs:
                        lines.append(f'            "@rosdep_{ident}//{p}:libs",')
                    lines.append("        ],")
                lines.append('        "//conditions:default": [],')
                lines.append("    }),")
            else:
                lines.append("    ],")
            lines.extend([
                '    target_compatible_with = ["@platforms//os:linux"],',
                f'    tool = "{tcfg["tool"]}",',
                ")",
            ])
            continue
        if tcfg.get("alias_to"):
            lines.extend([
                "",
                "alias(",
                f'    name = "{name}",',
                f'    actual = ":{tcfg["alias_to"]}",',
                f'    target_compatible_with = ["@rosdep//:{source}"],',
                ")",
            ])
            continue
        if tcfg.get("empty"):
            lines.extend([
                "",
                "cc_library(",
                f'    name = "{name}",',
                f'    target_compatible_with = ["@rosdep//:{source}"],',
                ")",
            ])
            continue
        if tcfg.get("incompatible"):
            lines.extend([
                "",
                "cc_library(",
                f'    name = "{name}",',
                '    target_compatible_with = ["@platforms//:incompatible"],',
                ")",
            ])
            continue

        # Attributes in buildifier's order: name, hdrs, the rest by name, deps.
        libs = list(dict.fromkeys(list(tcfg.get("libraries") or []) + list(src_cfg.get("libraries") or [])))
        t_includes = tcfg.get("includes") or includes
        t_defines = list(tcfg.get("defines") or []) + list(defines or [])
        t_deps = list(tcfg.get("deps") or []) + list(src_cfg.get("deps") or [])
        lines.extend([
            "",
            "rosdep_system_library(",
            f'    name = "{name}",',
        ])
        lines.append("    hdrs = [")
        for p in hdr_pkgs:
            lines.append(f'        "@rosdep_{ident}//{p}:hdrs",')
        lines.append("    ],")
        if hdr_pkgs:
            lines.append("    dev_packages = [")
            for p in hdr_pkgs:
                lines.append(f'        "{p}",')
            lines.append("    ],")
        compile_basenames = list(tcfg.get("compile_src_basenames") or [])
        if compile_basenames:
            lines.append("    compile_src_basenames = [")
            for b in compile_basenames:
                lines.append(f'        "{b}",')
            lines.append("    ],")
            lines.append("    compile_src_files = [")
            for p in hdr_pkgs:
                lines.append(f'        "@rosdep_{ident}//{p}:files",')
            lines.append("    ],")
        if t_defines:
            lines.append("    defines = [")
            for d in t_defines:
                lines.append(f'        "{d}",')
            lines.append("    ],")
        if t_includes:
            lines.append("    includes = [")
            for inc in sorted(t_includes):
                lines.append(f'        "{inc}",')
            lines.append("    ],")
        if libs:
            lines.append("    libraries = [")
            for lib in libs:
                lines.append(f'        "{lib}",')
            lines.append("    ],")
        prefixes = list(tcfg.get("library_prefixes") or [])
        if prefixes:
            lines.append("    library_prefixes = [")
            for prefix in prefixes:
                lines.append(f'        "{prefix}",')
            lines.append("    ],")
        include_dev_libs = bool(tcfg.get("include_dev_libs"))
        effective_lib_pkgs = sorted(set(lib_pkgs) | set(hdr_pkgs)) if include_dev_libs else lib_pkgs
        if (libs or prefixes) and (runtime_pkgs or effective_lib_pkgs):
            if runtime_pkgs:
                lines.append("    runtime_packages = [")
                for p in runtime_pkgs:
                    lines.append(f'        "{p}",')
                lines.append("    ],")
            lines.append("    shared_libraries = [")
            for p in effective_lib_pkgs:
                lines.append(f'        "@rosdep_{ident}//{p}:libs",')
            if arch_lib_pkgs:
                lines.append("    ] + select({")
                for cpu, pkgs in sorted(arch_lib_pkgs.items()):
                    lines.append(f'        "{cpu}": [')
                    for p in pkgs:
                        lines.append(f'            "@rosdep_{ident}//{p}:libs",')
                    lines.append("        ],")
                lines.append('        "//conditions:default": [],')
                lines.append("    }),")
            else:
                lines.append("    ],")
        lines.append(f'    target_compatible_with = ["@rosdep//:{source}"],')
        if t_deps:
            lines.append("    deps = [")
            for d in t_deps:
                lines.append(f'        "{d}",')
            lines.append("    ],")
        lines.append(")")

    return "\n".join(lines) + "\n"


def render_proto_toolchains(sources: Iterable[str]) -> str:
    """toolchains/BUILD.bazel of the protobuf proxy: a protoc, a C++ and a Python toolchain per source."""
    lines = [
        COPYRIGHT.rstrip("\n"),
        "",
        "# Generated by //tools/dev:split_rosdep_os. The workspace registers these ahead",
        "# of protobuf's own from-source toolchains, which stay in use for `bcr`.",
        "",
        'load("@protobuf//bazel/toolchains:proto_lang_toolchain.bzl", "proto_lang_toolchain")',
        'load("@protobuf//bazel/toolchains:proto_toolchain.bzl", "proto_toolchain")',
        "",
        'package(default_visibility = ["//visibility:public"])',
    ]
    for source in sorted(sources):
        ident = source_ident(source)
        lines.extend([
            "",
            "proto_toolchain(",
            f'    name = "protoc_{ident}",',
            f'    proto_compiler = "@rosdep_{ident}//:protoc",',
            f'    target_compatible_with = ["@rosdep//:{source}"],',
            ")",
            "",
            "proto_lang_toolchain(",
            f'    name = "cc_{ident}",',
            "    # Already in the distribution's libprotobuf.",
            "    blacklisted_protos = [",
        ] + [f'        "@protobuf//:{p}",' for p in PROTO_RUNTIME_PROTOS] + [
            "    ],",
            '    command_line = "--cpp_out=$(OUT)",',
            f'    runtime = "//:{PROTO_TOOLCHAIN_RUNTIME}",',
            f'    target_compatible_with = ["@rosdep//:{source}"],',
            '    toolchain_type = "@protobuf//bazel/private:cc_toolchain_type",',
            ")",
            "",
            "proto_lang_toolchain(",
            f'    name = "py_{ident}",',
            "    # Already in the distribution's python3-protobuf.",
            "    blacklisted_protos = [",
        ] + [f'        "@protobuf//:{p}",' for p in PROTO_RUNTIME_PROTOS] + [
            "    ],",
            '    command_line = "--python_out=%s",',
            f'    runtime = "{PROTO_TOOLCHAIN_PY_RUNTIME}",',
            f'    target_compatible_with = ["@rosdep//:{source}"],',
            '    toolchain_type = "@protobuf//bazel/private:python_toolchain_type",',
            ")",
        ])
    return "\n".join(lines) + "\n"


def update_module_bazel(
    module_path: Path,
    system_repos: List[str],
    pip_repos: List[str],
    needs_platforms: bool = False,
    needs_rules_cc: bool = False,
    needs_rules_python: bool = False,
) -> None:
    """
    Ensure `module_path` has `bazel_dep(name = "rosdep", version = "0.0.0")`
    and the required `pip` / `system_packages` `use_repo` declarations.
    """
    text = module_path.read_text()
    text = re.sub(
        r"\n*(?:#[^\n]*\n)*system_packages\s*=\s*use_extension\([^)]*\)\nuse_repo\(\s*system_packages,[^)]*\)\n*",
        "\n",
        text,
    )
    text = re.sub(
        r"\n*(?:#[^\n]*\n)*pip\s*=\s*use_extension\([^)]*\)\nuse_repo\(\s*pip,[^)]*\)\n*",
        "\n",
        text,
    )
    if 'bazel_dep(name = "rosdep"' not in text:
        text = re.sub(
            r"(module\([^)]*\)\n)",
            r'\1\nbazel_dep(name = "rosdep", version = "0.0.0")\n',
            text,
            count=1,
        )
    for dep, needed in (
        ("platforms", needs_platforms),
        ("rules_cc", needs_rules_cc),
        ("rules_python", bool(pip_repos) or needs_rules_python),
    ):
        if needed and f'bazel_dep(name = "{dep}"' not in text:
            text = re.sub(
                r'(bazel_dep\(name = "rosdep"[^)]*\)\n)',
                rf'\1bazel_dep(name = "{dep}")\n',
                text,
                count=1,
            )

    parts = [text.rstrip("\n")]
    if pip_repos:
        repos_lines = "\n".join(f'    "{r}",' for r in sorted(set(pip_repos)))
        parts.append(
            'pip = use_extension("@rules_python//python/extensions:pip.bzl", "pip")\n'
            "use_repo(\n"
            "    pip,\n"
            f"{repos_lines}\n"
            ")"
        )
    if system_repos:
        repos_lines = "\n".join(f'    "{r}",' for r in sorted(set(system_repos)))
        parts.append(
            'system_packages = use_extension("@rosdep//system_packages:extensions.bzl", "system_packages")\n'
            "use_repo(\n"
            "    system_packages,\n"
            f"{repos_lines}\n"
            ")"
        )
    module_path.write_text("\n\n".join(parts) + "\n")


def write_proxies(
    spec: Dict[str, Dict[str, Any]],
    rosdep_dir: Path = ROSDEP_DIR,
    platforms_dir: Path = PLATFORMS_DIR,
    keys_filter: Optional[Set[str]] = None,
) -> List[str]:
    locks = {s: load_lock(platforms_dir / f"{s}.lock.json") for s in SOURCES}
    written: List[str] = []

    for key, entry in sorted(spec.items()):
        if keys_filter and key not in keys_filter:
            continue
        pdir = rosdep_dir / proxy_dir_name(key)
        if not pdir.is_dir():
            raise FileNotFoundError(f"Proxy directory not found: {pdir}")

        bcr_dir = pdir / "bcr"
        bcr_build = bcr_dir / "BUILD.bazel"
        root_build = pdir / "BUILD.bazel"
        if not bcr_build.exists():
            bcr_dir.mkdir(parents=True, exist_ok=True)
            bcr_text = root_build.read_text()
            bcr_text = bcr_text.replace(
                'default_visibility = ["//:__subpackages__"]',
                'default_visibility = ["//visibility:public"]',
            )
            bcr_text = re.sub(r'load\("(:[^"]+\.bzl)"', r'load("//\1"', bcr_text)
            bcr_build.write_text(bcr_text)

        kind = entry["kind"]
        sources_cfg = entry.get("sources") or {}
        system_repos: List[str] = []
        pip_repos: List[str] = []
        needs_platforms = False
        needs_rules_cc = False
        needs_rules_python = False
        if kind == "python":
            if "@rosdep_pip//" in bcr_build.read_text():
                pip_repos.append("rosdep_pip")
            target_names = list(entry["targets"])
            for source in SOURCES:
                src_cfg = sources_cfg.get(source, {"incompatible": True})
                sdir = pdir / source
                sdir.mkdir(parents=True, exist_ok=True)
                rendered = render_python_source_build(source, target_names, src_cfg, locks[source])
                (sdir / "BUILD.bazel").write_text(rendered)
                if "@platforms//" in rendered:
                    needs_platforms = True
                if src_cfg.get("incompatible"):
                    needs_platforms = True
                    needs_rules_python = True
                elif src_cfg.get("pip"):
                    pip_repos.append(f"rosdep_pip_{source_ident(source)}")
                else:
                    system_repos.append(f"rosdep_{source_ident(source)}")
            root_build.write_text(render_root_build(key, target_names))
        elif kind == "cc":
            targets_cfg = entry["targets"]
            target_names = list(targets_cfg.keys())
            if any(t.get("incompatible") for t in targets_cfg.values()):
                needs_platforms = True
                needs_rules_cc = True
            if any(t.get("empty") for t in targets_cfg.values()):
                needs_rules_cc = True
            for source in SOURCES:
                src_cfg = sources_cfg.get(source, {"incompatible": True})
                sdir = pdir / source
                sdir.mkdir(parents=True, exist_ok=True)
                rendered = render_cc_source_build(source, targets_cfg, src_cfg, locks[source])
                (sdir / "BUILD.bazel").write_text(rendered)
                if "@platforms//" in rendered:
                    needs_platforms = True
                if src_cfg.get("incompatible"):
                    needs_platforms = True
                    needs_rules_cc = True
                elif not src_cfg.get("bcr_fallback"):
                    system_repos.append(f"rosdep_{source_ident(source)}")
            root_build.write_text(render_root_build(key, target_names))
        else:
            raise ValueError(f"Unknown proxy kind {kind!r} for {key!r}")

        if key == PROTO_TOOLCHAIN_KEY:
            with_protoc = [s for s in SOURCES if locks[s].get("protoc")]
            toolchains = pdir / "toolchains" / "BUILD.bazel"
            if with_protoc:
                toolchains.parent.mkdir(exist_ok=True)
                toolchains.write_text(render_proto_toolchains(with_protoc))
            elif toolchains.exists():
                toolchains.unlink()

        update_module_bazel(
            pdir / "MODULE.bazel",
            system_repos,
            pip_repos,
            needs_platforms=needs_platforms,
            needs_rules_cc=needs_rules_cc,
            needs_rules_python=needs_rules_python,
        )
        written.append(key)

    return written


def main(argv: Optional[List[str]] = None) -> int:
    if os.environ.get("BUILD_WORKSPACE_DIRECTORY"):
        os.chdir(os.environ["BUILD_WORKSPACE_DIRECTORY"])

    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("sync-platforms", help="Add OS packages/pip_packages to platforms/*.yaml")
    w = sub.add_parser("write", help="Generate split bcr/ + <source>/ BUILD.bazel files")
    w.add_argument("keys", nargs="*", help="Optional subset of rosdep keys to write")

    args = parser.parse_args(argv)
    overrides = yaml.safe_load(OS_OVERRIDES_FILE.read_text()) or {}
    rosdep_db = fetch_rosdep_db()
    spec = build_spec_from_rosdep(rosdep_db, overrides)

    if args.cmd == "sync-platforms":
        res = sync_all_platforms(spec)
        for source, (ap, apip) in sorted(res.items()):
            print(f"{source}: +{ap} packages, +{apip} pip_packages")
        return 0

    if args.cmd == "write":
        keys_filter = set(args.keys) if args.keys else None
        written = write_proxies(spec, keys_filter=keys_filter)
        print(f"Wrote {len(written)} split rosdep proxies: {', '.join(written)}")
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(main())
