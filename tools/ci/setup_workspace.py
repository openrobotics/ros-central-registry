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
Setup a Bazel workspace for testing ROS distributions in CI.
"""

import argparse
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Dict, List

from tools.ci.bzlmod_lib import scan_module_for_dependencies
from tools.ci.bzlmod_lib import find_packages_with_newer_versions

VARIANTS = {
    "all": "ros",
    "core": "ros_core",
    "base": "ros_base",
    "desktop": "desktop",
    "desktop_full": "desktop_full",
    "perception": "perception",
    "simulation": "simulation",
}

# LLVM release the hermetic toolchain's libc++/compiler-rt sources are pinned
# to (via llvm.version(...) in the generated MODULE.bazel). Newer libc++
# releases (23.x) dropped transitive standard-library includes that several
# BCR modules we can't patch from rosdistro (fastdds, uncrustify, ...) still
# rely on, so hold at 21.x -- the line hermetic-llvm's (now upstreamed)
# llvm21_third_party_zstd fix targets.
LLVM_VERSION = "21.1.8"


# From-source Qt 6 modules (staged under bcr_staging/modules/, served via the
# bcr_staging registry -- see BAZELRC_TEMPLATE). These replace the prebuilt
# rules_qt binaries.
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


def render_qt_deps() -> str:
    """bazel_dep lines for every from-source Qt module."""
    return "".join(
        f'bazel_dep(name = "{name}", version = "{QT_VERSION}")\n' for name in QT_MODULES
    )


# Hermetic CUDA toolkit for @libtorch's (opt-in) CUDA backend and the
# cuda_buffer* packages. rules_cuda only honours cuda.toolkit() and
# cuda.redist_json() tags from the root module, so they can't live in
# rosdistro's MODULE.bazel. The staged rules_cuda (bcr_staging/modules/
# rules_cuda/*/patches/multiplatform_redist.patch) makes this a no-op on macOS
# hosts and maps linux-arm64 to NVIDIA's linux-sbsa redist. Only the redist
# index is fetched eagerly; component archives are fetched lazily, i.e. only
# by builds that use --config=cuda.
CUDA_REDIST_VERSION = "12.8.1"
CUDA_REDIST_COMPONENTS = (
    "cccl",
    "cublas",
    "cudart",
    "cufft",
    "cupti",
    "curand",
    "cusolver",
    "cusparse",
    "nvcc",
    "nvjitlink",
    "nvml",
    "nvrtc",
    "nvtx",
)


def render_cuda_toolkit() -> str:
    """Root-module rules_cuda configuration (see CUDA_REDIST_VERSION)."""
    components = "".join(f'        "{c}",\n' for c in CUDA_REDIST_COMPONENTS)
    return (
        "# Hermetic CUDA toolkit (see tools/ci/setup_workspace.py:CUDA_REDIST_VERSION).\n"
        "# Unused unless a build passes --config=cuda.\n"
        'cuda = use_extension("@rules_cuda//cuda:extensions.bzl", "toolchain")\n'
        "cuda.redist_json(\n"
        '    name = "rules_cuda_redist_json",\n'
        "    components = [\n"
        f"{components}"
        "    ],\n"
        f'    version = "{CUDA_REDIST_VERSION}",\n'
        ")\n"
        'cuda.toolkit(name = "cuda")\n'
        'use_repo(cuda, "cuda")\n'
    )


BAZELRC_TEMPLATE = """# Copyright 2026 Open Source Robotics Foundation, Inc.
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

## COMMON OPTIONS

# This suppresses warnings that bazel emits when two dependencies rely
# on different versions of a single module. This is what allows us to
# load 0.0.0 versions of RCR package and have bazel resolve the correct
# package for the ROS distribution we are using.
common --check_direct_dependencies=off

# This tells Bazel to look locally for RCR modules at the root of this
# project, additional "staged" BCR modules in the bcr_staging folder
# in this workspace, and ultimately at the BCR for the rest.
common --registry=file:///%workspace%/..             \\
       --registry=file:///%workspace%/../bcr_staging \\
       --registry=https://bcr.bazel.build

# If a "vendor" folder is present (see //tools/ci:vendor_modules), read
# vendored module sources from it instead of fetching/extracting them,
# so in-place edits to vendored modules are picked up by the build.
common --vendor_dir=vendor

# This provides read-only access to a shared Bazel remote cache offered
# by Intrinsic. It helps speed up fresh checkouts from upstream.
common --remote_cache=https://storage.googleapis.com/intrinsic-opensource-buildcache
common --remote_upload_local_results=false
common --remote_cache_compression=true

# Use a mirror in the same bucket for module source tarballs: before the
# origin for small upstream servers, and as a fallback for GitHub. See
# downloader.cfg.
# (Relative paths here are resolved against the workspace root;
# %workspace% isn't expanded for this flag.)
common --downloader_config=downloader.cfg

# Critical ROS environment variables needed at test-time.
common --test_env=ROS_DISTRO="{distro}"
common --test_env=ROS_HOME=".ros"
common --test_env=LD_LIBRARY_PATH=lib
common --test_env=DYLD_LIBRARY_PATH=lib
common --test_env=TMPDIR={tmpdir}
common --test_env=QT_QPA_PLATFORM="offscreen"

# Critical ROS environment variables needed at run-time.
common --run_env=ROS_DISTRO="{distro}"
common --run_env=ROS_HOME=".ros"
common --run_env=LD_LIBRARY_PATH=lib
common --run_env=DYLD_LIBRARY_PATH=lib
common --run_env=TMPDIR={tmpdir}
common:linux --run_env=QT_QPA_PLATFORM="xcb"
common:macos --run_env=QT_QPA_PLATFORM="cocoa"
common:windows --run_env=QT_QPA_PLATFORM="windows"

# macOS allows only a handful of SysV shared memory segments system-wide
# (kern.sysv.shmmni=32, kern.sysv.shmmax=4MB), which RTI Connext DDS's SHMEM
# transport exhausts as soon as a few participants run at once (e.g. tests in
# parallel). Restrict rmw_connextdds to UDPv4 there with a default QoS profile,
# rather than requiring kernel tweaks. Other RMWs ignore NDDS_QOS_PROFILES.
# Bazel does not expand %workspace% in --test_env/--run_env, so this is the
# absolute path setup_workspace wrote the profile to (re-run it if you move the
# workspace).
common:macos --test_env=NDDS_QOS_PROFILES={rti_qos_profiles}
common:macos --run_env=NDDS_QOS_PROFILES={rti_qos_profiles}

# Propagate select X11 variables through to the test sandbox, so that
# any test that uses the display has access to it.
common --test_env=DISPLAY
common --test_env=XAUTHORITY
common --test_env=WAYLAND_DISPLAY

# Without a console (as under Bazel on Windows) Qt routes qDebug/QTest output
# to OutputDebugString, leaving test.log empty. Force it to stderr/stdout.
common --test_env=QT_FORCE_STDERR_LOGGING=1

# Our approach to message generation works on a per-message dependency
# chain. We need to be able to merge messages into 
common --incompatible_default_to_explicit_init_py

# This restricts the environment variables available to build actions, 
# keeping the build environment more hermetic.
common --incompatible_strict_action_env

# Don't build runfiles symlink trees for every binary; Bazel still creates
# them when a target is run or tested. Applied everywhere (not just CI):
# the ament_index-shaped runfiles trees are large, and building one per
# binary consumes a lot of inodes for no benefit until the target is run.
common --nobuild_runfile_links

# Windows defaults to manifest-only runfiles, but the ROS runtime looks things
# up on disk relative to the runfiles tree (ament index, plugin XML, and the
# lib/ directory that LD_LIBRARY_PATH/PATH point at for DLLs loaded by name).
# Materialise runfiles trees there too (still only when running/testing).
common:windows --enable_runfiles

# CI specific performance/reliability tweaks -- safe to use anywhere,
# require no credentials (this is what forks get; see cache_write_config
# below for the part that isn't safe on a fork). Keep repo_contents_cache
# outside --repository_cache so setup-bazel's actions/cache archive only
# stores compressed tarballs while still caching unpacked repos across
# Bazel invocations within the same CI job.
common:ci --http_timeout_scaling=3.0
common:ci --experimental_repository_downloader_retries=10
common:ci --repo_contents_cache={tmpdir}/repo_contents_cache
common:ci --ui_event_filters=-INFO,-DEBUG
{cache_write_config}

# We support the following variants of ROS distributions. This allows you
# to build or test the entire variant with a --config flag.
{variants}

# Automatically pick configurations for the platform running bazel.
# For example, macos on macos, linux on linux, etc.
common --enable_platform_specific_config

# Short, all-lowercase output root on Windows. This avoids two problems:
#  1. The rules_ruby msys64 glob crash: Bazel stores the output base
#     lowercased ("c:/users/...") while Windows resolves it to its real case
#     ("C:/Users/..."), and the case-sensitive PathFragment.relativeTo then
#     aborts the whole build. A path with no capitalized component (no
#     "Users") removes the mismatch.
#  2. MAX_PATH (260 character) overruns deep in runfiles/typeshed trees.
# CI overrides this with its own startup --output_user_root (a later rc file).
startup:windows --output_user_root=C:/b

# Stop the profiler from being fatal — even with less build pressure,
# a resource issue shouldn't take down the whole bazel command.
common --noexperimental_collect_system_network_usage

## BUILD OPTIONS

# Just a small amount of compiler optimization leads to signficantly faster
# simulation speeds. Do not remove this unless you absolutely need to.
build --@llvm//config:fastbuild_optimization_mode=O1

# Download outputs of requested top-level targets (and their runfiles, such as
# shared libraries needed at runtime), without pulling down intermediate .o/.a
# files whose downstream link actions are already remote cache hits. CI
# overrides this to `minimal` below so build/test jobs only download inputs for
# cache-miss actions that actually execute locally.
build --remote_download_outputs=toplevel
build:ci --remote_download_outputs=minimal

# Some packages bake a scratch-directory path into compiled test binaries via
# local_defines (e.g. rcutils' BUILD_DIR), which --test_env/--run_env can't
# reach since it's resolved at compile time, not test run-time. Expose the
# same caller-resolved TMPDIR (see above) as a Make variable so those
# local_defines/env attributes can pick it up via $(TMPDIR) substitution.
build --define=TMPDIR={tmpdir}

# Ensure that we use toolchains_llvm instead of the host toolchain.
build --repo_env="BAZEL_DO_NOT_DETECT_CPP_TOOLCHAIN=1"

# Ignore any host-level pip configurations and pull public python dependencies.
build --repo_env="PIP_CONFIG_FILE=/dev/null"

# Our bazel distribution provides conversion utilities for transforming
# ROS messages to .proto files. This prevent protobuf from trying to
# recompile itself in response to environment changes.
build --@protobuf//bazel/toolchains:prefer_prebuilt_protoc

# This tells our hermetic LLVM compiler to stub some GCC functions that
# are used in several places around the ROS Bazel workspace/
build --@llvm//config:experimental_stub_libgcc_s=True

# The workspace builds all C++ universally as C++23 to guarantee a uniform
# language standard and prevent C++ standard-level ABI incompatibilities across
# targets. Set the language standard once for every C++ compile, in both the
# target and exec (host tool) configurations. NEVER specify `-std=c++*` in
# per-target `copts` or `cxxopts` inside `BUILD.bazel` files.
build --cxxopt=-std=c++23
build --host_cxxopt=-std=c++23

# ==============================================================================
# WARNING: PER-FILE C++ STANDARD EXCEPTIONS
# ==============================================================================
# Mixing C++ standards across translation units risks subtle ODR and ABI
# incompatibilities. Do NOT add entries here unless an upstream or third-party
# package uses language or standard-library constructs that were hard-removed in
# C++20/C++23 and cannot be cleanly patched in source. Every exception below
# MUST document the exact symbol/construct and reason it cannot compile as C++23:
#
# 1. @fastdds (eProsima Fast-DDS 3.4.2):
#    Reason: `include/fastdds/utils/collections/impl/node-sizes/FixedSizeQueue.hpp`
#    invokes `std::allocator<T>::construct()` and `std::allocator<T>::destroy()`,
#    which were deprecated in C++17 and removed in C++20 (`libc++` gates them
#    strictly behind `#if _LIBCPP_STD_VER <= 17`).
build --per_file_copt=external/.*fastdds.*@-std=c++17
build --host_per_file_copt=external/.*fastdds.*@-std=c++17
#
# 2. @popf (POPF PDDL planner 0.0.20):
#    Reason: Legacy 2010 C++98/03 codebase (`src/VALfiles/`, `src/popf/`) that
#    heavily relies on `std::auto_ptr`, `std::unary_function`, `std::binary_function`,
#    `std::bind1st`, `std::bind2nd`, `std::ptr_fun`, and `std::mem_fun`, which
#    were removed from `<functional>`/`<memory>` in C++17/C++20.
build --per_file_copt=external/.*popf.*@-std=c++17
build --host_per_file_copt=external/.*popf.*@-std=c++17
#
# 3. @gz-sim (Gazebo Sim 10.5.0):
#    Reason: 31 system plugin headers (`src/systems/*/*.hh`) declare inline
#    `~Plugin() override = default;` while holding `std::unique_ptr<PluginPrivate>`
#    to an incomplete forward-declared PIMPL class. In C++23 (`P2273R3`),
#    `std::unique_ptr::~unique_ptr()` became `constexpr`, forcing eager template
#    instantiation of `std::default_delete<PluginPrivate>` at the class definition
#    point and failing `static_assert(sizeof(_Tp) >= 0)`.
build --per_file_copt=external/.*gz-sim.*@-std=c++20
build --host_per_file_copt=external/.*gz-sim.*@-std=c++20
#
# 4. @libtorch (PyTorch 2.14.1, bcr_staging):
#    Reason: upstream builds with CMAKE_CXX_STANDARD 20 and the staged module
#    reproduces that with LIBTORCH_COPTS = ["-std=gnu++20"] on every @libtorch
#    target (overlay/libtorch_config.bzl), which wins over --cxxopt above.
#    Consumers that only include torch headers (e.g. torch_conversions) still
#    compile as C++23 against the same libc++, so no ABI split.
# ==============================================================================

# ==============================================================================
# GPU / CUDA (opt-in: --config=cuda)
# ==============================================================================
# The default distribution build is CPU-only: @libtorch//:torch degrades to its
# CPU backend and the Linux-only cuda_buffer* packages are skipped as
# incompatible. --config=cuda compiles CUDA with the hermetic @llvm Clang (not
# nvcc) against the hash-pinned CUDA redistributables configured in
# MODULE.bazel (see tools/ci/setup_workspace.py:CUDA_REDIST_VERSION). No GPU or
# driver is needed to build; binaries dlopen libcuda.so.1 at run time.
build --repo_env=CUDA_COMPILER_USE_CC_TOOLCHAIN=true
build --@rules_cuda//cuda:compiler=clang
build --@rules_cuda//cuda:enable=False
build:cuda --@rules_cuda//cuda:enable=True
# The CUDA headers reject libc++ on x86 (crt/host_defines.h) unless this is
# defined; the whole stack is Clang + libc++, so there is no ABI mix.
build:cuda --@rules_cuda//cuda:copts=-D_ALLOW_UNSUPPORTED_LIBCPP
# Clang can't detect the CUDA version from the nvcc redist (no cuda.h there),
# so pin CUDA 12.8's PTX ISA (8.7). Update together with CUDA_REDIST_VERSION.
build:cuda --@rules_cuda//cuda:copts=--cuda-feature=+ptx87
build:cuda --@rules_cuda//cuda:copts=-Wno-unknown-cuda-version
# Hopper (sm_90) cubins plus sm_90 PTX for newer GPUs to JIT. Override
# --@rules_cuda//cuda:archs in user.bazelrc for your own GPU (e.g. sm_89), or
# list several (sm_80;sm_86;sm_89;sm_90) for a portable build.
build:cuda --@rules_cuda//cuda:archs=sm_90
build:cuda --@rules_cuda//cuda:copts=--no-cuda-include-ptx=all
build:cuda --@rules_cuda//cuda:copts=--cuda-include-ptx=sm_90
build:cuda --@rules_cuda//cuda:copts=-Xcuda-fatbinary
build:cuda --@rules_cuda//cuda:copts=--compress-all
# ==============================================================================

# rules_bison and rules_m4 ship a gnulib Windows configuration written for MSVC
# (#pragma include_alias, mode_t/pid_t/ssize_t/off_t macro overrides, and
# omitted C99 extern-inline instantiation units). When cross-compiling Linux
# targets (xkbcommon) from a Windows host, bison and m4 are compiled for the
# Windows exec platform with MinGW clang; pass the flags needed for gnulib's
# MSVC config to compile and link under MinGW clang.
build:windows --host_per_file_copt=external/rules_(bison|m4)[^/]*/.*@-fms-extensions,-D_MODE_T_,-D_PID_T_,-D_SSIZE_T_DEFINED,-D_GL_M4_SYS_TYPES_H,-D_GL_EXTERN_INLINE_STDHEADER_BUG
build:windows --per_file_copt=external/rules_(bison|m4)[^/]*/.*@-fms-extensions,-D_MODE_T_,-D_PID_T_,-D_SSIZE_T_DEFINED,-D_GL_M4_SYS_TYPES_H,-D_GL_EXTERN_INLINE_STDHEADER_BUG

# MinGW-w64's <math.h> hides POSIX math constants (M_PI, M_PI_2, M_SQRT2, ...)
# when __STRICT_ANSI__ is defined (as under -std=c++23) unless _USE_MATH_DEFINES
# is set. Expose them on Windows to match Linux and macOS headers.
build:windows --copt=-D_USE_MATH_DEFINES
build:windows --host_copt=-D_USE_MATH_DEFINES

# Spill compiler arguments to a @params response file on Windows hosts so
# targets with deep transitive include/define lists don't exceed
# CreateProcessW's 32767-character command-line limit.
build:windows --features=compiler_param_file
build:windows --host_features=compiler_param_file

# rosdistro links protobuf as a shared library (//cc:protobuf). On Windows,
# code that inlines protobuf's thread_local arena cache cannot reach it across
# a DLL boundary (no TLS auto-import); PROTOBUF_USE_DLLS switches the headers
# to the out-of-line accessors protobuf provides for DLL builds.
build:windows --copt=-DPROTOBUF_USE_DLLS
build:windows --host_copt=-DPROTOBUF_USE_DLLS

# Disable Clang module-map layering_check and parse_headers on Windows, where
# MinGW system headers and Windows platform shims trigger private header
# diagnostics.
build:windows --features=-layering_check
build:windows --features=-parse_headers
build:windows --host_features=-layering_check
build:windows --host_features=-parse_headers

# boost.context picks its fcontext assembly flavour with a flag that defaults
# to MSVC's MASM (.asm). Our Windows toolchain is clang targeting MinGW, which
# assembles the GAS (.S) variants instead.
build:windows --@@boost.context+//:win-compile=win-mingw

# protobuf's editions/internal_defaults_escape.cc pulls in its own
# io::win32::setmode with a using-declaration, which collides with the
# old-style ::setmode that MinGW's <io.h> declares. NO_OLDNAMES hides MinGW's
# non-underscored aliases for that one file (it only needs _O_BINARY).
build:windows --per_file_copt=external/protobuf[^/]*/editions/internal_defaults_escape[.]cc@-DNO_OLDNAMES
build:windows --host_per_file_copt=external/protobuf[^/]*/editions/internal_defaults_escape[.]cc@-DNO_OLDNAMES

# ld64's two-level namespace requires every undefined symbol in a .dylib to
# be resolvable among the libraries passed directly to its link command.
# Our rosidl-generated cc_shared_library targets commonly need symbols from
# libraries that are several dynamic_deps hops away, which the ELF loader on
# Linux resolves transitively at process load time with no issue. On Darwin
# we fall back to flat-namespace symbol lookup at load time instead.
build:macos --linkopt=-Wl,-undefined,dynamic_lookup
build:macos --host_linkopt=-Wl,-undefined,dynamic_lookup

# Native Linux builds target glibc 2.34 on the host's CPU (see
# platforms/BUILD.bazel). An unpinned Linux build carries
# `libc:unconstrained`, which the @llvm toolchain maps to its 2.28 floor --
# too old for the from-source Qt modules. macOS needs no pin; Windows is
# pinned below.
build:linux --platforms=//platforms:linux
# Tests run on the first execution platform matching *all* of the target
# platform's constraints (@bazel_tools//tools/test:default_test_toolchain_type).
# The auto-detected host platform doesn't carry the libc:gnu.2.34 pin, so
# without this every test fails with "No matching toolchain found".
build:linux --extra_execution_platforms=//platforms:linux

# Windows builds pin the MinGW ABI flavour (see platforms/BUILD.bazel) so that
# Rust toolchains resolve; tests need a matching execution platform too.
build:windows --platforms=//platforms:windows
build:windows --extra_execution_platforms=//platforms:windows

# Our hermetic macOS toolchain passes clang's SDK header search path via
# "-isysroot <execroot-relative path>" (see the `llvm` module's
# toolchain/args/macos:macos_sdk_sysroot, which needs -isysroot specifically
# so Clang's Darwin driver resolves framework headers -- it checks -isysroot
# before --sysroot). That relative path only resolves when the compiler's
# current directory is the exec root. Cargo build scripts run with their
# current directory changed to CARGO_MANIFEST_DIR instead, so any cc-rs
# invocation that inherits these flags (e.g. the `ring` crate's build script,
# used by zenoh's TLS transport) fails with "file not found" for SDK headers
# like TargetConditionals.h. rules_rust/rules_rs have a purpose-built escape
# hatch for exactly this: symlink the exec root's top-level entries into
# CARGO_MANIFEST_DIR so exec-root-relative paths keep resolving.
build:macos --@@rules_rs++rules_rust+rules_rust//cargo/settings:experimental_symlink_execroot=true

# The Apple SDK framework directories contain module.modulemap files that
# activate Clang's implicit module system once a Frameworks directory is in
# scope (as it now implicitly is, via --sysroot). Libraries like abseil-cpp
# include CoreFoundation headers without declaring a module dependency, which
# the module system rejects. -fno-implicit-module-maps is a clang driver flag
# (not a cc1 flag); pass it directly without -Xclang.
build:macos --copt=-fno-implicit-module-maps
build:macos --host_copt=-fno-implicit-module-maps

# Apple SDK framework headers use the CF_ENUM() macro, which expands to a forward
# enum declaration inside a typedef -- a Clang extension that Clang supports but
# warns about starting with Clang 22 (-Welaborated-enum-base). Suppress it so
# CoreFoundation/CFBase.h and friends compile cleanly with the hermetic toolchain.
build:macos --copt=-Wno-elaborated-enum-base
build:macos --host_copt=-Wno-elaborated-enum-base

# Pin the action environment that --incompatible_strict_action_env produces.
# Bazel 10 changed its defaults (LC_CTYPE=C.UTF-8 on all OSes, plus
# PATH=/bin:/usr/bin:/sbin:/usr/sbin vs. /bin:/usr/bin:/usr/local/bin on Unix
# in Bazel 9). The environment is part of every action's cache key, so without
# this pin the 9.x and last_rc CI jobs cannot share a disk cache. Exec-config
# (tool) actions take --host_action_env, so pin both.
common --action_env=LC_CTYPE=C.UTF-8
common --host_action_env=LC_CTYPE=C.UTF-8
common:linux --action_env=PATH=/bin:/usr/bin:/usr/local/bin
common:linux --host_action_env=PATH=/bin:/usr/bin:/usr/local/bin
common:macos --action_env=PATH=/bin:/usr/bin:/usr/local/bin
common:macos --host_action_env=PATH=/bin:/usr/bin:/usr/local/bin

# Schedule local actions by the runner's actual resources instead of a fixed
# job count: let Bazel use every core, but cap the memory it hands out to
# concurrent actions at half of RAM. The other half is for the Bazel server
# itself, whose JVM heap the CI workflows pin explicitly (-Xmx via
# setup-bazel's bazelrc input, per runner OS).
build:ci --local_resources=memory=HOST_RAM*.5
build:ci --local_resources=cpu=HOST_CPUS

## TEST OPTIONS

# This restricts our test sandboxes from accessing the network, which is
# important if you want to prevent destructive interference between tests.
test --sandbox_default_allow_network=false

# Every test's nodes run on this host, so restrict DDS discovery to localhost.
# Both rmw_fastrtps_cpp and rmw_cyclonedds_cpp implement this by disabling
# multicast and using unicast peer discovery against 127.0.0.1 (rmw_zenoh_cpp
# ignores it). That is what makes inter-process tests work where multicast is
# unavailable: inside darwin-sandbox (which only permits localhost traffic),
# on macOS CI VMs, and on hosts where CycloneDDS would otherwise pick en0 over
# lo0. On Linux, linux-sandbox already isolates loopback, so this is harmless
# there and additionally keeps test traffic off the LAN.
test:linux --test_env=ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST
test:macos --test_env=ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST
# On Windows that unicast localhost discovery loses peers once a few processes
# share the host (each DDS participant's localhost port can be bound more than
# once there), so inter-process tests miss each other under rmw_cyclonedds_cpp
# and rmw_connextdds. Windows has no test sandbox, so use multicast discovery
# on the host's subnet instead; run_test_isolated's per-test ROS_DOMAIN_ID
# still keeps concurrent tests apart.
test:windows --test_env=ROS_AUTOMATIC_DISCOVERY_RANGE=SUBNET

# Give every test its own ROS_DOMAIN_ID. Tests run concurrently (as many as
# the resource budget allows) in the platform's default sandbox, and
# darwin-sandbox (macOS) and processwrapper-sandbox (Linux without user
# namespaces, e.g. the GitHub runners and most containers) share the host
# loopback, so without this concurrently running tests would discover each
# other's nodes. Under linux-sandbox each test already has a private loopback
# and the wrapper is harmless. A ROS_DOMAIN_ID set by the test itself wins.
test:linux --run_under=@rosdistro//python:run_test_isolated
test:macos --run_under=@rosdistro//python:run_test_isolated
# Bazel's Windows test runner (tw.exe) can only start a --run_under label's
# executable if it is part of the test's own runfiles, which it never is, so
# on Windows the wrapper is passed as an absolute command instead (written by
# tools/ci/setup_workspace.py on Windows hosts; see windows_run_under()).
{windows_run_under}

# Don't allow a flaky test to fail the entire run.
test:ci --flaky_test_attempts=3

## STATIC compilation

# Link every binary and test statically. On Windows, the MinGW toolchain also
# compiles __declspec(dllimport) away when --dynamic_mode=off, since lld won't
# satisfy a dllimport reference (__imp_<symbol>) from a static archive.
build:static --dynamic_mode=off

build:portable --@rosdistro//:rmw=rmw_cyclonedds_cpp
build:portable -c opt
build:portable --config=static
build:portable --strip=always
build:portable --copt=-Oz
build:portable --copt=-ffunction-sections
build:portable --copt=-fdata-sections
build:portable --copt=-fno-asynchronous-unwind-tables
build:portable --features=no_gdb_index
build:portable --features=thin_lto
build:portable --per_file_copt=\\.pb\\.cc$@-O3

## SANITIZER OPTIONS

# Address sanitizer
common:asan --strip=never
common:asan --@llvm//config:asan
common:asan --copt -O0
common:asan --copt -g
common:asan --copt -fno-omit-frame-pointer
test:asan --test_tag_filters=-noasan

# Memory sanitizer
common:msan --strip=never
common:msan --@llvm//config:msan
common:msan --copt -O0
common:msan --copt -g
common:msan --copt -fno-omit-frame-pointer
test:msan --test_tag_filters=-nomsan

# Thread sanitizer
common:tsan --strip=never
common:tsan --@llvm//config:tsan
common:tsan --copt -O0
common:tsan --copt -g
common:tsan --copt -fno-omit-frame-pointer
test:tsan --test_tag_filters=-notsan

# Undefined Behavior sanitizer
common:ubsan --strip=never
common:ubsan --@llvm//config:ubsan
common:ubsan --copt -O0
common:ubsan --copt -g
common:ubsan --copt -fno-omit-frame-pointer
test:ubsan --test_tag_filters=-noubsan

# Real-time sanitizer
common:rtsan --strip=never
common:rtsan --@llvm//config:rtsan
common:rtsan --copt -O0
common:rtsan --copt -g
common:rtsan --copt -fno-omit-frame-pointer
test:rtsan --test_tag_filters=-nortsan

# Fuzzing
common:fuzztest --config=asan
common:fuzztest --config=ubsan
common:fuzztest --dynamic_mode=off
common:fuzztest --copt=-fsanitize-coverage=inline-8bit-counters,trace-cmp,pc-table
common:fuzztest --@llvm//config:sanitizer_strip_foreign_source_paths
test:fuzztest --test_tag_filters=-nofuzztest
"""


def windows_run_under(python: str, script: str) -> str:
    """The .bazelrc line running tests under run_test_isolated on Windows.

    tw.exe resolves a relative --run_under executable through the test's
    runfiles, which never contain the --run_under target, so on Windows the
    wrapper has to be given as an absolute interpreter + script command (a
    command containing '/' runs without a shell). The whole flag is quoted so
    the .bazelrc parser keeps it as one argument; Bazel then shell-tokenizes
    the value into the command and its options.

    The interpreter runs with -E (ignore PYTHON* environment variables): the
    wrapper inherits the test's environment, and a test that sets e.g.
    PYTHONHOME for an interpreter it embeds would otherwise point this
    (differently versioned) interpreter at the wrong standard library. The
    test itself still receives the variables unchanged.
    """
    python = python.replace("\\", "/")
    script = script.replace("\\", "/")
    return f"test:windows \"--run_under='{python}' -E '{script}'\""


def render_bazelrc(
    distro: str,
    variants: str,
    tmpdir: str,
    remote_cache_write: bool = False,
    workspace_dir: str = "/path/to/workspace",
    windows_run_under: str = "",
) -> str:
    """
    Fill in BAZELRC_TEMPLATE. remote_cache_write gates the two flags that
    require GCP credentials (--remote_upload_local_results=true and
    --google_default_credentials) -- see --remote-cache-write's help text.
    workspace_dir is the absolute path of the generated workspace, where
    RTI_QOS_PROFILES_FILE is written. windows_run_under is the line produced
    by windows_run_under() (empty when not generating on a Windows host).
    """
    cache_write_config = (
        "common:ci --remote_upload_local_results=true\n"
        "common:ci --google_default_credentials"
    ) if remote_cache_write else ""
    return BAZELRC_TEMPLATE.format(
        distro=distro,
        variants=variants,
        tmpdir=tmpdir,
        cache_write_config=cache_write_config,
        rti_qos_profiles=f"{workspace_dir}/{RTI_QOS_PROFILES_FILE}",
        windows_run_under=windows_run_under,
    )


# RTI Connext DDS QoS profile file written to <workspace>/ and pointed to by
# NDDS_QOS_PROFILES on macOS in .bazelrc (see BAZELRC_TEMPLATE).
RTI_QOS_PROFILES_FILE = "rti_connext_dds_qos_profiles.xml"

RTI_QOS_PROFILES_XML = """<?xml version="1.0"?>
<!--
  Copyright 2026 Open Source Robotics Foundation, Inc.

  Licensed under the Apache License, Version 2.0 (the "License");
  you may not use this file except in compliance with the License.
  You may obtain a copy of the License at

      http://www.apache.org/licenses/LICENSE-2.0

  Unless required by applicable law or agreed to in writing, software
  distributed under the License is distributed on an "AS IS" BASIS,
  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
  See the License for the specific language governing permissions and
  limitations under the License.

  Default QoS for rmw_connextdds on macOS, loaded via NDDS_QOS_PROFILES (set
  in .bazelrc). macOS allows only a handful of SysV shared memory segments
  system-wide (kern.sysv.shmmni=32), which the SHMEM transport exhausts once a
  few participants run at once, so only the UDPv4 transport is enabled.
-->
<dds xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
  <qos_library name="rcr">
    <qos_profile name="udpv4_only" base_name="BuiltinQosLib::Generic.Common" is_default_qos="true">
      <domain_participant_qos>
        <transport_builtin>
          <mask>UDPv4</mask>
        </transport_builtin>
      </domain_participant_qos>
    </qos_profile>
  </qos_library>
</dds>
"""


def render_rti_qos_profiles() -> str:
    """Content for <workspace>/RTI_QOS_PROFILES_FILE (UDPv4-only Connext QoS)."""
    return RTI_QOS_PROFILES_XML


def get_copyright_header() -> str:
    return """# Copyright 2026 Open Source Robotics Foundation, Inc.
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

# Directory (and package) of the generated workspace holding PLATFORMS_BUILD.
WORKSPACE_PLATFORMS_DIR = "platforms"

PLATFORMS_BUILD = """# Native Linux platform.
#
# Inherits the auto-detected OS/CPU from @platforms//host (so one target covers
# both amd64 and arm64) and pins the glibc version. Without this, an unpinned
# Linux build carries `libc:unconstrained`, which the @llvm toolchain maps to
# its 2.28 floor, and the from-source Qt modules need newer glibc symbols.
# Selected via `build:linux --platforms=//platforms:linux` in .bazelrc
# (auto-applied on Linux by --enable_platform_specific_config); it is
# equivalent to @llvm//platforms:linux_<host-arch>_gnu.2.34.
#
# macOS needs no counterpart: all other @llvm constraint settings have
# defaults, so @platforms//host already resolves correctly there.

platform(
    name = "linux",
    constraint_values = [
        "@llvm//constraints/libc:gnu.2.34",
    ],
    parents = ["@platforms//host"],
    visibility = ["//visibility:public"],
)

# Native Windows platform.
#
# The @llvm Windows toolchain is MinGW (GNU driver, MinGW-w64 headers, UCRT),
# but an unpinned Windows build carries `windows/abi:unconstrained`, which no
# Rust toolchain matches (rules_rs keys its Windows toolchains on the ABI).
# State the LLVM-flavoured MinGW ABI explicitly so Rust code (zenoh-c, ...)
# builds for x86_64-pc-windows-gnullvm against the same CRT as the C++ code.
# Selected via `build:windows --platforms=//platforms:windows` in .bazelrc.

platform(
    name = "windows",
    constraint_values = [
        "@llvm//constraints/windows/abi:gnullvm",
    ],
    parents = ["@platforms//host"],
    visibility = ["//visibility:public"],
)
"""


# Where //tools/ci:mirror_sources uploads module source tarballs, laid out as
# <mirror>/<host>/<path> (the remote cache bucket's CAS can't serve them: it
# is a plain HTTP cache, and Bazel only fetches repository downloads from a
# cache through the gRPC Remote Asset API).
SOURCE_MIRROR_GCS_URL = "gs://intrinsic-opensource-buildcache/mirror"
SOURCE_MIRROR_HTTP_PREFIX = "storage.googleapis.com/intrinsic-opensource-buildcache/mirror"

# Small upstream hosts whose tarballs are mirrored, and which downloader.cfg
# redirects to the mirror *before* the origin. Together with
# SOURCE_MIRROR_FALLBACK_HOSTS this is every host a module's source.json
# points at (in modules/, bcr_staging/ and the BCR modules the distribution
# resolves to). It is an explicit list rather than a catch-all so that
# registry lookups and downloads from hosts no source.json uses (PyPI, ...)
# don't pay for a 404 from the mirror first. //tools/ci:mirror_sources warns
# about any host it sees that is missing from both lists.
SOURCE_MIRROR_HOSTS = (
    "archive.mesa3d.org",
    "bitbucket.org",
    "cairographics.org",
    "code.ffmpeg.org",
    "dbus.freedesktop.org",
    "download-mirror.savannah.gnu.org",
    "download.gnome.org",
    "download.osgeo.org",
    "download.qt.io",
    "downloads.sourceforge.net",
    "ffmpeg.org",
    "ftp.gnu.org",
    "gitlab.com",
    "gitlab.freedesktop.org",
    "gmplib.org",
    "lttng.org",
    "mirrors.mit.edu",
    "netcologne.dl.sourceforge.net",
    "sqlite.org",
    "www.alsa-project.org",
    "www.cairographics.org",
    "www.efficios.com",
    "www.freedesktop.org",
    "www.intra2net.com",
    "www.kernel.org",
    "www.lua.org",
    "www.phidgets.com",
    "www.tcpdump.org",
    "www.vtk.org",
    "www.x.org",
    "xcb.freedesktop.org",
)

# Hosts whose tarballs are mirrored too, but which downloader.cfg only
# redirects to the mirror *after* the origin has failed -- see
# GITHUB_FALLBACK_NOTE for why GitHub gets the opposite order.
SOURCE_MIRROR_FALLBACK_HOSTS = (
    "github.com",
)

# Every host //tools/ci:mirror_sources uploads tarballs for.
SOURCE_MIRROR_ALL_HOSTS = SOURCE_MIRROR_HOSTS + SOURCE_MIRROR_FALLBACK_HOSTS

GITHUB_FALLBACK_NOTE = """\
# GitHub is the other way around: origin first, mirror only as a fallback.
#
# Nearly every module's source comes from github.com, and it is almost always
# up, so sending it to the mirror first would move most of our download
# traffic onto the bucket for no benefit. It would also make every GitHub
# download that is never mirrored (those made by module extensions, e.g.
# toolchains) pay for a 404 from the mirror first. What we need the mirror for
# is GitHub's occasional 502/504, which Bazel does not retry; it moves
# straight on to the next URL, i.e. the mirror.
#
# The small hosts above stay mirror-first because they fail slowly (a refused
# connection costs about 13s per tarball before Bazel moves on, a hang much
# longer) and are few enough that serving them from the bucket costs little.
"""


def render_downloader_rewrites() -> str:
    """
    The --downloader_config rewrite rules for the source mirror, in two
    blocks: SOURCE_MIRROR_HOSTS (mirror first, then origin), then
    SOURCE_MIRROR_FALLBACK_HOSTS (origin first, then mirror) under a note
    explaining the difference.

    Bazel tries the result of every matching rewrite in file order, and drops
    the original URL once any rewrite matches, so each host needs both a
    mirror rule and an identity rule; their order decides which is tried
    first.
    """
    def rules(host: str, mirror_first: bool) -> List[str]:
        # Anchored, so that e.g. ffmpeg.org's rules can't also match
        # code.ffmpeg.org.
        pattern = "^" + host.replace(".", r"\.") + "/(.*)$"
        mirror = f"rewrite {pattern} {SOURCE_MIRROR_HTTP_PREFIX}/{host}/$1"
        origin = f"rewrite {pattern} {host}/$1"
        return [mirror, origin] if mirror_first else [origin, mirror]

    lines = []
    for host in SOURCE_MIRROR_HOSTS:
        lines += rules(host, mirror_first=True)
    lines.append("")
    lines += GITHUB_FALLBACK_NOTE.splitlines()
    for host in SOURCE_MIRROR_FALLBACK_HOSTS:
        lines += rules(host, mirror_first=False)
    return "\n".join(lines) + "\n"


def render_downloader_config() -> str:
    return (
        "# Bazel downloader config (--downloader_config), generated by\n"
        "# //tools/ci:setup_workspace.\n"
        "#\n"
        "# Source tarballs hosted on small upstream servers are fetched from a\n"
        "# mirror in the remote cache's bucket first (populated from CI by\n"
        "# //tools/ci:mirror_sources), then from the origin.\n"
        + render_downloader_rewrites()
    )


def render_platforms_build_file() -> str:
    """BUILD.bazel content for <workspace>/platforms/ (pinned Linux/Windows)."""
    return get_copyright_header() + "\n" + PLATFORMS_BUILD


# Internal tooling and runtime directories under <workspace>/ that are not
# Bazel packages (snapshots/manifests from vendor_modules, create_patch, and
# rebase_module, plus ROS_HOME). Listing them in .bazelignore keeps `bazel
# query //...` and IDE Bazel extensions from trying to parse BUILD.bazel files
# inside vendored/upstream snapshots as main-workspace packages.
BAZELIGNORE_DIRS = (
    ".package_manifest",
    ".pristine_upstream",
    ".rebase_conflicts",
    ".ros",
    ".vendor_manifest",
    ".vendor_snapshot",
)


def render_bazelignore() -> str:
    """Content for <workspace>/.bazelignore."""
    return "\n".join(BAZELIGNORE_DIRS) + "\n"


def render_underlay_build_file(variant_names: List[str]) -> str:
    """BUILD.bazel content declaring one `ament_underlay` tarball per variant.

    `bazel build //:desktop_full` (etc.) produces `<variant>.tar.gz`: an
    isolated-layout ROS underlay containing `<pkg>/{bin,lib,include,share}` for
    every package reachable from the variant's `:ament_package`.
    """
    lines = [
        'load("@rosdistro//ament:defs.bzl", "ament_underlay")',
        "",
        'package(default_visibility = ["//visibility:public"])',
        "",
    ]
    underlays = sorted(
        ("ros" if name == "all" else name, VARIANTS.get(name, name))
        for name in variant_names
    )
    for target_name, package in underlays:
        lines += [
            "ament_underlay(",
            f'    name = "{target_name}",',
            f'    deps = ["@{package}//:ament_package"],',
            ")",
            "",
        ]
    return "\n".join(lines)


def calculate_packages_for_variant(
    module_dir: Path,
    start_name: str,
    start_version: str,
    overrides: Dict[str, str] | None = None,
    allowed_packages: set | None = None,
) -> List[str]:
    """
    Performs a BFS traversal starting from the given module name and version to collect
    all transitive dependencies. If `overrides` is provided, uses the overridden
    version of any package in the traversal rather than the older version
    pinned in a parent's MODULE.bazel. If `allowed_packages` is provided,
    skips any dependency not in that set (e.g. a package removed from the
    distro that an un-updated downstream package still references).
    """
    overrides = overrides or {}
    effective_start_version = overrides.get(start_name, start_version)
    visited = set()
    queue = [(start_name, module_dir / start_name / effective_start_version / 'MODULE.bazel')]
    while queue:
        current_name, current_file = queue.pop(0)
        if current_name in visited:
            continue
        visited.add(current_name)
        if not current_file.exists():
            continue
        with open(current_file, "r") as f:
            content = f.read()
            deps = re.findall(
                r'bazel_dep\(name\s*=\s*"([^"]+)"\s*,\s*version\s*=\s*"([^"]+)"\)',
                content,
            )
            for next_name, next_version in deps:
                if allowed_packages is not None and next_name not in allowed_packages:
                    continue
                effective_next_version = overrides.get(next_name, next_version)
                next_file = module_dir / next_name / effective_next_version / 'MODULE.bazel'
                if next_file.exists():
                    if next_name not in visited:
                        queue.append((next_name, next_file))
    visited.discard("ros")
    visited.discard("rosdistro")
    return sorted(list(visited))

def main():
    parser = argparse.ArgumentParser(
        description="Setup a Bazel workspace for testing ROS distributions in CI."
    )
    parser.add_argument(
        "--release",
        required=True,
        help="Bazel 'ros' module release version, e.g. lyrical.2026-06-08.rcr.1",
    )
    parser.add_argument(
        "--workspace-dir",
        type=Path,
        default=Path("workspace"),
        help="Directory to create the workspace in",
    )
    parser.add_argument(
        "--tmpdir",
        default="",
        help="Directory to pin TMPDIR to for build/test/run actions, e.g. "
             "$RUNNER_TEMP. Falls back to $TMPDIR, then /tmp, if not given.",
    )
    parser.add_argument(
        "--remote-cache-write",
        action="store_true",
        help="Enable writing to the shared remote build cache under "
             "--config ci (requires GCP credentials for the "
             "intrinsic-opensource-buildcache bucket, e.g. via "
             "google-github-actions/auth in the upstream repo's own CI). "
             "Leave this off anywhere else -- forks don't have those "
             "credentials, and attempting to write without them fails the "
             "build rather than just skipping the write. The default "
             "(non-ci) config already gives every caller anonymous "
             "read-only access to the cache, so this only affects writes.",
    )
    args = parser.parse_args()

    tmpdir = args.tmpdir or os.environ.get("TMPDIR")
    if not tmpdir:
        # Windows has no /tmp; use the user's temp dir.
        tmpdir = tempfile.gettempdir() if os.name == "nt" else "/tmp"
    # Forward slashes, so the value survives .bazelrc tokenization: the
    # parser treats backslashes as escapes, turning e.g. $RUNNER_TEMP's
    # D:\a\_temp into D:a_temp.
    tmpdir = tmpdir.replace("\\", "/")

    # Locate directories
    workspace_root = Path(
        os.environ.get("BUILD_WORKSPACE_DIRECTORY", ".")
    ).resolve()
    modules_dir = workspace_root / "modules"
    ros_module_dir = modules_dir / "ros" / args.release

    if not ros_module_dir.exists():
        print(f"Error: ROS release module path {ros_module_dir} does not exist.", file=sys.stderr)
        sys.exit(1)

    # Scan release for dependencies
    print(f"Scanning ROS release '{args.release}' for packages...")
    packages = scan_module_for_dependencies(
        ros_module_dir / "MODULE.bazel", modules_dir
    )
    # Add ros and rosdistro to match the behavior of workspace_setup.py
    packages.setdefault("ros", args.release)
    packages.setdefault("rosdistro", args.release)
    print(f"Found {len(packages)} RCR packages in release.")

    # Some packages may already have a newer patch published (e.g. a
    # developer's create_patch PR merged since this release was cut) than
    # what this release pins. Override those to the latest available
    # version so this workspace is never stale -- this is what keeps
    # concurrent per-package patches from colliding on the same next
    # version number (see docs/source/design_choices.rst).
    override_candidates = {k: v for k, v in packages.items() if k not in ("ros")}
    overrides = find_packages_with_newer_versions(override_candidates, modules_dir)
    for name, latest_version in sorted(overrides.items()):
        print(
            f"OVERRIDE: {name} pinned at {packages[name]} by release "
            f"{args.release}, but a newer patch {latest_version} already "
            f"exists -- overriding workspace to use it."
        )
    if overrides:
        print(f"Overrode {len(overrides)} package(s) to newer available patches.")

    # Detect variants
    allowed_packages = set(packages.keys())
    variants: Dict[str, List[str]] = {}
    for variant_name, variant_package in VARIANTS.items():
        if variant_package not in packages:
            print(f"Warning: Variant package {variant_package} not found in release.")
            continue
        variants[variant_name] = calculate_packages_for_variant(
            modules_dir,
            variant_package,
            packages[variant_package],
            overrides=overrides,
            allowed_packages=allowed_packages,
        )
        print(f"  {variant_name}: {len(variants[variant_name])} packages")

    # Create workspace directory
    target_workspace = (workspace_root / args.workspace_dir).resolve()
    target_workspace.mkdir(parents=True, exist_ok=True)
    print(f"Creating workspace at {target_workspace}...")

    # Write BUILD.bazel
    with open(target_workspace / "BUILD.bazel", "w") as f:
        f.write(get_copyright_header())
        f.write(render_underlay_build_file(sorted(variants.keys())))

    # Write platforms/ (glibc-pinned Linux platform, see PLATFORMS_BUILD).
    platforms_dir = target_workspace / WORKSPACE_PLATFORMS_DIR
    platforms_dir.mkdir(parents=True, exist_ok=True)
    with open(platforms_dir / "BUILD.bazel", "w") as f:
        f.write(render_platforms_build_file())

    # Write ros-<variant>.txt files
    for variant_name, variant_packages in variants.items():
        with open(target_workspace / f"ros-{variant_name}.txt", "w") as f:
            f.write("\n".join([f"@{p}//..." for p in variant_packages]))

    # Write MODULE.bazel
    with open(target_workspace / "MODULE.bazel", "w") as f:
        f.write(get_copyright_header())
        f.write("""module(
    name = "rcr-workspace",
)

# BCR deps

bazel_dep(name = "llvm", version = "0.8.25.rcr.1")
bazel_dep(name = "platforms", version = "1.1.0")
bazel_dep(name = "protobuf", version = "36.2")
bazel_dep(name = "rules_cc", version = "0.2.26.rcr.1")
bazel_dep(name = "rules_cuda", version = "0.3.0.rcr.0")
bazel_dep(name = "rules_go", version = "0.60.0")
bazel_dep(name = "rules_python", version = "2.4.5.rcr.0")
bazel_dep(name = "rules_rs", version = "0.1.0.rcr.0")
bazel_dep(name = "rules_shell", version = "0.8.0")

# Patched third-party modules (zlib_shared, LINKABLE_MORE_THAN_ONCE tags, the
# hermetic LLVM fixes, Windows/MinGW and macOS fixes, ...) are staged under
# bcr_staging/modules/ and pinned by rosdistro's MODULE.bazel, so every
# consumer -- not just this generated root -- picks them up. Do not add
# single_version_override patches here: they only apply to the root module.

## QT DEPS (from source, see tools/ci/setup_workspace.py:QT_MODULES)

""")
        f.write(render_qt_deps())
        f.write("""
## RCR deps

""")
        f.write(f'bazel_dep(name = "ros", version = "{args.release}")\n\n')
        for name in sorted(packages.keys()):
            if name != "ros":
                f.write(f'bazel_dep(name = "{name}", version = "{packages[name]}")\n')

        if overrides:
            f.write("\n## OVERRIDES (packages with newer patches than the pinned release)\n\n")
            for name in sorted(overrides.keys()):
                f.write(
                    f'single_version_override(module_name = "{name}", '
                    f'version = "{overrides[name]}")\n'
                )

        f.write("""
## BOOTSTRAP

# Register our hermetic compiler (clang)
register_toolchains("@llvm//toolchain:all")

# Extend the hermetic macOS SDK sysroot (@llvm//extensions:osx.bzl) with the
# frameworks our dependencies needed on OSX.
# WebKit and JavaScriptCore (QtWebView's macOS plugin) are symlinks into
# System/Cryptexes/OS in the macOS 26 SDK; the staged llvm module's
# osx_cryptex_frameworks.patch (bcr_staging/modules/llvm/*/patches/)
# extracts the link targets too, so they resolve (the darwin sandbox rejects
# dangling links whenever macOS is the execution platform).
osx = use_extension("@llvm//extensions:osx.bzl", "osx")
osx.frameworks(
    names = [
        "AVFAudio",
        "AVFoundation",
        "AVRouting",
        "Accelerate",
        "AppKit",
        "ApplicationServices",
        "AudioToolbox",
        "AudioUnit",
        "CFNetwork",
        "Carbon",
        "CloudKit",
        "Cocoa",
        "ColorSync",
        "CoreAudio",
        "CoreAudioTypes",
        "CoreBluetooth",
        "CoreData",
        "CoreFoundation",
        "CoreGraphics",
        "CoreHaptics",
        "CoreImage",
        "CoreLocation",
        "CoreMIDI",
        "CoreMedia",
        "CoreServices",
        "CoreText",
        "CoreVideo",
        "DiskArbitration",
        "FontServices",
        "ForceFeedback",
        "Foundation",
        "GameController",
        "IOBluetooth",
        "IOKit",
        "IOSurface",
        "JavaScriptCore",
        "ImageIO",
        "Kernel",
        "MediaToolbox",
        "Metal",
        "MetalKit",
        "ModelIO",
        "Network",
        "OSLog",
        "OpenGL",
        "PCSC",
        "PrintCore",
        "QuartzCore",
        "Security",
        "Symbols",
        "SystemConfiguration",
        "UniformTypeIdentifiers",
        "VideoToolbox",
        "WebKit",
        "_LocationEssentials",
    ],
)

# QtPrintSupport on macOS (qcocoaprintdevice.mm) uses the CUPS PPD API and
# links -lcups; libcups.tbd is not in the default minimal sysroot.
osx.libraries(names = ["libcups"])

# Python configuration

PYTHON_VERSIONS = ["3.11", "3.12", "3.13", "3.14"]
DEFAULT_PYTHON_VERSION = "3.12"

python = use_extension("@rules_python//python/extensions:python.bzl", "python")
[
    python.toolchain(
        is_default = v == DEFAULT_PYTHON_VERSION,
        python_version = v,
    )
    for v in PYTHON_VERSIONS
]

uv = use_extension("@rules_python//python/uv:uv.bzl", "uv")
uv.configure(version = "0.9.7")

# C++ configuration

llvm = use_extension("@llvm//extensions:llvm.bzl", "llvm")
""")
        f.write(
            "# Pin the LLVM release used for libc++/compiler-rt sources (see\n"
            "# tools/ci/setup_workspace.py:LLVM_VERSION for why this is held back).\n"
            f'llvm.version(llvm_version = "{LLVM_VERSION}")\n'
        )
        f.write("""
# Backends built into the from-source `@llvm-project` overlay (libclang for
# qttools' lupdate/qdoc). The prebuilt cross-compiler always has every
# backend, so this does not limit which `--platforms` we can target.
llvm.configure(
    targets = [
        "AArch64",
        "X86",
    ],
)
use_repo(llvm, "llvm-project")

""")
        f.write(render_cuda_toolkit())
        f.write("""
# Rust configuration

rs_toolchains = use_extension("@rules_rs//rs/toolchains:module_extension.bzl", "toolchains")
rs_toolchains.toolchain(
    edition = "2021",
    version = "1.93.0",
)
use_repo(rs_toolchains, "default_rust_toolchains")

register_toolchains(
    "@default_rust_toolchains//...",
)
""")

    # Write .bazelrc
    distro = args.release.split(".")[0]
    variants = "\n".join(
        f"common:{variant_name} --target_pattern_file=ros-{variant_name}.txt"
        for variant_name in VARIANTS
    )
    run_under_windows = ""
    if os.name == "nt":
        # The interpreter running this script (the hermetic rules_python one;
        # _base_executable sees through a venv) and rosdistro's wrapper from
        # the rosdistro version this workspace resolves.
        rosdistro_version = overrides.get("rosdistro", packages.get("rosdistro"))
        run_under_windows = windows_run_under(
            getattr(sys, "_base_executable", sys.executable),
            str(modules_dir / "rosdistro" / rosdistro_version / "overlay" / "python" / "run_test_isolated.py"),
        )
        # Runfiles trees (common:windows --enable_runfiles) are file copies
        # unless Bazel may create symlinks, and copies are not refreshed when
        # only a file's content changes. Use real symlinks (needs Developer
        # Mode or an elevated shell, as on CI runners).
        run_under_windows = "startup --windows_enable_symlinks\n" + run_under_windows
    with open(target_workspace / ".bazelrc", "w") as f:
        f.write(
            render_bazelrc(
                distro,
                variants,
                tmpdir,
                args.remote_cache_write,
                workspace_dir=str(target_workspace),
                windows_run_under=run_under_windows,
            )
        )

    # Write downloader.cfg (referenced by .bazelrc's --downloader_config)
    with open(target_workspace / "downloader.cfg", "w") as f:
        f.write(render_downloader_config())

    # Write the RTI Connext DDS QoS profiles that .bazelrc uses on macOS
    with open(target_workspace / RTI_QOS_PROFILES_FILE, "w") as f:
        f.write(render_rti_qos_profiles())

    # Write .bazelignore
    with open(target_workspace / ".bazelignore", "w") as f:
        f.write(render_bazelignore())

    print("Workspace setup complete.")

if __name__ == "__main__":
    main()
