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
Connext C API (libnddsc, libnddscore, which link only against glibc and so are
ABI-compatible with the hermetic Clang + libc++ toolchain), its headers, the
RTI License Agreement and the free "prototype, research and non-commercial use"
license file that the rti-connext-dds-7.7.0-ros package installs for ROS 2.

One repository is declared per target CPU and fetched lazily, so the right
binaries are used when cross-compiling (e.g. for Jetson from an x86_64 host).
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

ARCHITECTURES = {
    "aarch64": struct(
        rti_arch = "armv8Linux4gcc8.5.0",
        debs = struct(
            lib = _rti_deb("lib-arm64", "arm64", "8a8afda1b573f89f65460741a9d7f89b554972464a426e3cf218e7193fff2268"),
            lib_dev = _rti_deb("lib-dev", "arm64", "674e644cb731b9a142665f8e6c280facd61d284fe67fc488460f1d92a4e4ea39"),
            common = _COMMON_DEB,
            ros = _ros_deb("arm64", "021a9e30931d8d9ba35dab06a72059536dd99d02974b44191bd72495cd124a99"),
        ),
    ),
    "x86_64": struct(
        rti_arch = "x64Linux4gcc8.5.0",
        debs = struct(
            lib = _rti_deb("lib-amd64", "amd64", "7ced04750b554d037dc2d449a6c4168263ec9b6fa81b15ef8beb6a99863be83d"),
            lib_dev = _rti_deb("lib-dev", "amd64", "e1e55081cce38da4bc296027d4298e85ae65cbad19122e74393a6eafd80c50d0"),
            common = _COMMON_DEB,
            ros = _ros_deb("amd64", "cbabaa642671ee57bfc7f13c3e7436572af44e41bfb5e56da2ac51132994b0b0"),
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
    arch = ARCHITECTURES[rctx.attr.cpu]
    substitutions = {
        "{cpu}": rctx.attr.cpu,
        "{env}": ACCEPT_LICENSE_ENV,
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

    lib = _extract_deb(rctx, arch.debs.lib, "lib")
    lib_dev = _extract_deb(rctx, arch.debs.lib_dev, "lib_dev")
    common = _extract_deb(rctx, arch.debs.common, "common")
    ros = _extract_deb(rctx, arch.debs.ros, "ros")

    for library in ["libnddsc.so", "libnddscore.so"]:
        rctx.rename("{}/lib/{}/{}".format(lib, arch.rti_arch, library), "lib/" + library)
    rctx.rename(lib_dev + "/include/ndds", "include/ndds")
    rctx.rename(common + "/RTI_License_Agreement_LM.txt", "RTI_License_Agreement_LM.txt")
    rctx.rename(ros + "/resource/license/rti_license_ros2_free.dat", "rti_license.dat")
    rctx.delete("_debs")

    rctx.template("BUILD.bazel", rctx.attr._sdk_build_file, substitutions = substitutions)

rti_connext_dds_repository = repository_rule(
    implementation = _rti_connext_dds_repository_impl,
    doc = "The RTI Connext DDS C API for one Linux CPU, fetched only once the RTI license is accepted.",
    attrs = {
        "cpu": attr.string(
            mandatory = True,
            values = ARCHITECTURES.keys(),
            doc = "Target CPU (a @platforms//cpu value) whose binaries to fetch.",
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
    for cpu in ARCHITECTURES:
        rti_connext_dds_repository(name = "rti_connext_dds_" + cpu, cpu = cpu)
    return module_ctx.extension_metadata(
        root_module_direct_deps = [],
        root_module_direct_dev_deps = [],
        reproducible = True,
    )

rti_connext_dds = module_extension(
    implementation = _rti_connext_dds_impl,
    doc = "Declares one lazily-fetched RTI Connext DDS repository per supported Linux CPU.",
)
