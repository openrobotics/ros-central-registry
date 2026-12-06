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

"""Hermetic, opt-in RTI Connext DDS SDK for rmw_connextdds.

RTI Connext DDS is proprietary software. ROS publishes RTI's own Debian
packages on packages.ros.org, but installing them requires accepting the RTI
License Agreement (the `rti-connext-dds-7.7.0/license/accepted` debconf
prompt, which defaults to "no"), and the agreement states that downloading the
software constitutes acceptance. This extension therefore downloads nothing
unless the user explicitly accepts the agreement, which is the Bazel analogue
of that prompt:

    bazel build --repo_env=RTI_CONNEXT_DDS_ACCEPT_LICENSE=1 ...

Without it, each repository contains only incompatible stub targets, so
`bazel build //...` (and anything depending on rmw_connextdds) skips Connext
instead of failing, and no RTI software is fetched.

When accepted, only what rmw_connextdds needs is extracted from the debs: the
Connext C API (libnddsc, libnddscore, which link only against the C library
and so are ABI-compatible with the hermetic Clang + libc++ toolchain), its headers, the
RTI License Agreement and the free "prototype, research and non-commercial use"
license file that the rti-connext-dds-7.7.0-ros package installs for ROS 2.

RTI publishes no Debian packages for macOS. There, the C API dylibs (which
link only against libSystem and use @rpath install names) come from RTI's own
`rti.connext` wheel on PyPI, which bundles them for its Python bindings but
ships neither headers nor license files. Those are taken from the same debs as
on Linux: the headers are platform-generic (`RTI_DARWIN` ifdefs) and the
license files are plain text. The wheel must be exactly the same release as
the debs (7.7.0): the QoS structs are passed by value across the C API, and
headers from a different patch release crash in DDS_DataWriterQos_copy().

RTI publishes no Debian packages for Windows either, so Windows x86_64 takes
nddsc.dll and nddscore.dll from the same wheel's win_amd64 build in the same
way. Those DLLs are built with MSVC against the UCRT, the C runtime the
hermetic MinGW-w64 (UCRT) toolchain also targets, and only their C API is
used. The wheel ships no import libraries, so BUILD.sdk.bazel generates MinGW
ones from each DLL's export table with the toolchain's llvm-readobj and
llvm-dlltool.

One repository is declared per target (os, cpu) and fetched lazily, so the
right binaries are used when cross-compiling (e.g. for Jetson from an x86_64
host).
"""

ACCEPT_LICENSE_ENV = "RTI_CONNEXT_DDS_ACCEPT_LICENSE"

_ACCEPTED_VALUES = ("1", "true", "True", "TRUE", "yes", "Yes", "YES")

_VERSION = "7.7.0"

# Install prefix of every file in the RTI Debian packages.
_DEB_PREFIX = "opt/rti.com/rti_connext_dds-{}".format(_VERSION)

# packages.ros.org is served from OSUOSL's mirror with a *.osuosl.org TLS
# certificate that does not cover packages.ros.org, and ROS's documented apt
# source is plain HTTP with GPG-signed indexes. Every archive below is pinned
# by the SHA-256 published in the signed index
# http://packages.ros.org/ros2/ubuntu/dists/resolute/main/binary-<arch>/Packages
_POOL = "http://packages.ros.org/ros2/ubuntu/pool/main/r"

# "+" percent-encoded so it is not mistaken for an encoded space.
_RTI_DEB_VERSION = "7.7.0.0-1~20260326T203053%2Bfefe96c-1bookworm~20260326"

_ROS_DEB_VERSION = "7.7.0.0-er1-1resolute"

def _rti_deb(package, deb_arch, sha256):
    return struct(
        url = "{pool}/rti-connext-dds-{v}/rti-connext-dds-{v}-{pkg}_{ver}_{arch}.deb".format(
            pool = _POOL,
            v = _VERSION,
            pkg = package,
            ver = _RTI_DEB_VERSION,
            arch = deb_arch,
        ),
        sha256 = sha256,
    )

def _ros_deb(deb_arch, sha256):
    return struct(
        url = "{pool}/rti-connext-dds-{v}-ros/rti-connext-dds-{v}-ros_{ver}_{arch}.deb".format(
            pool = _POOL,
            v = _VERSION,
            ver = _ROS_DEB_VERSION,
            arch = deb_arch,
        ),
        sha256 = sha256,
    )

# The license agreement ships in an architecture-independent package.
_COMMON_DEB = _rti_deb("common", "all", "dbfce25df54e8ec15de46f053f6dd6a256b1e455b593aef15a1460e60476ca42")

_LINUX_AARCH64_DEBS = struct(
    lib = _rti_deb("lib-arm64", "arm64", "8a8afda1b573f89f65460741a9d7f89b554972464a426e3cf218e7193fff2268"),
    lib_dev = _rti_deb("lib-dev", "arm64", "674e644cb731b9a142665f8e6c280facd61d284fe67fc488460f1d92a4e4ea39"),
    common = _COMMON_DEB,
    ros = _ros_deb("arm64", "021a9e30931d8d9ba35dab06a72059536dd99d02974b44191bd72495cd124a99"),
)

_LINUX_X86_64_DEBS = struct(
    lib = _rti_deb("lib-amd64", "amd64", "7ced04750b554d037dc2d449a6c4168263ec9b6fa81b15ef8beb6a99863be83d"),
    lib_dev = _rti_deb("lib-dev", "amd64", "e1e55081cce38da4bc296027d4298e85ae65cbad19122e74393a6eafd80c50d0"),
    common = _COMMON_DEB,
    ros = _ros_deb("amd64", "cbabaa642671ee57bfc7f13c3e7436572af44e41bfb5e56da2ac51132994b0b0"),
)

# RTI's rti.connext wheel for CPython 3.12 on macOS arm64. The C API dylibs in
# it do not depend on the Python version.
_MACOS_AARCH64_WHEEL = struct(
    url = "https://files.pythonhosted.org/packages/c8/62/5780e4ef3a41298da1060b94197dd85424f94264503117ca77fcd05b8a87/rti_connext-7.7.0-cp312-cp312-macosx_11_0_arm64.whl",
    sha256 = "326e35fe42aa6dc18c31f23e3bc8df0d3cba1d13665dc4ad390075daf6694119",
)

# The same release's wheel for CPython 3.12 on Windows x86_64, whose C API
# DLLs likewise do not depend on the Python version.
_WINDOWS_X86_64_WHEEL = struct(
    url = "https://files.pythonhosted.org/packages/77/25/1deef0e0633cf3113c3446b5b98d51d49cf5c14ba9c5dbd1e492233875cf/rti_connext-7.7.0-cp312-cp312-win_amd64.whl",
    sha256 = "6cd4eef904f5ccb797492767584d2c8b2e0cd1decb452a34b743a2b701010f26",
)

# Keyed by "<os>_<cpu>", using @platforms//os and @platforms//cpu values.
# `defines` are the RTI platform macros its headers expect, and
# `library_prefix` and `shared_ext` name the C API's shared libraries.
PLATFORMS = {
    "linux_aarch64": struct(
        os = "linux",
        cpu = "aarch64",
        defines = ["RTI_LINUX", "RTI_UNIX"],
        library_prefix = "lib",
        shared_ext = "so",
        source = "Debian packages for arm64",
        rti_arch = "armv8Linux4gcc8.5.0",
        wheel = None,
        debs = _LINUX_AARCH64_DEBS,
    ),
    "linux_x86_64": struct(
        os = "linux",
        cpu = "x86_64",
        defines = ["RTI_LINUX", "RTI_UNIX"],
        library_prefix = "lib",
        shared_ext = "so",
        source = "Debian packages for amd64",
        rti_arch = "x64Linux4gcc8.5.0",
        wheel = None,
        debs = _LINUX_X86_64_DEBS,
    ),
    "macos_aarch64": struct(
        os = "macos",
        cpu = "aarch64",
        defines = ["RTI_DARWIN", "RTI_UNIX"],
        library_prefix = "lib",
        shared_ext = "dylib",
        source = "rti.connext wheel for macOS arm64, plus headers and licenses from the Debian packages",
        rti_arch = None,
        wheel = _MACOS_AARCH64_WHEEL,
        # Only the architecture-independent parts (headers, license files) are
        # used, so either architecture's debs would do.
        debs = struct(
            lib = None,
            lib_dev = _LINUX_AARCH64_DEBS.lib_dev,
            common = _COMMON_DEB,
            ros = _LINUX_AARCH64_DEBS.ros,
        ),
    ),
    "windows_x86_64": struct(
        os = "windows",
        cpu = "x86_64",
        # NDDS_DLL_VARIABLE makes the headers declare the libraries' exported
        # data with __declspec(dllimport).
        defines = ["RTI_WIN32", "NDDS_DLL_VARIABLE"],
        library_prefix = "",
        shared_ext = "dll",
        source = "rti.connext wheel for Windows x86_64, plus headers and licenses from the Debian packages",
        rti_arch = None,
        wheel = _WINDOWS_X86_64_WHEEL,
        # As on macOS, only the architecture-independent parts are used.
        debs = struct(
            lib = None,
            lib_dev = _LINUX_X86_64_DEBS.lib_dev,
            common = _COMMON_DEB,
            ros = _LINUX_X86_64_DEBS.ros,
        ),
    ),
}

def _extract_deb(rctx, deb, name):
    """Downloads a .deb and extracts its RTI install tree to `_debs/<name>`."""
    archive = "_debs/{}.deb".format(name)
    rctx.download(url = deb.url, output = archive, sha256 = deb.sha256)
    rctx.extract(archive, output = "_debs/{}_ar".format(name), type = "deb")
    data = [
        f
        for f in rctx.path("_debs/{}_ar".format(name)).readdir()
        if f.basename.startswith("data.tar")
    ]
    if len(data) != 1:
        fail("Expected one data.tar.* in {}, found {}".format(deb.url, data))
    root = "_debs/{}".format(name)
    rctx.extract(data[0], output = root, strip_prefix = _DEB_PREFIX)
    return root

def _rti_connext_dds_repository_impl(rctx):
    platform = PLATFORMS[rctx.attr.platform]
    substitutions = {
        "{cpu}": platform.cpu,
        "{env}": ACCEPT_LICENSE_ENV,
        "\"{defines}\"": ", ".join(['"{}"'.format(d) for d in platform.defines]),
        "{library_prefix}": platform.library_prefix,
        "{os}": platform.os,
        "{shared_ext}": platform.shared_ext,
        "{source}": platform.source,
        "{version}": _VERSION,
    }

    # rctx.getenv() records the dependency, so toggling the variable refetches.
    if rctx.getenv(ACCEPT_LICENSE_ENV, "") not in _ACCEPTED_VALUES:
        rctx.template("BUILD.bazel", rctx.attr._stub_build_file, substitutions = substitutions)
        rctx.template(
            "RTI_License_Agreement_LM.txt",
            rctx.attr._stub_license_file,
            substitutions = substitutions,
        )
        return

    libraries = [
        "{}{}.{}".format(platform.library_prefix, name, platform.shared_ext)
        for name in ("nddsc", "nddscore")
    ]
    if platform.wheel:
        rctx.download_and_extract(
            url = platform.wheel.url,
            output = "_wheel",
            sha256 = platform.wheel.sha256,
            type = "zip",
        )
        for library in libraries:
            rctx.rename("_wheel/rti/" + library, "lib/" + library)
        rctx.delete("_wheel")
    else:
        lib = _extract_deb(rctx, platform.debs.lib, "lib")
        for library in libraries:
            rctx.rename("{}/lib/{}/{}".format(lib, platform.rti_arch, library), "lib/" + library)

    lib_dev = _extract_deb(rctx, platform.debs.lib_dev, "lib_dev")
    common = _extract_deb(rctx, platform.debs.common, "common")
    ros = _extract_deb(rctx, platform.debs.ros, "ros")
    rctx.rename(lib_dev + "/include/ndds", "include/ndds")
    rctx.rename(common + "/RTI_License_Agreement_LM.txt", "RTI_License_Agreement_LM.txt")
    rctx.rename(ros + "/resource/license/rti_license_ros2_free.dat", "rti_license.dat")
    rctx.delete("_debs")

    rctx.template("BUILD.bazel", rctx.attr._sdk_build_file, substitutions = substitutions)

rti_connext_dds_repository = repository_rule(
    implementation = _rti_connext_dds_repository_impl,
    doc = "The RTI Connext DDS C API for one target platform, fetched only once the RTI license is accepted.",
    attrs = {
        "platform": attr.string(
            mandatory = True,
            values = PLATFORMS.keys(),
            doc = "Target platform, as \"<os>_<cpu>\" (@platforms//os and @platforms//cpu values), whose binaries to fetch.",
        ),
        "_sdk_build_file": attr.label(default = "//connext:BUILD.sdk.bazel"),
        "_stub_build_file": attr.label(default = "//connext:BUILD.stub.bazel"),
        "_stub_license_file": attr.label(default = "//connext:RTI_License_Agreement_LM.stub.txt"),
    },
)

def _rti_connext_dds_license_repository_impl(rctx):
    """Exposes whether Connext is available as config_settings, without downloading anything."""
    accepted = rctx.getenv(ACCEPT_LICENSE_ENV, "") in _ACCEPTED_VALUES
    rctx.template(
        "BUILD.bazel",
        rctx.attr._build_file,
        substitutions = {
            "{env}": ACCEPT_LICENSE_ENV,
            "{state}": "accepted" if accepted else "not accepted",
            "\"{linux}\"": "\"@platforms//os:linux\"" if accepted else "\"@platforms//:incompatible\"",
            "\"{macos}\"": "\"@platforms//os:macos\"" if accepted else "\"@platforms//:incompatible\"",
            "\"{windows}\"": "\"@platforms//os:windows\"" if accepted else "\"@platforms//:incompatible\"",
        },
    )

rti_connext_dds_license_repository = repository_rule(
    implementation = _rti_connext_dds_license_repository_impl,
    doc = "config_settings matching only when the RTI License Agreement has been accepted.",
    attrs = {
        "_build_file": attr.label(default = "//connext:BUILD.license.bazel"),
    },
)

def _rti_connext_dds_impl(module_ctx):
    rti_connext_dds_license_repository(name = "rti_connext_dds_license")
    for platform in PLATFORMS:
        rti_connext_dds_repository(name = "rti_connext_dds_" + platform, platform = platform)
    return module_ctx.extension_metadata(
        root_module_direct_deps = [],
        root_module_direct_dev_deps = [],
        reproducible = True,
    )

rti_connext_dds = module_extension(
    implementation = _rti_connext_dds_impl,
    doc = "Declares one lazily-fetched RTI Connext DDS repository per supported target platform.",
)
