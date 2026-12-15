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

"""Binary packages (.deb/.rpm/.tar) and container images of ROS packages, per dependency source.

A package's BUILD file declares

    ros_package_archive(name = "pkg")
    ros_package_image(name = "image", packages = [":pkg"])

next to its `ament_package`. Under a dependency source's config:
- `:pkg` is the runtime binary package (a `.deb` for ubuntu-resolute and
  debian-trixie, an `.rpm` for fedora-* and rhel-10, or a `.tar` +
  `.manifest.json` for `bcr`), installing runtime files merged into
  `/opt/ros/<distro>`.
- `:pkg_dev` is the matching `-dev` package (headers, CMake configs,
  pkg-config files, static archives, unversioned linker `.so` symlinks),
  depending on the exact version of `:pkg`.
- `:image` is the distribution's base root filesystem plus the runtime
  packages, everything they need to run, and a `setup.sh` to source.

At the workspace level, `ros_package_set(name = "desktop_full_pkgs", ...)`
packages every `ament_package` reachable from a metapackage root without
requiring per-package `ros_package_archive` declarations.
"""

load("@rules_img//img:image.bzl", "image_manifest")
load("@rules_img//img:layer.bzl", "layer_from_tar")
load("@rules_img//img:load.bzl", "image_load")
load("@rules_pkg//pkg:providers.bzl", "PackageFilesInfo")
load("//:defs.bzl", "RosdepSystemInfo")

# Per dependency source: the package format, the release suffix of package
# versions (as the ROS build farm names them), the distribution packages every
# ROS runtime package depends on, the Python minor version, and package
# architectures.
SOURCES = {
    "bcr": struct(format = "tar", release = "", base_depends = [], python = "3.12"),
    "debian-trixie": struct(format = "deb", release = "1trixie", base_depends = ["libc6"], python = "3.13"),
    "fedora-44": struct(format = "rpm", release = "1.fc44", base_depends = ["glibc"], python = "3.14"),
    "fedora-45": struct(format = "rpm", release = "1.fc45", base_depends = ["glibc"], python = "3.15"),
    "rhel-10": struct(format = "rpm", release = "1.el10", base_depends = ["glibc"], python = "3.12"),
    "ubuntu-resolute": struct(format = "deb", release = "1resolute", base_depends = ["libc6"], python = "3.14"),
}

_OS_SOURCES = [s for s in SOURCES if s != "bcr"]

# Sources with a base root filesystem, which tests run inside and images start
# from: a published tarball (`rootfs` in <source>.yaml), which becomes an
# image's first layer, or a registry image (`base_image`), which images build on.
TARBALL_BASE_SOURCES = ["ubuntu-resolute"]
IMAGE_BASE_SOURCES = ["debian-trixie", "fedora-44", "fedora-45", "rhel-10"]
ROOTFS_SOURCES = TARBALL_BASE_SOURCES + IMAGE_BASE_SOURCES

_ARCH = {
    "deb": {"aarch64": "arm64", "x86_64": "amd64"},
    "rpm": {"aarch64": "aarch64", "x86_64": "x86_64"},
    "tar": {"aarch64": "arm64", "x86_64": "amd64"},
}

RosPackageArchiveInfo = provider(
    doc = "A ROS package built as a distribution's binary package.",
    fields = {
        "name": "The ROS package name.",
        "variant": "Package variant: 'runtime', 'dev', or 'all'.",
        "merged_tar": "File: the package's files merged into the install prefix, as a tarball (an image layer).",
        "transitive_merged_tars": "depset of File: merged_tar of this package and the ROS packages it depends on.",
        "system_packages": "depset of string: distribution packages needed at runtime, transitively.",
    },
)

_PackageDepsInfo = provider(
    doc = "Direct ROS, OS, and vendored dependencies of a target, plus all reachable ament packages.",
    fields = {
        "ros": "depset of string: ROS package names (ament_package targets reached).",
        "system_runtime": "depset of string: OS runtime packages (RosdepSystemInfo.runtime_packages reached).",
        "system_dev": "depset of string: OS dev packages (RosdepSystemInfo.dev_packages reached).",
        "vendored": "depset of string: rosdep-* proxy repo names reached (under bcr).",
        "ros_targets": "depset of Target: the ament_package targets reached.",
        # For an ament_package_rule itself, its own direct dependencies (before
        # stopping propagation at the ament_package_rule boundary).
        "own_ros": "depset of string: direct ROS deps of this ament_package_rule.",
        "own_system_runtime": "depset of string: direct OS runtime deps of this ament_package_rule.",
        "own_system_dev": "depset of string: direct OS dev deps of this ament_package_rule.",
        "own_vendored": "depset of string: direct rosdep-* vendored deps of this ament_package_rule.",
        # All ament_package_rule descriptors reachable in the transitive graph
        # (used by ros_package_set).
        "packages": "depset of struct(name, package_xml, files, ros_deps, system_runtime, system_dev, vendored).",
    },
)

def _children(ctx):
    found = []
    for name in dir(ctx.rule.attr):
        if name.startswith("_"):
            continue
        value = getattr(ctx.rule.attr, name, None)
        for v in (value if type(value) == "list" else [value]):
            if type(v) == "Target" and _PackageDepsInfo in v:
                found.append(v[_PackageDepsInfo])
    return found

def _package_deps_aspect_impl(target, ctx):
    children = _children(ctx)
    if RosdepSystemInfo in target:
        system_runtime = [target[RosdepSystemInfo].runtime_packages]
        system_dev = [target[RosdepSystemInfo].dev_packages]
        vendored = []
    else:
        system_runtime = []
        system_dev = []
        repo = ctx.label.repo_name.rstrip("+")
        vendored = [depset([repo])] if (repo.startswith("rosdep-") and not repo.startswith("rosdep-shim-")) else []

    child_ros = depset(transitive = [c.ros for c in children])
    child_sys_rt = depset(transitive = system_runtime + [c.system_runtime for c in children])
    child_sys_dev = depset(transitive = system_dev + [c.system_dev for c in children])
    child_vendored = depset(transitive = vendored + [c.vendored for c in children])
    child_packages = [c.packages for c in children]

    if ctx.rule.kind == "ament_package_rule":
        pkg_name = ctx.label.repo_name.rstrip("+")
        direct_pkgs = []
        pkg_xml = getattr(ctx.rule.file, "package_xml", None)
        if pkg_xml and PackageFilesInfo in target:
            direct_pkgs.append(struct(
                name = pkg_name,
                package_xml = pkg_xml,
                files = tuple(target[PackageFilesInfo].dest_src_map.items()),
                ros_deps = tuple(sorted([r for r in child_ros.to_list() if r != pkg_name])),
                system_runtime = tuple(sorted(child_sys_rt.to_list())),
                system_dev = tuple(sorted(child_sys_dev.to_list())),
                vendored = tuple(sorted(child_vendored.to_list())),
            ))

        # Another ROS package: depended on as a whole by parents, not through its internals.
        return [_PackageDepsInfo(
            ros = depset([pkg_name]),
            system_runtime = depset(),
            system_dev = depset(),
            vendored = depset(),
            ros_targets = depset([target]),
            own_ros = child_ros,
            own_system_runtime = child_sys_rt,
            own_system_dev = child_sys_dev,
            own_vendored = child_vendored,
            packages = depset(direct_pkgs, transitive = child_packages),
        )]

    return [_PackageDepsInfo(
        ros = child_ros,
        system_runtime = child_sys_rt,
        system_dev = child_sys_dev,
        vendored = child_vendored,
        ros_targets = depset(transitive = [c.ros_targets for c in children]),
        own_ros = child_ros,
        own_system_runtime = child_sys_rt,
        own_system_dev = child_sys_dev,
        own_vendored = child_vendored,
        packages = depset(transitive = child_packages),
    )]

_package_deps_aspect = aspect(
    implementation = _package_deps_aspect_impl,
    attr_aspects = ["*"],
)

def _run_package_action(
        ctx,
        source,
        arch,
        variant,
        package_name,
        package_xml,
        dest_src_items,
        ros_names,
        system_deps,
        vendored_deps,
        out_dir,
        merged_tar,
        manifest_name):
    """Register the ros_pkg.py `package` action for one ROS package."""
    args = ctx.actions.args()
    args.add("package")
    args.add("--format", source.format)
    args.add("--variant", variant)

    manifest = ctx.actions.declare_file(manifest_name)
    ctx.actions.write(manifest, json.encode({dest: f.path for dest, f in dest_src_items}))
    args.add("--files", manifest)
    args.add("--package-xml", package_xml)
    if source.release:
        args.add("--release", source.release)
    args.add("--arch", arch)
    args.add_all(ros_names, before_each = "--ros-depends")
    args.add_all(system_deps, before_each = "--system-depends")
    if source.format == "tar":
        args.add_all(vendored_deps, before_each = "--vendored-depends")
    args.add("--out-dir", out_dir.path)
    outputs = [out_dir]
    if merged_tar != None:
        args.add("--merged-tar", merged_tar)
        outputs.append(merged_tar)

    inputs = [manifest, package_xml] + [f for _, f in dest_src_items]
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
        outputs = outputs,
        mnemonic = "RosPackage" + source.format.capitalize(),
        progress_message = "Packaging %s (%s) as %s" % (package_name, variant, source.format),
    )

def _ros_package_archive_impl(ctx):
    source = SOURCES[ctx.attr.source]
    arch = _ARCH[source.format][ctx.attr.cpu]
    variant = ctx.attr.variant

    # Collect direct ROS, OS, and vendored dependencies. Using `own_*` handles
    # both the default `deps = [":ament_package"]` (where the dep itself is an
    # ament_package_rule) and explicit internal target lists.
    ros = depset(transitive = [d[_PackageDepsInfo].own_ros for d in ctx.attr.deps])
    system_rt = depset(
        source.base_depends,
        transitive = [d[_PackageDepsInfo].own_system_runtime for d in ctx.attr.deps],
    )
    system_dev = depset(transitive = [d[_PackageDepsInfo].own_system_dev for d in ctx.attr.deps])
    vendored = depset(transitive = [d[_PackageDepsInfo].own_vendored for d in ctx.attr.deps])

    package_name = ctx.attr.package.label.repo_name.rstrip("+")
    ros_names = [n for n in ros.to_list() if n != package_name]
    system_deps = system_dev if variant == "dev" else system_rt

    # Named as on packages.ros.org (ros-<distro>-<pkg>[-dev]_<version>_<arch>.deb,
    # ros-<distro>-<pkg>[-dev]-<version>-<release>.<arch>.rpm, or
    # ros-<distro>-<pkg>[-dev]_<version>_<arch>.tar + .manifest.json).
    # The version is only known once package.xml is read, so the files go in a directory.
    out = ctx.actions.declare_directory(ctx.label.name)
    merged = ctx.actions.declare_file(ctx.label.name + "_merged.tar")
    dest_src_map = ctx.attr.package[PackageFilesInfo].dest_src_map
    _run_package_action(
        ctx = ctx,
        source = source,
        arch = arch,
        variant = variant,
        package_name = package_name,
        package_xml = ctx.file.package_xml,
        dest_src_items = dest_src_map.items(),
        ros_names = ros_names,
        system_deps = system_deps,
        vendored_deps = vendored,
        out_dir = out,
        merged_tar = merged,
        manifest_name = ctx.label.name + "_files.json",
    )

    # The ROS packages depended on, packaged the same way (for images).
    dep_archives = [d[RosPackageArchiveInfo] for d in ctx.attr.ros_package_deps]
    return [
        DefaultInfo(files = depset([out])),
        OutputGroupInfo(merged_tar = depset([merged])),
        RosPackageArchiveInfo(
            name = package_name,
            variant = variant,
            merged_tar = merged,
            transitive_merged_tars = depset([merged], transitive = [d.transitive_merged_tars for d in dep_archives]),
            system_packages = depset(transitive = [system_rt] + [d.system_packages for d in dep_archives]),
        ),
    ]

_ros_package_archive = rule(
    implementation = _ros_package_archive_impl,
    attrs = {
        "cpu": attr.string(mandatory = True, values = ["aarch64", "x86_64"]),
        "deps": attr.label_list(
            aspects = [_package_deps_aspect],
            doc = "The ament_package's `deps` and the targets it installs, whose needs become the package's dependencies.",
        ),
        "package": attr.label(mandatory = True, providers = [PackageFilesInfo], doc = "The ament_package target."),
        "package_xml": attr.label(allow_single_file = True, mandatory = True),
        "ros_package_deps": attr.label_list(
            providers = [RosPackageArchiveInfo],
            doc = "The ros_package_archive targets of the ROS packages this one depends on (for images).",
        ),
        "source": attr.string(mandatory = True, values = SOURCES.keys()),
        "variant": attr.string(default = "runtime", values = ["runtime", "dev", "all"]),
        # Only set for rpm sources, so that debs and bcr don't build rpmbuild.
        "rpm_macros_in": attr.label(allow_single_file = True),
        "rpm_rpmrc_in": attr.label(allow_single_file = True),
        "rpmbuild": attr.label(executable = True, cfg = "exec"),
        "_tool": attr.label(default = "//packaging:ros_pkg", executable = True, cfg = "exec"),
    },
    provides = [RosPackageArchiveInfo],
)

def _ros_package_set_impl(ctx):
    source = SOURCES[ctx.attr.source]
    arch = _ARCH[source.format][ctx.attr.cpu]
    variant = ctx.attr.variant

    packages = depset(transitive = [d[_PackageDepsInfo].packages for d in ctx.attr.deps]).to_list()
    seen = {}
    outputs = []
    manifest_lines = []
    for pkg in packages:
        if pkg.name in seen:
            continue
        seen[pkg.name] = True
        out_dir = ctx.actions.declare_directory(ctx.label.name + "/" + pkg.name)
        system_deps = list(pkg.system_dev) if variant == "dev" else (source.base_depends + list(pkg.system_runtime))
        _run_package_action(
            ctx = ctx,
            source = source,
            arch = arch,
            variant = variant,
            package_name = pkg.name,
            package_xml = pkg.package_xml,
            dest_src_items = pkg.files,
            ros_names = list(pkg.ros_deps),
            system_deps = system_deps,
            vendored_deps = list(pkg.vendored),
            out_dir = out_dir,
            merged_tar = None,
            manifest_name = ctx.label.name + "_manifests/" + pkg.name + "_files.json",
        )
        outputs.append(out_dir)
        manifest_lines.append(pkg.name)

    manifest_file = ctx.actions.declare_file(ctx.label.name + ".packages.txt")
    ctx.actions.write(manifest_file, "\n".join(sorted(manifest_lines)) + "\n")
    return [
        DefaultInfo(files = depset(outputs)),
        OutputGroupInfo(manifest = depset([manifest_file])),
    ]

_ros_package_set = rule(
    implementation = _ros_package_set_impl,
    attrs = {
        "cpu": attr.string(mandatory = True, values = ["aarch64", "x86_64"]),
        "deps": attr.label_list(
            aspects = [_package_deps_aspect],
            doc = "Root ament_package targets (e.g. @desktop_full//:ament_package).",
        ),
        "source": attr.string(mandatory = True, values = SOURCES.keys()),
        "variant": attr.string(default = "runtime", values = ["runtime", "dev", "all"]),
        "rpm_macros_in": attr.label(allow_single_file = True),
        "rpm_rpmrc_in": attr.label(allow_single_file = True),
        "rpmbuild": attr.label(executable = True, cfg = "exec"),
        "_tool": attr.label(default = "//packaging:ros_pkg", executable = True, cfg = "exec"),
    },
)

def _source_select(fn):
    return select(dict(
        [("@rosdep//:" + s, fn(s)) for s in _OS_SOURCES],
        **{"//conditions:default": fn("bcr")}
    ))

def _rpm_select(label):
    return select(dict(
        [("@rosdep//:" + s, label) for s in SOURCES if SOURCES[s].format == "rpm"],
        **{"//conditions:default": None}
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
    """Runtime (`:<name>`) and development (`:<name>_dev`) binary packages (.deb, .rpm, or bcr .tar).

    Args:
        name: runtime target name (the matching dev package is `<name>_dev`).
        package: the ament_package target.
        package_xml: the package.xml (name, version, description, maintainer, license).
        deps: targets whose needs (other ament_package targets, system
            libraries, vendored rosdep-* proxies) become dependencies; defaults
            to `package` itself, whose `deps` and installed libraries the aspect walks.
        ros_package_deps: ros_package_archive targets of ROS packages to stack
            under this one in images (their packages must exist the same way).
        **kwargs: common attributes (visibility, tags, ...).
    """
    common = dict(
        cpu = _CPU,
        deps = deps if deps != None else [package],
        package = package,
        package_xml = package_xml,
        rpm_macros_in = _rpm_select(Label("@rosdep_rpm_config//:macros.in")),
        rpm_rpmrc_in = _rpm_select(Label("@rosdep_rpm_config//:rpmrc.in")),
        rpmbuild = _rpm_select(Label("@rpm//:rpmbuild")),
        source = _source_select(lambda s: s),
        **kwargs
    )
    _ros_package_archive(
        name = name,
        variant = "runtime",
        ros_package_deps = ros_package_deps,
        **common
    )
    _ros_package_archive(
        name = name + "_dev",
        variant = "dev",
        ros_package_deps = [],
        **common
    )

def ros_package_set(name, deps, variant = "runtime", **kwargs):
    """Package every ament_package reachable from `deps` as .deb/.rpm/bcr .tar.

    Args:
        name: target name.
        deps: root ament_package targets (e.g. `["@desktop_full//:ament_package"]`).
        variant: `"runtime"` (default), `"dev"`, or `"all"`.
        **kwargs: common attributes (visibility, tags, ...).
    """
    _ros_package_set(
        name = name,
        cpu = _CPU,
        deps = deps,
        rpm_macros_in = _rpm_select(Label("@rosdep_rpm_config//:macros.in")),
        rpm_rpmrc_in = _rpm_select(Label("@rosdep_rpm_config//:rpmrc.in")),
        rpmbuild = _rpm_select(Label("@rpm//:rpmbuild")),
        source = _source_select(lambda s: s),
        variant = variant,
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
    others). Then a layer of the ROS packages (merged into /opt/ros/<distro>,
    runtime-only by default since `:pkg` is the runtime archive) and one with
    setup.sh.
    `bazel run :<name>_load` loads it into a local Docker/Podman/containerd.

    Args:
        name: target name.
        packages: ros_package_archive targets to install (default `[":pkg"]`, runtime-only).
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
