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
Seed recipes from the RCR modules in ./modules: for each package in a dev
workspace's clones, take the latest version of its module, repackage it
relative to the repository root, and save it as the repository's recipe.

    bazel run //tools/dev:setup_workspace -- --distro lyrical --variant ros_core
    bazel run //tools/dev:import_recipes -- --distro lyrical [--repo rclcpp ...]
    bazel run //tools/dev:setup_workspace -- --distro lyrical --variant ros_core

Per package (at <path> in its repository):

- overlay/** and MODULE.bazel are copied to <path>/, with every
  `@rosdistro//cc:X` label relabelled to the rosdep proxy that owns X
  (distros/rosdep/keys.yaml) and a bazel_dep on each proxy used added to
  MODULE.bazel. Files that don't exist upstream go in the overlay commit; an
  overlay file that replaces an upstream file becomes its own commit, so it
  ends up as a patch.
- patches/* are applied under <path>/ in source.json order, one commit each.
  A patch that doesn't apply to the pinned upstream commit is skipped and
  reported, for a developer to port by hand.

Then the clone is saved as the recipe (as //tools/dev:save_recipes would).
Only clones with no recipe yet are imported unless --force is given.
"""

import argparse
import json
import os
import re
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Set, Tuple

from tools.dev import generate_rosdep as gr
from tools.dev import recipes_lib as rl
from tools.dev.setup_workspace import DEFAULT_WORKSPACE, SRC_DIR

_ROSDISTRO_CC = re.compile(r'"@rosdistro//cc:([^"]+)"')
_BAZEL_DEP_LINE = re.compile(r'(?m)^bazel_dep\(name = "([^"]+)"')
_MODULE_NAME_RE = re.compile(r'(?ms)^module\([^)]*?name\s*=\s*"([^"]+)"')
_LOAD_RE = re.compile(r'(?ms)^load\(\s*"(@rosdistro//[^"]+\.bzl)"\s*,([^)]*)\)\n')
_REQUIREMENT_RE = re.compile(r'\brequirement\("([^"]+)"\)')
_PIP_LOAD_RE = re.compile(r'(?m)^load\("@pip_ros//:requirements\.bzl",\s*"requirement"\)\n')
_ROSDISTRO_AMENT_PKG_LINE = re.compile(r'(?m)^[ \t]*"@rosdistro//:ament_package",\n')
_ROSDISTRO_DEP_LINE = re.compile(r'(?m)^bazel_dep\(name = "rosdistro"[^\n]*\)\n')
_PIP_EXT_BLOCK = re.compile(
    r'(?ms)^pip_ros\s*=\s*use_extension\("@rosdistro//python:defs\.bzl",\s*"pip_ros"\)\n'
    r'(?:use_repo\(\s*pip_ros\b[^)]*\)\n)?'
)

# Symbols dissolved out of @rosdistro//*.bzl -> (new .bzl label, module name).
_SYMBOL_HOME: Dict[str, Tuple[str, str]] = {
    "ament_index": ("@ament_cmake_core//:defs.bzl", "ament_cmake_core"),
    "ament_package": ("@ament_cmake_core//:defs.bzl", "ament_cmake_core"),
    "ament_underlay": ("@ament_cmake_core//:defs.bzl", "ament_cmake_core"),
    "register_ament_files": ("@ament_cmake_core//:defs.bzl", "ament_cmake_core"),
    "register_ament_resource": ("@ament_cmake_core//:defs.bzl", "ament_cmake_core"),
    "AmentCMakeExportsInfo": ("@ament_cmake_core//:defs.bzl", "ament_cmake_core"),
    "ros_local_defines": ("@ament_cmake_ros_core//:defs.bzl", "ament_cmake_ros_core"),
    "ros_exports_header": ("@ament_cmake_ros_core//:defs.bzl", "ament_cmake_ros_core"),
    "collect_transitive_dynamic_deps": ("@rosdep//cc:defs.bzl", "rosdep"),
    "cc_public_headers": ("@rosdep//cc:defs.bzl", "rosdep"),
    "py_pytest": ("@ament_cmake_pytest//:defs.bzl", "ament_cmake_pytest"),
    "generate_version_h": ("@ament_cmake_gen_version_h//:defs.bzl", "ament_cmake_gen_version_h"),
    "generate_ros_version_defines": ("@ament_cmake_gen_version_h//:defs.bzl", "ament_cmake_gen_version_h"),
    "ros_version_header": ("@ament_cmake_gen_version_h//:defs.bzl", "ament_cmake_gen_version_h"),
    "ros_jrl_headers": ("@rosdep-jrl-cmakemodules//:defs.bzl", "rosdep-jrl-cmakemodules"),
    "bison": ("@rosdep-bison//:defs.bzl", "rosdep-bison"),
    "flex": ("@rosdep-flex//:defs.bzl", "rosdep-flex"),
}

# Fixed @rosdistro target labels that moved to their owning ROS/rosdep module.
_FIXED_LABELS: Dict[str, Tuple[str, str]] = {
    "@rosdistro//cc:bazel_test_helper": ("@ament_cmake_gtest//:bazel_test_helper", "ament_cmake_gtest"),
    "@rosdistro//cc:googletest": ("@ament_cmake_gtest//:googletest", "ament_cmake_gtest"),
    "@rosdistro//cc:boringssl_crypto_library": ("@rosdep-openssl//:boringssl_crypto_library", "rosdep-openssl"),
    "@rosdistro//cc:boringssl_ssl_library": ("@rosdep-openssl//:boringssl_ssl_library", "rosdep-openssl"),
    "@rosdistro//cc:openssl_crypto_library": ("@rosdep-openssl//:openssl_crypto_library", "rosdep-openssl"),
    "@rosdistro//cc:openssl_ssl_library": ("@rosdep-openssl//:openssl_ssl_library", "rosdep-openssl"),
    "@rosdistro//cc:OgreMain": ("@rviz_ogre_vendor//:OgreMain", "rviz_ogre_vendor"),
    "@rosdistro//cc:OgreMain_library": ("@rviz_ogre_vendor//:OgreMain_library", "rviz_ogre_vendor"),
    "@rosdistro//cc:OgreOverlay": ("@rviz_ogre_vendor//:OgreOverlay", "rviz_ogre_vendor"),
    "@rosdistro//cc:OgreOverlay_library": ("@rviz_ogre_vendor//:OgreOverlay_library", "rviz_ogre_vendor"),
    "@rosdistro//cc:mcap": ("@mcap_vendor//:mcap", "mcap_vendor"),
    "@rosdistro//cc:mcap_library": ("@mcap_vendor//:mcap_library", "mcap_vendor"),
    "@rosdistro//cc:opencv_contrib_ximgproc": ("@rosdep-libopencv-dev//:opencv_contrib_ximgproc", "rosdep-libopencv-dev"),
    "@rosdistro//cc:opencv_contrib_ximgproc_library": ("@rosdep-libopencv-dev//:opencv_contrib_ximgproc_library", "rosdep-libopencv-dev"),
    "@rosdistro//cc:avahi": ("@rosdep-libiio-dev//:avahi", "rosdep-libiio-dev"),
    "@rosdistro//cc:avahi_library": ("@rosdep-libiio-dev//:avahi_library", "rosdep-libiio-dev"),
    "@rosdistro//cc:glu": ("@rosdep-wxwidgets//:glu", "rosdep-wxwidgets"),
    "@rosdistro//cc:glu_library": ("@rosdep-wxwidgets//:glu_library", "rosdep-wxwidgets"),
    "@rosdistro//cc:poco_foundation": ("@rosdep-libgstreamer-plugins-base1.0-dev//:poco_foundation", "rosdep-libgstreamer-plugins-base1.0-dev"),
    "@rosdistro//cc:poco_foundation_shared": ("@rosdep-libgstreamer-plugins-base1.0-dev//:poco_foundation_shared", "rosdep-libgstreamer-plugins-base1.0-dev"),
    "@rosdistro//cc:qhull_r_shared": ("@rosdep-libpcl-all-dev//:qhull_r_shared", "rosdep-libpcl-all-dev"),
    "@rosdistro//cc:qhull_r": ("@rosdep-libpcl-all-dev//:qhull_r", "rosdep-libpcl-all-dev"),
    "@rosdistro//cc:osqp": ("@rosdep-osqp//:osqp", "rosdep-osqp"),
    "@rosdistro//cc:osqp_library": ("@rosdep-osqp//:osqp_library", "rosdep-osqp"),
    "@rosdistro//cc:cppzmq": ("@rosdep-cppzmq//:cppzmq", "rosdep-cppzmq"),
    "@rosdistro//cc:magic_enum": ("@rosdep-magic-enum//:magic_enum", "rosdep-magic-enum"),
    "@rosdistro//cc:fp16": ("@rosdep-fp16//:fp16", "rosdep-fp16"),
    "@rosdistro//cc:libxcb_library": ("@rosdep-libxcb//:libxcb_library", "rosdep-libxcb"),
    "@rosdistro//cc:libarchive": ("@rosdep-libarchive-dev//:libarchive", "rosdep-libarchive-dev"),
    "@rosdistro//cc:libarchive_library": ("@rosdep-libarchive-dev//:libarchive_library", "rosdep-libarchive-dev"),
    "@rosdistro//cc:libcaer": ("@rosdep-libcaer//:libcaer", "rosdep-libcaer"),
    "@rosdistro//cc:libcaer_library": ("@rosdep-libcaer//:libcaer_library", "rosdep-libcaer"),
    "@rosdistro//cc:phidget22": ("@rosdep-libphidget22//:phidget22", "rosdep-libphidget22"),
    "@rosdistro//cc:phidget22_library": ("@rosdep-libphidget22//:phidget22_library", "rosdep-libphidget22"),
    "@rosdistro//cc:xlink": ("@rosdep-xlink//:xlink", "rosdep-xlink"),
    "@rosdistro//cc:xlink_library": ("@rosdep-xlink//:xlink_library", "rosdep-xlink"),
    "@rosdistro//cc:mujoco": ("@rosdep-mujoco//:mujoco", "rosdep-mujoco"),
    "@rosdistro//cc:mujoco_library": ("@rosdep-mujoco//:mujoco_library", "rosdep-mujoco"),
    "@rosdistro//cc:mujoco_simulate_library": ("@rosdep-mujoco//:mujoco_simulate_library", "rosdep-mujoco"),
    "@rosdistro//cc:webots-bin": ("@rosdep-webots//:webots-bin", "rosdep-webots"),
    "@rosdistro//cc:webots_runtime_data": ("@rosdep-webots//:webots_runtime_data", "rosdep-webots"),
    "@rosdistro//cc/gz:gz-common": ("@gz_common_vendor//:gz-common", "gz_common_vendor"),
    "@rosdistro//cc/gz:gz-common_library": ("@gz_common_vendor//:gz-common_library", "gz_common_vendor"),
    "@rosdistro//cc/gz:gz-math-eigen3_library": ("@gz_math_vendor//:gz-math-eigen3_library", "gz_math_vendor"),
    "@rosdistro//cc/gz:gz-msgs": ("@gz_msgs_vendor//:gz-msgs", "gz_msgs_vendor"),
    "@rosdistro//cc/gz:gz-msgs_library": ("@gz_msgs_vendor//:gz-msgs_library", "gz_msgs_vendor"),
    "@rosdistro//cc/gz:sdformat": ("@sdformat_vendor//:sdformat", "sdformat_vendor"),
    "@rosdistro//cc/gz:sdformat_library": ("@sdformat_vendor//:sdformat_library", "sdformat_vendor"),
    "@rosdistro//cc:libuuid": ("@rosdep-uuid//:libuuid", "rosdep-uuid"),
    "@rosdistro//cc:libuuid_library": ("@rosdep-uuid//:libuuid_library", "rosdep-uuid"),
    "@rosdistro//cc:flatc": ("@rosdep-libflatbuffers-dev//:flatc", "rosdep-libflatbuffers-dev"),
    "@rosdistro//cc:absl_memory": ("@rosdep-abseil-cpp//:absl_memory", "rosdep-abseil-cpp"),
    "@rosdistro//cc:absl_optional": ("@rosdep-abseil-cpp//:absl_optional", "rosdep-abseil-cpp"),
    "@rosdistro//cc:absl_strings": ("@rosdep-abseil-cpp//:absl_strings", "rosdep-abseil-cpp"),
    "@rosdistro//cc:absl_synchronization": ("@rosdep-abseil-cpp//:absl_synchronization", "rosdep-abseil-cpp"),
    "@rosdistro//cc:ffmpeg_avcodec": ("@rosdep-ffmpeg//:ffmpeg_avcodec", "rosdep-ffmpeg"),
    "@rosdistro//cc:ffmpeg_avcodec_shared": ("@rosdep-ffmpeg//:ffmpeg_avcodec_shared", "rosdep-ffmpeg"),
    "@rosdistro//cc:ffmpeg_avformat": ("@rosdep-ffmpeg//:ffmpeg_avformat", "rosdep-ffmpeg"),
    "@rosdistro//cc:ffmpeg_avformat_shared": ("@rosdep-ffmpeg//:ffmpeg_avformat_shared", "rosdep-ffmpeg"),
    "@rosdistro//cc:ffmpeg_avutil": ("@rosdep-ffmpeg//:ffmpeg_avutil", "rosdep-ffmpeg"),
    "@rosdistro//cc:ffmpeg_avutil_shared": ("@rosdep-ffmpeg//:ffmpeg_avutil_shared", "rosdep-ffmpeg"),
    "@rosdistro//cc:ffmpeg_swresample": ("@rosdep-ffmpeg//:ffmpeg_swresample", "rosdep-ffmpeg"),
    "@rosdistro//cc:ffmpeg_swresample_shared": ("@rosdep-ffmpeg//:ffmpeg_swresample_shared", "rosdep-ffmpeg"),
    "@rosdistro//cc:ffmpeg_swscale": ("@rosdep-ffmpeg//:ffmpeg_swscale", "rosdep-ffmpeg"),
    "@rosdistro//cc:ffmpeg_swscale_shared": ("@rosdep-ffmpeg//:ffmpeg_swscale_shared", "rosdep-ffmpeg"),
    "@rosdistro//:rmw": ("@rmw_implementation//:rmw", "rmw_implementation"),
    "@rosdistro//:tracing_enabled_linux": ("@tracetools//:tracing_enabled_linux", "tracetools"),
    "@rosdistro//:install_prefix": ("@ros_workspace//:install_prefix", "ros_workspace"),
    "@rosdistro//:dynamic_mode_off": ("@rosdep//:static_linkage", "rosdep"),
}

# Runtime attributes moved off ament_package onto :ament_runtime (ament_index).
_RUNTIME_TARGET_ATTRS = ("executables", "programs", "libraries", "sonames", "components", "lib_data")
_RUNTIME_RESOURCE_ATTRS = ("data", "data_strip_prefix", "data_strip_prefixes",
                           "plugins", "plugin_category", "plugin_categories")
_RUNTIME_SHARED_ATTRS = ("export_name", "package_xml")
_AMENT_BLOCK_RE = re.compile(r"^(ament_index|ament_package)\(\n(.*?)^\)\n", re.M | re.S)
_ATTR_START_RE = re.compile(r"^    ([a-z_]+) = ", re.M)


@dataclass
class PackageImport:
    package: str
    path: str
    version: str = ""
    overlay_files: int = 0
    replaced_upstream: List[str] = field(default_factory=list)
    patches_applied: List[str] = field(default_factory=list)
    patches_failed: List[str] = field(default_factory=list)
    unowned_targets: List[str] = field(default_factory=list)
    proxies: List[str] = field(default_factory=list)


@dataclass
class RepoImport:
    name: str
    action: str = ""      # imported, skipped, failed
    detail: str = ""
    packages: List[PackageImport] = field(default_factory=list)


def _norm_pip(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def load_pip_owners(rosdep_dir: Path) -> Dict[str, Tuple[str, str]]:
    """
    Scan distros/rosdep/rosdep-python3-*/BUILD.bazel for `alias(name = "...")`.
    Returns normalized_pip_name -> (proxy_module, target_name).
    """
    out: Dict[str, Tuple[str, str]] = {}
    if not rosdep_dir.is_dir():
        return out
    alias_re = re.compile(r'(?ms)^alias\(\s*name = "([^"]+)"')
    for proxy in sorted(rosdep_dir.glob("rosdep-python3-*")):
        build = proxy / "BUILD.bazel"
        if not build.is_file():
            continue
        for target in alias_re.findall(build.read_text(errors="replace")):
            out.setdefault(_norm_pip(target), (proxy.name, target))
    return out


def relabel_loads(text: str) -> Tuple[str, Set[str]]:
    """
    Dissolve `load("@rosdistro//...bzl", ...)` into the owning ROS/rosdep
    modules. Unmapped symbols remain on their original load.
    """
    deps: Set[str] = set()
    # Parse both `"sym"` and `alias = "sym"` items inside a load().
    item_re = re.compile(r'(?:([A-Za-z_]\w*)\s*=\s*)?"([^"]+)"')

    def sub(m: re.Match) -> str:
        orig_bzl, args_body = m.group(1), m.group(2)
        grouped: Dict[str, List[str]] = {}
        kept: List[str] = []
        for alias, sym in item_re.findall(args_body):
            rendered = f'{alias} = "{sym}"' if alias else f'"{sym}"'
            home = _SYMBOL_HOME.get(sym)
            if home is None:
                kept.append(rendered)
            else:
                new_bzl, mod = home
                grouped.setdefault(new_bzl, []).append(rendered)
                deps.add(mod)
        lines = [f'load("{bzl}", {", ".join(syms)})\n' for bzl, syms in sorted(grouped.items())]
        if kept:
            lines.append(f'load("{orig_bzl}", {", ".join(kept)})\n')
        return "".join(lines)

    return _LOAD_RE.sub(sub, text), deps


def relabel_requirements(text: str, pip_owners: Dict[str, Tuple[str, str]]) -> Tuple[str, Set[str], Set[str]]:
    """Replace `requirement("pkg")` with `"@rosdep-python3-*//:target"`."""
    deps: Set[str] = set()
    unowned: Set[str] = set()

    def sub(m: re.Match) -> str:
        pkg = m.group(1)
        hit = pip_owners.get(_norm_pip(pkg))
        if hit is None:
            unowned.add(f"pip:{pkg}")
            return m.group(0)
        proxy, target = hit
        deps.add(proxy)
        return f'"@{proxy}//:{target}"'

    out = _REQUIREMENT_RE.sub(sub, text)
    if not _REQUIREMENT_RE.search(out):
        out = _PIP_LOAD_RE.sub("", out)
    return out, deps, unowned


def _split_attrs(body: str) -> Tuple[str, List[Tuple[str, str]]]:
    starts = [(m.start(), m.group(1)) for m in _ATTR_START_RE.finditer(body)]
    attrs = [(name, body[pos:(starts[i + 1][0] if i + 1 < len(starts) else len(body))])
             for i, (pos, name) in enumerate(starts)]
    lead = body[:starts[0][0]] if starts else body
    return lead, attrs


def _add_dep_attr(attrs: List[Tuple[str, str]], label: str) -> List[Tuple[str, str]] | None:
    out = list(attrs)
    for i, (n, t) in enumerate(out):
        if n != "deps":
            continue
        if f'"{label}"' in t:
            return out
        m = re.match(r"    deps = \[\n", t)
        if m:
            out[i] = (n, t[:m.end()] + f'        "{label}",\n' + t[m.end():])
            return out
        m2 = re.fullmatch(r"    deps = (.*),\n", t, re.S)
        if m2:
            out[i] = (n, f'    deps = ["{label}"] + {m2.group(1)},\n')
            return out
        return None
    return out + [("deps", f'    deps = ["{label}"],\n')]


def migrate_ament_runtime(text: str) -> Tuple[str, Set[str]]:
    """
    Move runtime attributes off `ament_package` onto an `ament_index` target
    named `:ament_runtime` that `ament_package` depends on, matching check_deps.
    """
    blocks = list(_AMENT_BLOCK_RE.finditer(text))
    packages = [b for b in blocks if b.group(1) == "ament_package"]
    indexes = [b for b in blocks if b.group(1) == "ament_index"]
    if len(packages) != 1:
        return text, set()
    pkg = packages[0]
    plead, pattrs = _split_attrs(pkg.group(2))
    moving = [(n, t) for n, t in pattrs if n in _RUNTIME_TARGET_ATTRS or n in _RUNTIME_RESOURCE_ATTRS]
    if not moving or any(re.search(r'^    name = "ament_runtime",$', b.group(2), re.M) for b in indexes):
        return text, set()

    deps_str = dict(pattrs).get("deps", "")
    runtime: List[Tuple[str, str]] = ([("name", '    name = "ament_runtime",\n')]
                                      + [(n, t) for n, t in pattrs if n in _RUNTIME_SHARED_ATTRS] + moving)
    if '":ament_index"' in deps_str:
        runtime_with_idx = _add_dep_attr(runtime, ":ament_index")
        if runtime_with_idx is not None:
            runtime = runtime_with_idx
    new_runtime = "ament_index(\n" + "".join(t for _, t in runtime) + ")\n"

    kept = [(n, t) for n, t in pattrs if n not in _RUNTIME_TARGET_ATTRS and n not in _RUNTIME_RESOURCE_ATTRS]
    kept_with_rt = _add_dep_attr(kept, ":ament_runtime")
    if kept_with_rt is None:
        return text, set()
    kept = [(n, t.replace('        ":ament_index",\n', "") if n == "deps" else t) for n, t in kept_with_rt]
    new_pkg = f"ament_package(\n{plead}" + "".join(t for _, t in kept) + ")\n"
    out = text[:pkg.start()] + new_runtime + "\n" + new_pkg + text[pkg.end():]

    # Ensure `ament_index` is loaded from @ament_cmake_core//:defs.bzl.
    loads = [m for m in re.finditer(r"^load\((.*?)\)\n", out, re.M | re.S)
             if '"ament_package"' in m.group(1) or '"ament_index"' in m.group(1)]
    if loads and not any('"ament_index"' in m.group(1) for m in loads):
        m = loads[0]
        out = out[:m.start()] + m.group(0).replace('"ament_package"', '"ament_index", "ament_package"', 1) + out[m.end():]
    return out, {"ament_cmake_core"}


def relabel(text: str, owner: Dict[str, str],
            pip_owners: Dict[str, Tuple[str, str]] | None = None) -> Tuple[str, Set[str], Set[str]]:
    """
    Dissolve `@rosdistro` references into their owning ROS modules and
    `@rosdep-*` proxies. Returns (new text, modules/proxies used, unowned targets).
    """
    used: Set[str] = set()
    unowned: Set[str] = set()

    text, load_deps = relabel_loads(text)
    used |= load_deps
    text = _ROSDISTRO_AMENT_PKG_LINE.sub("", text)

    for old, (new, mod) in _FIXED_LABELS.items():
        if f'"{old}"' in text:
            text = text.replace(f'"{old}"', f'"{new}"')
            used.add(mod)

    def sub(m: re.Match) -> str:
        target = m.group(1)
        if target.endswith(".bzl"):
            return m.group(0)
        key = owner.get(target)
        if key is None:
            unowned.add(target)
            return m.group(0)
        used.add(gr.proxy_name(key))
        return f'"@{gr.proxy_name(key)}//:{target}"'

    text = _ROSDISTRO_CC.sub(sub, text)
    if pip_owners is not None:
        text, pip_deps, pip_unowned = relabel_requirements(text, pip_owners)
        used |= pip_deps
        unowned |= pip_unowned
    return text, used, unowned


def add_proxy_deps(module_text: str, proxies: Set[str]) -> str:
    """
    Drop `rosdistro` and its `pip_ros` extension from MODULE.bazel, and add a
    `bazel_dep` for each proxy/module MODULE.bazel doesn't depend on yet.
    """
    module_text = _ROSDISTRO_DEP_LINE.sub("", module_text)
    module_text = _PIP_EXT_BLOCK.sub("", module_text)
    self_match = _MODULE_NAME_RE.search(module_text)
    self_name = self_match.group(1) if self_match else ""
    have = set(_BAZEL_DEP_LINE.findall(module_text)) | ({self_name} if self_name else set())
    missing = sorted(p for p in proxies if p not in have)
    if not missing:
        return module_text
    lines = ["", "# Third-party dependencies, through rosdep proxy modules (distros/rosdep/)."]
    lines += [f'bazel_dep(name = "{p}", version = "0.0.0")' for p in missing]
    return module_text.rstrip("\n") + "\n" + "\n".join(lines) + "\n"


def module_files(module_dir: Path) -> Dict[str, Path]:
    """Files a module version adds to its package: overlay/** plus MODULE.bazel."""
    files = {str(p.relative_to(module_dir / "overlay")): p
             for p in sorted((module_dir / "overlay").rglob("*")) if p.is_file()}
    files["MODULE.bazel"] = module_dir / "MODULE.bazel"
    return files


def patch_order(module_dir: Path) -> Tuple[List[str], int]:
    """Patch file names in the order source.json applies them, and the strip level."""
    source = json.loads((module_dir / "source.json").read_text())
    names = list(source.get("patches") or {})
    on_disk = sorted(p.name for p in (module_dir / "patches").glob("*")) if (module_dir / "patches").is_dir() else []
    names += [n for n in on_disk if n not in names]
    return names, int(source.get("patch_strip", 0))


def stage_package(repo_dir: Path, pkg: str, path: str, module_dir: Path, owner: Dict[str, str],
                  upstream: Set[str],
                  pip_owners: Dict[str, Tuple[str, str]] | None = None
                  ) -> Tuple[PackageImport, Dict[str, bytes], Dict[str, bytes]]:
    """
    Work out what one package adds. Returns (report, new files, replaced
    upstream files), both keyed by path relative to the repository root.
    """
    rep = PackageImport(package=pkg, path=path, version=module_dir.name)
    proxies: Set[str] = set()
    unowned: Set[str] = set()
    texts: Dict[str, bytes] = {}
    for rel, src in module_files(module_dir).items():
        data = src.read_bytes()
        if src.suffix in (".bazel", ".bzl") or src.name in ("BUILD", "MODULE.bazel"):
            text, used, missing = relabel(data.decode(), owner, pip_owners)
            if src.name in ("BUILD", "BUILD.bazel"):
                text, rt_deps = migrate_ament_runtime(text)
                used |= rt_deps
            proxies |= used
            unowned |= missing
            data = text.encode()
        texts[rel] = data
    texts["MODULE.bazel"] = add_proxy_deps(texts["MODULE.bazel"].decode(), proxies).encode()
    rep.proxies = sorted(proxies)
    rep.unowned_targets = sorted(unowned)
    new: Dict[str, bytes] = {}
    replaced: Dict[str, bytes] = {}
    for rel, data in texts.items():
        full = rel if path == "." else f"{path}/{rel}"
        (replaced if full in upstream else new)[full] = data
    rep.overlay_files = len(new)
    rep.replaced_upstream = sorted(replaced)
    return rep, new, replaced


def write_files(repo_dir: Path, files: Dict[str, bytes]) -> None:
    for rel, data in files.items():
        dst = repo_dir / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(data)


def import_repo(repo_dir: Path, recipe_dir: Path, pin: str, branch: str, modules_dir: Path,
                latest: Dict[str, str], owner: Dict[str, str], force: bool,
                pip_owners: Dict[str, Tuple[str, str]] | None = None) -> RepoImport:
    report = RepoImport(name=repo_dir.name)
    if recipe_dir.exists() and not force:
        report.action, report.detail = "skipped", "already has a recipe (use --force to re-import)"
        return report
    packages = {p: path for p, path in rl.find_packages(repo_dir).items() if p in latest}
    if not packages:
        report.action, report.detail = "skipped", "no package here has an RCR module"
        return report
    if rl.operation_in_progress(repo_dir) or rl.is_dirty(repo_dir):
        report.action, report.detail = "failed", "clone has uncommitted changes or an operation in progress"
        return report

    rl.ensure_commit(repo_dir, pin)
    rl.git(repo_dir, "checkout", "--quiet", "--force", "-B", branch, pin)
    rl.git(repo_dir, "clean", "--quiet", "-fdx")
    upstream = rl.files_at(repo_dir, pin)

    staged = []
    all_new: Dict[str, bytes] = {}
    for pkg, path in sorted(packages.items()):
        module_dir = modules_dir / pkg / latest[pkg]
        rep, new, replaced = stage_package(repo_dir, pkg, path, module_dir, owner, upstream, pip_owners)
        staged.append((pkg, path, module_dir, rep, replaced))
        all_new.update(new)
        report.packages.append(rep)

    # 1. One overlay commit with every new file (formatted, since relabelling
    #    can leave lists out of buildifier's order).
    write_files(repo_dir, all_new)
    rl.format_bazel_files([repo_dir / p for p in sorted(all_new) if rl.is_bazel_file(p)])
    rl.git(repo_dir, "add", "--all", "--force", ".")
    if rl.git(repo_dir, "diff", "--cached", "--quiet", check=False).returncode != 0:
        rl.git(repo_dir, "commit", "--quiet", "--no-verify", "-m", rl.OVERLAY_SUBJECT, env=rl.TOOL_IDENTITY)

    for pkg, path, module_dir, rep, replaced in staged:
        # 2. Overlay files that replace upstream files, as their own commit.
        if replaced:
            write_files(repo_dir, replaced)
            rl.git(repo_dir, "add", "--", *replaced)
        # Upstream may already ship the RCR version (e.g. after upstreaming):
        # then there is nothing to commit.
        if replaced and rl.git(repo_dir, "diff", "--cached", "--quiet", check=False).returncode != 0:
            rl.git(repo_dir, "commit", "--quiet", "--no-verify", "-m",
                   f"{pkg}: replace {', '.join(sorted(replaced))} with the RCR version\n\n"
                   f"Imported from modules/{pkg}/{module_dir.name}/overlay.", env=rl.TOOL_IDENTITY)
        # 3. The module's patches, re-rooted under the package's path.
        names, strip = patch_order(module_dir)
        for name in names:
            patch = module_dir / "patches" / name
            args = ["apply", "--index", f"-p{strip}"]
            if path != ".":
                args.append(f"--directory={path}")
            if rl.git(repo_dir, *args, "--check", str(patch), check=False).returncode != 0:
                rep.patches_failed.append(name)
                continue
            rl.git(repo_dir, *args, str(patch))
            rl.git(repo_dir, "commit", "--quiet", "--no-verify", "-m",
                   f"{pkg}: {name}\n\nImported from modules/{pkg}/{module_dir.name}/patches/{name}.",
                   env=rl.TOOL_IDENTITY)
            rep.patches_applied.append(name)

    rl.write_recipe(recipe_dir, rl.recipe_from_clone(repo_dir, pin))
    rl.write_state(repo_dir, pin, recipe_dir)
    failed = sum(len(p.patches_failed) for p in report.packages)
    report.action = "imported"
    report.detail = f"{len(report.packages)} packages" + (f", {failed} patches to port by hand" if failed else "")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--distro", required=True)
    parser.add_argument("--workspace", default=DEFAULT_WORKSPACE)
    parser.add_argument("--repo", action="append", help="Only import these repositories (repeatable).")
    parser.add_argument("--force", action="store_true", help="Re-import repositories that already have a recipe.")
    parser.add_argument("--report", type=Path, help="Write a JSON report here.")
    args = parser.parse_args()

    repo_root = Path(os.environ.get("BUILD_WORKSPACE_DIRECTORY", ".")).resolve()
    modules_dir = repo_root / "modules"
    distro_dir = repo_root / "distros" / args.distro
    pins = rl.distro_pins(distro_dir)
    src = (repo_root / args.workspace / SRC_DIR).resolve()
    latest = gr.latest_modules(modules_dir)
    rosdep_dir = repo_root / gr.ROSDEP_DIR
    owner = gr.owners(gr.load_keys(rosdep_dir / gr.KEYS_FILE))
    pip_owners = load_pip_owners(rosdep_dir)
    branch = rl.branch_name(args.distro)

    names = args.repo or sorted(p.name for p in src.iterdir() if (p / ".git").exists())
    reports: List[RepoImport] = []
    for name in names:
        if name not in pins:
            reports.append(RepoImport(name, "failed", f"not in {args.distro}'s repos files"))
            continue
        try:
            reports.append(import_repo(src / name, distro_dir / "recipes" / name, str(pins[name]["version"]),
                                       branch, modules_dir, latest, owner, args.force, pip_owners))
        except rl.RecipeError as e:
            reports.append(RepoImport(name, "failed", str(e)))

    unowned: Set[str] = set()
    for r in reports:
        print(f"  {r.name}: {r.action}" + (f" -- {r.detail}" if r.detail else ""))
        for p in r.packages:
            for name in p.patches_failed:
                print(f"      {p.package}: patch {name} does not apply", file=sys.stderr)
            unowned |= set(p.unowned_targets)
    if unowned:
        print(f"targets with no rosdep proxy yet (left as @rosdistro//cc): {', '.join(sorted(unowned))}",
              file=sys.stderr)
    if args.report:
        args.report.write_text(json.dumps([asdict(r) for r in reports], indent=2) + "\n")
    if any(r.action == "failed" for r in reports):
        sys.exit(1)


if __name__ == "__main__":
    main()
