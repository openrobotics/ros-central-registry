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

"""Fetches the prebuilt foxglove-sdk C++ dist consumed by foxglove_bridge.

Upstream's CMakeLists.txt pulls this same release zip via FetchContent and
compiles its C++ wrapper sources (foxglove-sdkConfig.cmake's
foxglove_sdk_add_cpp_library()) against the prebuilt Rust/C libfoxglove.{a,so}.
This mirrors only the (SHARED wrapper, REMOTE_ACCESS=OFF) combination that
foxglove_bridge actually uses: the wrapper statically bundles libfoxglove.a
(the non-remote-access static lib), so consumers link one shared library and
never see the Rust static lib on their own link line.
"""

_VERSION = "0.32.0"

_ARCH_MAP = {
    "amd64": "x86_64",
    "x86_64": "x86_64",
    "arm64": "aarch64",
    "aarch64": "aarch64",
}

# Mirrors the two platforms upstream's CMakeLists.txt itself supports (it hard
# errors on anything else).
_PLATFORMS = {
    ("linux", "x86_64"): struct(
        triple = "x86_64-unknown-linux-gnu",
        sha256 = "a2ab8ad8268bb08c236b35e17352fc2fef2c16d71a38a838016b53c335908d37",
    ),
    ("linux", "aarch64"): struct(
        triple = "aarch64-unknown-linux-gnu",
        sha256 = "030ce9a7c136bf2df99d2f66c0dbbf8bc9af0098a6c4cab370b1cc69e3765e5a",
    ),
    ("darwin", "x86_64"): struct(
        triple = "x86_64-apple-darwin",
        sha256 = "d38324633c1a7c16b9d85197ae85ee0d7b478b9e5b42b464bcb2ed639d291182",
    ),
    ("darwin", "aarch64"): struct(
        triple = "aarch64-apple-darwin",
        sha256 = "53b325f1e49a091e6fdff3ad0764bd310d82cd4afb96ddbab8297c07ddda4752",
    ),
}

# Single source of truth for the wrapper source filenames is
# foxglove-sources.cmake in the dist; hardcoded here since we only need the
# non-remote-access set (excludes remote_access.cpp) and the dist has no
# machine-readable manifest to read at extraction time.
_WRAPPER_SOURCES = [
    "src/callback_forwarders.cpp",
    "src/channel.cpp",
    "src/connection_graph.cpp",
    "src/context.cpp",
    "src/error.cpp",
    "src/fetch_asset.cpp",
    "src/foxglove.cpp",
    "src/mcap.cpp",
    "src/messages.cpp",
    "src/parameter.cpp",
    "src/parameter_handler.cpp",
    "src/service.cpp",
    "src/system_info.cpp",
    "src/websocket.cpp",
]

_WRAPPER_PRIVATE_HDRS = [
    "src/callback_forwarders.hpp",
    "src/mcap_internal.hpp",
]

_PUBLIC_HDRS = [
    "include/foxglove-c/foxglove-c.h",
    "include/foxglove/arena.hpp",
    "include/foxglove/channel.hpp",
    "include/foxglove/connection_graph.hpp",
    "include/foxglove/context.hpp",
    "include/foxglove/error.hpp",
    "include/foxglove/expected.hpp",
    "include/foxglove/fetch_asset.hpp",
    "include/foxglove/foxglove.hpp",
    "include/foxglove/mcap.hpp",
    "include/foxglove/messages.hpp",
    "include/foxglove/parameter.hpp",
    "include/foxglove/parameter_handler.hpp",
    "include/foxglove/playback_control_request.hpp",
    "include/foxglove/playback_state.hpp",
    "include/foxglove/point_cloud_compression.hpp",
    "include/foxglove/remote_access.hpp",
    "include/foxglove/remote_data_loader_backend.hpp",
    "include/foxglove/schema.hpp",
    "include/foxglove/schemas.hpp",
    "include/foxglove/server.hpp",
    "include/foxglove/server/connection_graph.hpp",
    "include/foxglove/server/fetch_asset.hpp",
    "include/foxglove/server/parameter.hpp",
    "include/foxglove/server/service.hpp",
    "include/foxglove/service.hpp",
    "include/foxglove/system_info.hpp",
    "include/foxglove/websocket.hpp",
]

_BUILD_FILE_TEMPLATE = """\
load("@rules_cc//cc:defs.bzl", "cc_import", "cc_library")

package(default_visibility = ["//visibility:public"])

# The non-remote-access static Rust/C library (libfoxglove.a). The dist also
# ships libfoxglove.so / libfoxglove.dylib (the remote-access cdylib), which
# no consumer here uses, so it's left unwrapped.
cc_import(
    name = "static",
    static_library = "lib/libfoxglove.a",
)

# The dist ships C++ wrapper *sources* (not a prebuilt C++ lib) -- consumers
# compile them against their own toolchain. Headers are SYSTEM (external repo
# headers are treated as -isystem automatically), so -Wall/-Wextra/-Werror
# consumers don't get warnings from them.
cc_library(
    name = "cpp_wrapper",
    srcs = {srcs},
    hdrs = {hdrs},
    includes = ["include"],
    linkopts = select({{
        "@platforms//os:linux": [
            # The Rust standard library needs these directly on older glibc
            # (< 2.34), where they're separate libraries -- see the dist's own
            # foxglove-static-platform-links.cmake for the same set.
            "-lpthread",
            "-ldl",
            "-lm",
        ],
        "@platforms//os:macos": [
            "-Wl,-framework,CoreFoundation",
            "-Wl,-framework,Security",
        ],
        "//conditions:default": [],
    }}),
    deps = [":static"],
)
"""

_INCOMPATIBLE_BUILD_FILE = """\
load("@rules_cc//cc:defs.bzl", "cc_library")

package(default_visibility = ["//visibility:public"])

cc_library(
    name = "cpp_wrapper",
    target_compatible_with = ["@platforms//:incompatible"],
)
"""

def _foxglove_sdk_repository_impl(repository_ctx):
    os_name = repository_ctx.os.name.lower()
    if "linux" in os_name:
        os_key = "linux"
    elif "mac" in os_name or "darwin" in os_name:
        os_key = "darwin"
    else:
        # Windows dists are only published for *-pc-windows-msvc, whose static
        # Rust library is not linkable by the MinGW @llvm toolchain. Expose an
        # incompatible stub so consumers are skipped instead of failing.
        repository_ctx.file("BUILD.bazel", _INCOMPATIBLE_BUILD_FILE)
        return

    arch = _ARCH_MAP.get(repository_ctx.os.arch, repository_ctx.os.arch)
    platform_key = (os_key, arch)
    if platform_key not in _PLATFORMS:
        fail((
            "foxglove-sdk prebuilt dist v{} has no build for {}/{}."
        ).format(_VERSION, os_key, arch))

    platform = _PLATFORMS[platform_key]
    url = (
        "https://github.com/foxglove/foxglove-sdk/releases/download/" +
        "sdk%2Fv{v}/foxglove-v{v}-cpp-{triple}.zip"
    ).format(v = _VERSION, triple = platform.triple)

    repository_ctx.download_and_extract(
        url = url,
        sha256 = platform.sha256,
        stripPrefix = "foxglove",
    )
    repository_ctx.file(
        "BUILD.bazel",
        _BUILD_FILE_TEMPLATE.format(
            srcs = repr(_WRAPPER_SOURCES + _WRAPPER_PRIVATE_HDRS),
            hdrs = repr(_PUBLIC_HDRS),
        ),
    )

foxglove_sdk_repository = repository_rule(
    implementation = _foxglove_sdk_repository_impl,
    doc = "Fetches the prebuilt foxglove-sdk C++ dist for the host platform.",
)

def _foxglove_sdk_extension_impl(_module_ctx):
    foxglove_sdk_repository(name = "foxglove_sdk")

foxglove_sdk = module_extension(
    implementation = _foxglove_sdk_extension_impl,
    doc = "Registers the @foxglove_sdk repo used by rosdistro's cc:foxglove_sdk target.",
)
