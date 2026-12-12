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
subpackages from the declarative spec in distros/rosdep/os_packages.yaml.

Two steps:

    # 1. Sync OS package and pip_packages entries into platforms/<source>.yaml:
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

import yaml

ROSDEP_DIR = Path("distros") / "rosdep"
OS_PACKAGES_FILE = ROSDEP_DIR / "os_packages.yaml"
PLATFORMS_DIR = ROSDEP_DIR / "rosdep" / "platforms"

SOURCES = (
    "debian-trixie",
    "fedora-44",
    "fedora-45",
    "rhel-10",
    "ubuntu-resolute",
)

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


def load_os_spec(path: Path) -> Dict[str, Dict[str, Any]]:
    data = yaml.safe_load(path.read_text()) or {}
    return {str(k): dict(v) for k, v in data.items()}


def load_lock(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text())


def _is_base_system(pkg: str) -> bool:
    if pkg in ("python3", "python3-dev", "python3-devel", "sh", "filesystem", "setup"):
        return True
    return any(pkg == p or pkg.startswith(p) for p in _BASE_SYSTEM_PREFIXES)


def _is_dev_pkg(pkg: str) -> bool:
    return pkg.endswith("-dev") or pkg.endswith("-devel") or pkg.endswith("-headers")


def _is_python_pkg(pkg: str) -> bool:
    return pkg.startswith("python3-") and not _is_base_system(pkg)


def _is_shared_lib_pkg(pkg: str) -> bool:
    if _is_base_system(pkg) or _is_dev_pkg(pkg) or _is_python_pkg(pkg):
        return False
    # Most runtime shared library packages start with lib*, or match common names
    # on Fedora/RHEL (e.g. tinyxml2, spdlog, fmt, yaml-cpp, console-bridge, etc.).
    return True


def dependency_closure(
    lock: Dict[str, Any],
    roots: Iterable[str],
) -> List[str]:
    """
    Compute the transitive dependency closure of `roots` in `lock`, intersected
    across all architectures present in `lock["packages"]` so every returned
    package exists on both x86_64/amd64 and aarch64/arm64.
    """
    pkgs_by_arch = lock.get("packages") or {}
    if not pkgs_by_arch:
        return sorted(set(roots))

    per_arch_sets: List[Set[str]] = []
    for arch, arch_pkgs in pkgs_by_arch.items():
        visited: Set[str] = set()
        stack = list(roots)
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
        per_arch_sets.append(visited)

    common = set.intersection(*per_arch_sets) if per_arch_sets else set()
    return sorted(common)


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
            # Insert pip_packages right after `python: ...` if missing.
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
            if not src_cfg:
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

    if src_cfg.get("bcr_fallback"):
        lines.append('package(default_visibility = ["//:__subpackages__"])')
        for name in target_names:
            lines.extend([
                "",
                "alias(",
                f'    name = "{name}",',
                f'    actual = "//bcr:{name}",',
                f'    target_compatible_with = ["@rosdep//:{source}"],',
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

    roots = list(src_cfg.get("packages") or [])
    closure = dependency_closure(lock, roots)
    py_pkgs = sorted(set(roots) | {p for p in closure if _is_python_pkg(p)})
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
    if data_pkgs:
        lines.append("    data = [")
        for p in data_pkgs:
            lines.append(f'        "@rosdep_{ident}//{p}:libs",')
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
        # Extra targets like :whl or :dist_info fall back to //bcr on OS sources
        # unless overridden, or alias to primary.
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
        lines.append('package(default_visibility = ["//:__subpackages__"])')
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

    dev_pkgs = list(src_cfg.get("dev") or [])
    explicit_runtime = list(src_cfg.get("runtime") or [])
    closure = dependency_closure(lock, dev_pkgs + explicit_runtime)
    hdr_pkgs = sorted(set(dev_pkgs) | {p for p in closure if _is_dev_pkg(p)})
    if explicit_runtime:
        runtime_pkgs = sorted(explicit_runtime)
        lib_pkgs = sorted(set(explicit_runtime) | {p for p in closure if _is_shared_lib_pkg(p)})
    else:
        runtime_pkgs = sorted(
            p for p in closure if p not in hdr_pkgs and not _is_base_system(p) and not _is_python_pkg(p)
        )
        lib_pkgs = runtime_pkgs

    includes = src_cfg.get("includes")
    defines = src_cfg.get("defines")

    lines.extend([
        'load("@rosdep//:defs.bzl", "rosdep_system_library")',
        "",
        'package(default_visibility = ["//:__subpackages__"])',
    ])

    for name, tcfg in targets_cfg.items():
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
        if tcfg.get("bcr_fallback"):
            lines.extend([
                "",
                "alias(",
                f'    name = "{name}",',
                f'    actual = "//bcr:{name}",',
                f'    target_compatible_with = ["@rosdep//:{source}"],',
                ")",
            ])
            continue

        libs = list(tcfg.get("libraries") or [])
        t_includes = tcfg.get("includes") or includes
        t_defines = list(tcfg.get("defines") or []) + list(defines or [])
        t_deps = list(tcfg.get("deps") or []) + list(src_cfg.get("deps") or [])
        lines.extend([
            "",
            "rosdep_system_library(",
            f'    name = "{name}",',
        ])
        if t_defines:
            lines.append("    defines = [")
            for d in t_defines:
                lines.append(f'        "{d}",')
            lines.append("    ],")
        if t_deps:
            lines.append("    deps = [")
            for d in t_deps:
                lines.append(f'        "{d}",')
            lines.append("    ],")
        lines.append("    hdrs = [")
        for p in hdr_pkgs:
            lines.append(f'        "@rosdep_{ident}//{p}:hdrs",')
        lines.append("    ],")
        if t_includes:
            lines.append("    includes = [")
            for inc in t_includes:
                lines.append(f'        "{inc}",')
            lines.append("    ],")
        if libs:
            lines.append("    libraries = [")
            for lib in libs:
                lines.append(f'        "{lib}",')
            lines.append("    ],")
        if libs and runtime_pkgs:
            lines.append("    runtime_packages = [")
            for p in runtime_pkgs:
                lines.append(f'        "{p}",')
            lines.append("    ],")
            lines.append("    shared_libraries = [")
            for p in lib_pkgs:
                lines.append(f'        "@rosdep_{ident}//{p}:libs",')
            lines.append("    ],")
        lines.extend([
            f'    target_compatible_with = ["@rosdep//:{source}"],',
            ")",
        ])

    return "\n".join(lines) + "\n"


def update_module_bazel(
    module_path: Path,
    system_repos: List[str],
    pip_repos: List[str],
) -> None:
    """
    Ensure `module_path` has `bazel_dep(name = "rosdep", version = "0.0.0")`
    and the required `pip` / `system_packages` `use_repo` declarations.
    """
    text = module_path.read_text()
    # Strip any existing system_packages or pip extension blocks so we rewrite them cleanly.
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
    if pip_repos and 'bazel_dep(name = "rules_python"' not in text:
        text = re.sub(
            r'(bazel_dep\(name = "rosdep"[^)]*\)\n)',
            r'\1bazel_dep(name = "rules_python")\n',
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
        if kind == "python":
            if "@rosdep_pip//" in bcr_build.read_text():
                pip_repos.append("rosdep_pip")
            target_names = list(entry["targets"])
            for source in SOURCES:
                src_cfg = sources_cfg.get(source, {"bcr_fallback": True})
                sdir = pdir / source
                sdir.mkdir(parents=True, exist_ok=True)
                (sdir / "BUILD.bazel").write_text(
                    render_python_source_build(source, target_names, src_cfg, locks[source])
                )
                if src_cfg.get("pip"):
                    pip_repos.append(f"rosdep_pip_{source_ident(source)}")
                elif not src_cfg.get("bcr_fallback"):
                    system_repos.append(f"rosdep_{source_ident(source)}")
            root_build.write_text(render_root_build(key, target_names))
        elif kind == "cc":
            targets_cfg = entry["targets"]
            target_names = list(targets_cfg.keys())
            for source in SOURCES:
                src_cfg = sources_cfg.get(source, {"bcr_fallback": True})
                sdir = pdir / source
                sdir.mkdir(parents=True, exist_ok=True)
                (sdir / "BUILD.bazel").write_text(
                    render_cc_source_build(source, targets_cfg, src_cfg, locks[source])
                )
                if not src_cfg.get("bcr_fallback"):
                    system_repos.append(f"rosdep_{source_ident(source)}")
            root_build.write_text(render_root_build(key, target_names))
        else:
            raise ValueError(f"Unknown proxy kind {kind!r} for {key!r}")

        update_module_bazel(pdir / "MODULE.bazel", system_repos, pip_repos)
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
    spec = load_os_spec(OS_PACKAGES_FILE)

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
