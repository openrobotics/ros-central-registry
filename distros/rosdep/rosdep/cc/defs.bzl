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

"""C/C++ rules every package and proxy may use: how shared libraries are linked.

`collect_transitive_dynamic_deps` gathers the cc_shared_library targets a
binary or test links against, together with every shared library they in turn
link against, into one target for `dynamic_deps`. That keeps one copy of each
library per process (no ODR violations; LGPL libraries stay replaceable).

Under `--@rosdep//:linkage=static` (`--config=portable`) it collects nothing,
so binaries link everything statically instead.

`cc_public_headers` lets proxies republish a library's headers under another
include path.
"""

load("@bazel_skylib//rules:common_settings.bzl", "BuildSettingInfo")
load("@rules_cc//cc/common:cc_common.bzl", "cc_common")
load("@rules_cc//cc/common:cc_info.bzl", "CcInfo")
load("@rules_cc//cc/common:cc_shared_library_info.bzl", "CcSharedLibraryInfo")

CollectedCcSharedLibraryInfo = provider(
    doc = "The CcSharedLibraryInfo of a cc_shared_library and of every shared library it links against.",
    fields = {
        "cc_shared_library_info": "depset of CcSharedLibraryInfo.",
        "runfiles": "depset of File: the shared libraries' runfiles.",
    },
)

def _collect_aspect_impl(target, ctx):
    direct = [target[CcSharedLibraryInfo]] if CcSharedLibraryInfo in target else []
    deps = [d for d in getattr(ctx.rule.attr, "dynamic_deps", []) if CollectedCcSharedLibraryInfo in d]
    direct_runfiles = []
    if CcSharedLibraryInfo in target and DefaultInfo in target and target[DefaultInfo].default_runfiles:
        direct_runfiles.append(target[DefaultInfo].default_runfiles.files)
    return [CollectedCcSharedLibraryInfo(
        cc_shared_library_info = depset(direct, transitive = [d[CollectedCcSharedLibraryInfo].cc_shared_library_info for d in deps]),
        runfiles = depset(transitive = direct_runfiles + [d[CollectedCcSharedLibraryInfo].runfiles for d in deps]),
    )]

_collect_aspect = aspect(
    implementation = _collect_aspect_impl,
    attr_aspects = ["dynamic_deps"],
    provides = [CollectedCcSharedLibraryInfo],
)

def _collect_transitive_dynamic_deps_impl(ctx):
    static = ctx.attr._linkage[BuildSettingInfo].value == "static"
    dynamic_deps = [] if static else ctx.attr.dynamic_deps
    infos = []
    runfiles = []
    for dep in dynamic_deps:
        if CollectedCcSharedLibraryInfo in dep:
            infos.append(dep[CollectedCcSharedLibraryInfo].cc_shared_library_info)
            runfiles.append(dep[CollectedCcSharedLibraryInfo].runfiles)
        elif CcSharedLibraryInfo in dep:
            infos.append(depset([dep[CcSharedLibraryInfo]]))
            if DefaultInfo in dep and dep[DefaultInfo].default_runfiles:
                runfiles.append(dep[DefaultInfo].default_runfiles.files)

    # Every shared library reached, including each one's own dynamic_deps
    # closure, in the entry shape rules_cc's cc_shared_library uses for its
    # dynamic_deps, so a library reached both through this target and
    # directly compares equal and is deduplicated rather than tripping the
    # link-once check.
    all_infos = depset(transitive = infos, order = "topological").to_list()
    entries = depset(
        [
            struct(
                exports = info.exports,
                linker_input = info.linker_input,
                link_once_static_libs = info.link_once_static_libs,
            )
            for info in all_infos
        ],
        transitive = [info.dynamic_deps for info in all_infos],
        order = "topological",
    )

    libraries = []
    shared_files = []
    for entry in entries.to_list():
        if getattr(entry, "linker_input", None):
            libraries += entry.linker_input.libraries
            shared_files += [lib.dynamic_library for lib in entry.linker_input.libraries if lib.dynamic_library]

    # Libraries some shared libraries need at link time without exporting
    # them (e.g. a plugin's host), linked --as-needed.
    user_link_flags = []
    additional_inputs = []
    if dynamic_deps:
        paths = []
        for dep in ctx.attr.extra_link_deps:
            for li in dep[CcInfo].linking_context.linker_inputs.to_list():
                for lib in li.libraries:
                    if lib.dynamic_library:
                        paths.append(lib.dynamic_library.path)
                        additional_inputs.append(lib.dynamic_library)
                additional_inputs += li.additional_inputs
        if paths:
            user_link_flags = ["-Wl,--push-state,--as-needed"] + paths + ["-Wl,--pop-state"]

    all_runfiles = depset(shared_files, transitive = runfiles)
    return [
        CcSharedLibraryInfo(
            dynamic_deps = entries,
            exports = [],
            linker_input = cc_common.create_linker_input(
                owner = ctx.label,
                libraries = depset(libraries, order = "topological"),
                user_link_flags = depset(user_link_flags),
                additional_inputs = depset(additional_inputs),
            ),
            link_once_static_libs = [],
        ),
        DefaultInfo(files = all_runfiles, runfiles = ctx.runfiles(transitive_files = all_runfiles)),
    ]

_collect_transitive_dynamic_deps = rule(
    implementation = _collect_transitive_dynamic_deps_impl,
    attrs = {
        "dynamic_deps": attr.label_list(aspects = [_collect_aspect], providers = [CcSharedLibraryInfo]),
        "extra_link_deps": attr.label_list(providers = [CcInfo]),
        "_linkage": attr.label(default = Label("//:linkage")),
    },
    provides = [CcSharedLibraryInfo],
)

def collect_transitive_dynamic_deps(name, dynamic_deps = [], extra_link_deps = [], **kwargs):
    """One target for `dynamic_deps` with these shared libraries and everything they link against.

    Args:
        name: target name.
        dynamic_deps: cc_shared_library (or CcSharedLibraryInfo) targets.
        extra_link_deps: libraries to link --as-needed alongside them.
        **kwargs: common attributes (visibility, ...).
    """
    _collect_transitive_dynamic_deps(
        name = name,
        dynamic_deps = dynamic_deps,
        extra_link_deps = extra_link_deps,
        **kwargs
    )

def _cc_public_headers_impl(ctx):
    headers = []
    for dep in ctx.attr.deps:
        headers.extend(dep[CcInfo].compilation_context.direct_public_headers)
        headers.extend(dep[CcInfo].compilation_context.direct_textual_headers)
    if ctx.attr.prefix:
        # short_path of a file in an external repo is ../<repo>/<path>.
        headers = [h for h in headers if h.short_path.removeprefix("../").split("/", 1)[-1].startswith(ctx.attr.prefix)]
    if ctx.attr.extensions:
        headers = [h for h in headers if any([h.basename.endswith(e) for e in ctx.attr.extensions])]
    return [DefaultInfo(files = depset(headers))]

cc_public_headers = rule(
    implementation = _cc_public_headers_impl,
    doc = """The direct public headers of cc_library targets, as files.

Proxies use it to republish a BCR module's headers under the include path the
OS package installs them at (e.g. Eigen under `eigen3/`).""",
    attrs = {
        "deps": attr.label_list(providers = [CcInfo], mandatory = True),
        "prefix": attr.string(doc = "Only keep headers whose repository-relative path starts with this prefix."),
        "extensions": attr.string_list(doc = "Only keep headers with one of these file extensions (e.g. ['.hpp'])."),
    },
)
