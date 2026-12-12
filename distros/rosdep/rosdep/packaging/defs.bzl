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

"""Binary packages (.deb/.rpm) and container images of ROS packages, per dependency source.

A package's BUILD file declares

    ros_package_archive(name = "pkg")
    ros_package_image(name = "image", packages = [":pkg"])

next to its `ament_package`. Under a
dependency source's config, `:pkg` is that distribution's binary package (a
.deb for ubuntu-resolute and debian-trixie, an .rpm for fedora-* and rhel-10),
installing the package merged into /opt/ros/<distro>, and `:image` is the
distribution's base root filesystem plus the package, everything it needs to
run, and a setup.sh to source. Neither exists for the `bcr` source.
"""

load("@rules_img//img:image.bzl", "image_manifest")
load("@rules_img//img:layer.bzl", "layer_from_tar")
load("@rules_img//img:load.bzl", "image_load")
load("@rules_pkg//pkg:providers.bzl", "PackageFilesInfo")
load("//:defs.bzl", "RosdepSystemInfo")

# Per dependency source: the package format, the release suffix of package
# versions (as the ROS build farm names them), the distribution packages every
# ROS package depends on, the Python minor version, and package architectures.
SOURCES = {
    "debian-trixie": struct(format = "deb", release = "1trixie", base_depends = ["libc6"], python = "3.13"),
    "fedora-44": struct(format = "rpm", release = "1.fc44", base_depends = ["glibc"], python = "3.14"),
    "fedora-45": struct(format = "rpm", release = "1.fc45", base_depends = ["glibc"], python = "3.15"),
    "rhel-10": struct(format = "rpm", release = "1.el10", base_depends = ["glibc"], python = "3.12"),
    "ubuntu-resolute": struct(format = "deb", release = "1resolute", base_depends = ["libc6"], python = "3.14"),
}

# Sources with a base root filesystem, which tests run inside and images start
# from: a published tarball (`rootfs` in <source>.yaml), which becomes an
# image's first layer, or a registry image (`base_image`), which images build on.
TARBALL_BASE_SOURCES = ["ubuntu-resolute"]
IMAGE_BASE_SOURCES = ["debian-trixie", "fedora-44", "fedora-45", "rhel-10"]
ROOTFS_SOURCES = TARBALL_BASE_SOURCES + IMAGE_BASE_SOURCES

_ARCH = {
    "deb": {"aarch64": "arm64", "x86_64": "amd64"},
    "rpm": {"aarch64": "aarch64", "x86_64": "x86_64"},
}

RosPackageArchiveInfo = provider(
    doc = "A ROS package built as a distribution's binary package.",
    fields = {
        "name": "The ROS package name.",
        "merged_tar": "File: the package's files merged into the install prefix, as a tarball (an image layer).",
        "transitive_merged_tars": "depset of File: merged_tar of this package and the ROS packages it depends on.",
        "system_packages": "depset of string: distribution packages needed at runtime, transitively.",
    },
)

_PackageDepsInfo = provider(
    doc = "What the ament_package targets reachable from a target need at runtime.",
    fields = {
        "ros": "depset of string: ROS package names (ament_package targets reached).",
        "system": "depset of string: distribution packages (rosdep_system_library runtime_packages reached).",
        "ros_targets": "depset of Target: the ament_package targets reached.",
    },
)

def _children(ctx):
    found = []
    for name in dir(ctx.rule.attr):
        value = getattr(ctx.rule.attr, name, None)
        for v in (value if type(value) == "list" else [value]):
            if type(v) == "Target" and _PackageDepsInfo in v:
                found.append(v[_PackageDepsInfo])
    return found

def _package_deps_aspect_impl(target, ctx):
    children = _children(ctx)
    system = [target[RosdepSystemInfo].runtime_packages] if RosdepSystemInfo in target else []
    if ctx.rule.kind == "ament_package_rule":
        # Another ROS package: depended on as a whole, not through its internals.
        return [_PackageDepsInfo(
            ros = depset([ctx.label.repo_name.rstrip("+")]),
            system = depset(),
            ros_targets = depset([target]),
        )]
    return [_PackageDepsInfo(
        ros = depset(transitive = [c.ros for c in children]),
        system = depset(transitive = system + [c.system for c in children]),
        ros_targets = depset(transitive = [c.ros_targets for c in children]),
    )]

_package_deps_aspect = aspect(
    implementation = _package_deps_aspect_impl,
    attr_aspects = ["*"],
)

def _ros_package_archive_impl(ctx):
    source = SOURCES[ctx.attr.source]
    arch = _ARCH[source.format][ctx.attr.cpu]

    # The ament_package's own dependencies, through the aspect on `deps`: the
    # aspect stops at other ament_package targets, so it reports those as ROS
    # dependencies and this package's internals as system ones.
    ros = depset(transitive = [d[_PackageDepsInfo].ros for d in ctx.attr.deps])
    ros_targets = depset(transitive = [d[_PackageDepsInfo].ros_targets for d in ctx.attr.deps])
    system = depset(
        source.base_depends,
        transitive = [d[_PackageDepsInfo].system for d in ctx.attr.deps],
    )
    package_name = ctx.attr.package.label.repo_name.rstrip("+")
    ros_names = [n for n in ros.to_list() if n != package_name]

    # Named as on packages.ros.org (ros-<distro>-<pkg>_<version>_<arch>.deb or
    # ros-<distro>-<pkg>-<version>-<release>.<arch>.rpm). The version is only
    # known once package.xml is read, so the file goes in a directory.
    out = ctx.actions.declare_directory(ctx.label.name)
    merged = ctx.actions.declare_file(ctx.label.name + "_merged.tar")
    args = ctx.actions.args()
    args.add("package")
    args.add("--format", source.format)

    # The package's own files only (PackageFilesInfo), not the ament_package's
    # default outputs or its :tar, which also carry every dependency's files.
    dest_src_map = ctx.attr.package[PackageFilesInfo].dest_src_map
    manifest = ctx.actions.declare_file(ctx.label.name + "_files.json")
    ctx.actions.write(manifest, json.encode({dest: f.path for dest, f in dest_src_map.items()}))
    args.add("--files", manifest)
    args.add("--package-xml", ctx.file.package_xml)
    args.add("--release", source.release)
    args.add("--arch", arch)
    args.add_all(ros_names, before_each = "--ros-depends")
    args.add_all(system, before_each = "--system-depends")
    args.add("--out-dir", out.path)
    args.add("--merged-tar", merged)
    inputs = [manifest, ctx.file.package_xml] + dest_src_map.values()
    tools = []
    if source.format == "rpm":
        args.add("--rpmbuild", ctx.executable.rpmbuild)
        args.add("--rpm-macros-in", ctx.file.rpm_macros_in)
        args.add("--rpm-rpmrc-in", ctx.file.rpm_rpmrc_in)
        inputs += [ctx.file.rpm_macros_in, ctx.file.rpm_rpmrc_in]
        tools.append(ctx.attr.rpmbuild[DefaultInfo].files_to_run)
    ctx.actions.run(
        executable = ctx.executable._tool,
        arguments = [args],
        inputs = inputs,
        tools = tools,
        outputs = [out, merged],
        mnemonic = "RosPackage" + source.format.capitalize(),
        progress_message = "Packaging %{label} as a " + source.format,
    )

    # The ROS packages depended on, packaged the same way (for images).
    dep_archives = [d[RosPackageArchiveInfo] for d in ctx.attr.ros_package_deps]
    return [
        DefaultInfo(files = depset([out])),
        OutputGroupInfo(merged_tar = depset([merged])),
        RosPackageArchiveInfo(
            name = package_name,
            merged_tar = merged,
            transitive_merged_tars = depset([merged], transitive = [d.transitive_merged_tars for d in dep_archives]),
            system_packages = depset(transitive = [system] + [d.system_packages for d in dep_archives]),
        ),
    ]

_ros_package_archive = rule(
    implementation = _ros_package_archive_impl,
    attrs = {
        "cpu": attr.string(mandatory = True, values = ["aarch64", "x86_64"]),
        "deps": attr.label_list(
            aspects = [_package_deps_aspect],
            doc = "The ament_package's `deps` and the targets it installs, whose runtime needs become the package's dependencies.",
        ),
        "package": attr.label(mandatory = True, providers = [PackageFilesInfo], doc = "The ament_package target."),
        "package_xml": attr.label(allow_single_file = True, mandatory = True),
        "ros_package_deps": attr.label_list(
            providers = [RosPackageArchiveInfo],
            doc = "The ros_package_archive targets of the ROS packages this one depends on (for images).",
        ),
        "source": attr.string(mandatory = True, values = SOURCES.keys()),
        # Only set for rpm sources, so that debs don't build rpmbuild.
        "rpm_macros_in": attr.label(allow_single_file = True),
        "rpm_rpmrc_in": attr.label(allow_single_file = True),
        "rpmbuild": attr.label(executable = True, cfg = "exec"),
        "_tool": attr.label(default = "//packaging:ros_pkg", executable = True, cfg = "exec"),
    },
    provides = [RosPackageArchiveInfo],
)

def _source_select(fn):
    return select(dict(
        [("@rosdep//:" + s, fn(s)) for s in SOURCES],
        **{"//conditions:default": fn(None)}
    ))

def _rpm_select(label):
    return select(dict(
        [("@rosdep//:" + s, label) for s in SOURCES if SOURCES[s].format == "rpm"],
        **{"//conditions:default": None}
    ))

_INCOMPATIBLE_WITH_BCR = select(dict(
    [("@rosdep//:" + s, []) for s in SOURCES],
    **{"//conditions:default": ["@platforms//:incompatible"]}
))

_CPU = select({
    "@platforms//cpu:aarch64": "aarch64",
    "@platforms//cpu:x86_64": "x86_64",
})

def ros_package_archive(
        name = "pkg",
        package = ":ament_package",
        package_xml = "package.xml",
        deps = None,
        ros_package_deps = [],
        **kwargs):
    """The package as the dependency source's binary package (.deb or .rpm).

    Args:
        name: target name.
        package: the ament_package target.
        package_xml: the package.xml (name, version, description, maintainer, license).
        deps: targets whose runtime needs (other ament_package targets, system
            libraries) become dependencies; defaults to `package` itself, whose
            `deps` and installed libraries the aspect walks.
        ros_package_deps: ros_package_archive targets of ROS packages to stack
            under this one in images (their packages must exist the same way).
        **kwargs: common attributes (visibility, tags, ...).
    """
    _ros_package_archive(
        name = name,
        cpu = _CPU,
        deps = deps if deps != None else [package],
        package = package,
        package_xml = package_xml,
        ros_package_deps = ros_package_deps,
        rpm_macros_in = _rpm_select(Label("@rosdep_rpm_config//:macros.in")),
        rpm_rpmrc_in = _rpm_select(Label("@rosdep_rpm_config//:rpmrc.in")),
        rpmbuild = _rpm_select(Label("@rpm//:rpmbuild")),
        source = _source_select(lambda s: s or "ubuntu-resolute"),
        target_compatible_with = _INCOMPATIBLE_WITH_BCR,
        **kwargs
    )

def _ros_setup_layer_impl(ctx):
    out = ctx.actions.declare_file(ctx.label.name + ".tar")
    ctx.actions.run(
        executable = ctx.executable._tool,
        arguments = ["setup", "--prefix", ctx.attr.prefix, "--python-version", SOURCES[ctx.attr.source].python, "--out", out.path],
        outputs = [out],
        mnemonic = "RosSetupLayer",
    )
    return [DefaultInfo(files = depset([out]))]

_ros_setup_layer = rule(
    implementation = _ros_setup_layer_impl,
    attrs = {
        "packages": attr.label_list(providers = [RosPackageArchiveInfo]),
        "prefix": attr.string(mandatory = True),
        "source": attr.string(mandatory = True, values = SOURCES.keys()),
        "_tool": attr.label(default = "//packaging:ros_pkg", executable = True, cfg = "exec"),
    },
)

def _merged_tars_impl(ctx):
    tars = depset(transitive = [p[RosPackageArchiveInfo].transitive_merged_tars for p in ctx.attr.packages])
    out = ctx.actions.declare_file(ctx.label.name + ".tar")
    args = ctx.actions.args()
    args.add("concat")
    args.add("--out", out)
    args.add_all(tars)
    ctx.actions.run(
        executable = ctx.executable._tool,
        arguments = [args],
        inputs = tars,
        outputs = [out],
        mnemonic = "RosPackagesLayer",
    )
    return [DefaultInfo(files = depset([out]))]

_merged_tars = rule(
    implementation = _merged_tars_impl,
    attrs = {
        "packages": attr.label_list(providers = [RosPackageArchiveInfo]),
        "_tool": attr.label(default = "//packaging:ros_pkg", executable = True, cfg = "exec"),
    },
)

def ros_package_image(name = "image", packages = [":pkg"], prefix = "opt/ros/lyrical", tag = None, **kwargs):
    """A container image: the source's base root filesystem, the packages, and a setup.sh.

    Under a dependency source's config this is an OCI image built on the
    distribution's own base: its published root filesystem tarball as the first
    layer (ubuntu-resolute), or its registry image pulled by digest (the
    others). Then a layer of the ROS packages (merged into /opt/ros/<distro>)
    and one with setup.sh.
    `bazel run :<name>_load` loads it into a local Docker/Podman/containerd.

    Args:
        name: target name.
        packages: ros_package_archive targets to install.
        prefix: install prefix (opt/ros/<distro>).
        tag: image tag for the _load target (default ros-<module>:<source>,
            e.g. ros-rcutils:rhel-10).
        **kwargs: common attributes.
    """
    visibility = kwargs.pop("visibility", None)
    compatible = select(dict(
        [("@rosdep//:" + s, []) for s in ROOTFS_SOURCES],
        **{"//conditions:default": ["@platforms//:incompatible"]}
    ))
    source = select(dict(
        [("@rosdep//:" + s, s) for s in ROOTFS_SOURCES],
        **{"//conditions:default": ROOTFS_SOURCES[0]}
    ))
    _merged_tars(
        name = name + "_package_tars",
        packages = packages,
        target_compatible_with = compatible,
        visibility = ["//visibility:private"],
    )
    _ros_setup_layer(
        name = name + "_setup",
        packages = packages,
        prefix = prefix,
        source = source,
        target_compatible_with = compatible,
        visibility = ["//visibility:private"],
    )
    layer_from_tar(
        name = name + "_base_layer",
        src = select(dict(
            [("@rosdep//:" + s, Label("//container:{}_base".format(s))) for s in TARBALL_BASE_SOURCES],
            **{"//conditions:default": Label("//container:{}_base".format(TARBALL_BASE_SOURCES[0]))}
        )),
        target_compatible_with = select(dict(
            [("@rosdep//:" + s, []) for s in TARBALL_BASE_SOURCES],
            **{"//conditions:default": ["@platforms//:incompatible"]}
        )),
        visibility = ["//visibility:private"],
    )
    layer_from_tar(
        name = name + "_packages_layer",
        src = name + "_package_tars",
        target_compatible_with = compatible,
        visibility = ["//visibility:private"],
    )
    layer_from_tar(
        name = name + "_setup_layer",
        src = name + "_setup",
        target_compatible_with = compatible,
        visibility = ["//visibility:private"],
    )
    image_manifest(
        name = name,
        # A registry base image, or the tarball as the first layer.
        base = select(dict(
            [("@rosdep//:" + s, Label("//container:{}_base_image".format(s))) for s in IMAGE_BASE_SOURCES],
            **{"//conditions:default": None}
        )),
        layers = select(dict(
            [("@rosdep//:" + s, [name + "_base_layer"]) for s in TARBALL_BASE_SOURCES],
            **{"//conditions:default": []}
        )) + [
            name + "_packages_layer",
            name + "_setup_layer",
        ],
        env = {"ROS_DISTRO": prefix.rsplit("/", 1)[-1]},
        cmd = ["/bin/bash", "-c", "source /{}/setup.sh && exec bash".format(prefix)],
        target_compatible_with = compatible,
        visibility = visibility,
        **kwargs
    )
    image_load(
        name = name + "_load",
        image = name,
        # One tag per source, so images for different sources don't replace each other.
        tag = tag or select(dict(
            [("@rosdep//:" + s, "ros-{}:{}".format(native.module_name(), s)) for s in ROOTFS_SOURCES],
            **{"//conditions:default": "ros-{}:latest".format(native.module_name())}
        )),
        target_compatible_with = compatible,
        visibility = visibility,
    )
