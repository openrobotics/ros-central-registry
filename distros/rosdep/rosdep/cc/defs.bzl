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
        "dynamic_only": "depset of LibraryToLink: shared libraries these link that aren't a dynamic_dep (see _dynamic_only).",
        "runfiles": "depset of File: the shared libraries' runfiles.",
        "runfiles_trees": "runfiles: the same, with their symlinks (the ament index entries a library's `data` brings).",
    },
)

def _dynamic_only(rule_attr):
    """
    The shared libraries a cc_shared_library links through its `deps` rather
    than its `dynamic_deps`: a system library (rosdep_system_library) or a
    cc_dynamic_facade, which offer no objects, only a shared library. The
    library records them as needed, so whatever links it has to link them too.
    """
    libraries = []
    for dep in getattr(rule_attr, "deps", []):
        if CcInfo not in dep:
            continue
        for linker_input in dep[CcInfo].linking_context.linker_inputs.to_list():
            for library in linker_input.libraries:
                if library.dynamic_library and not library.static_library and not library.pic_static_library:
                    libraries.append(library)
    return libraries

def _collect_aspect_impl(target, ctx):
    direct = [target[CcSharedLibraryInfo]] if CcSharedLibraryInfo in target else []
    deps = [d for d in getattr(ctx.rule.attr, "dynamic_deps", []) if CollectedCcSharedLibraryInfo in d]
    dynamic_only = _dynamic_only(ctx.rule.attr) if CcSharedLibraryInfo in target else []
    direct_runfiles = []
    trees = [d[CollectedCcSharedLibraryInfo].runfiles_trees for d in deps]
    if CcSharedLibraryInfo in target and DefaultInfo in target and target[DefaultInfo].default_runfiles:
        direct_runfiles.append(target[DefaultInfo].default_runfiles.files)
        trees.append(target[DefaultInfo].default_runfiles)

        # cc_shared_library's runfiles hold its own library and its
        # dynamic_deps' runfiles, but not the `data` of the libraries it links
        # in through `deps`: an ament index entry a cc_library needs at run
        # time (a plugin's base package, say) would stop there. Carry it on.
        for dep in getattr(ctx.rule.attr, "deps", []):
            if DefaultInfo in dep and dep[DefaultInfo].default_runfiles:
                trees.append(dep[DefaultInfo].default_runfiles)
    return [CollectedCcSharedLibraryInfo(
        runfiles_trees = ctx.runfiles().merge_all(trees),
        cc_shared_library_info = depset(direct, transitive = [d[CollectedCcSharedLibraryInfo].cc_shared_library_info for d in deps]),
        runfiles = depset(transitive = direct_runfiles + [d[CollectedCcSharedLibraryInfo].runfiles for d in deps]),
        dynamic_only = depset(dynamic_only, transitive = [d[CollectedCcSharedLibraryInfo].dynamic_only for d in deps]),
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
    trees = []
    dynamic_only = []
    for dep in dynamic_deps:
        if CollectedCcSharedLibraryInfo in dep:
            infos.append(dep[CollectedCcSharedLibraryInfo].cc_shared_library_info)
            runfiles.append(dep[CollectedCcSharedLibraryInfo].runfiles)
            trees.append(dep[CollectedCcSharedLibraryInfo].runfiles_trees)
            dynamic_only.append(dep[CollectedCcSharedLibraryInfo].dynamic_only)
        elif CcSharedLibraryInfo in dep:
            infos.append(depset([dep[CcSharedLibraryInfo]]))
            if DefaultInfo in dep and dep[DefaultInfo].default_runfiles:
                runfiles.append(dep[DefaultInfo].default_runfiles.files)
                trees.append(dep[DefaultInfo].default_runfiles)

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
    seen = {lib.dynamic_library.path: True for lib in libraries if lib.dynamic_library}
    for library in depset(transitive = dynamic_only).to_list():
        if library.dynamic_library.path not in seen:
            seen[library.dynamic_library.path] = True
            libraries.append(library)
            shared_files.append(library.dynamic_library)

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
        # With the libraries' runfiles as trees, not only as files: what a
        # library's `data` puts at a place in the runfiles (an ament index
        # entry is a symlink there) has to reach the binary that links it.
        DefaultInfo(files = all_runfiles, runfiles = ctx.runfiles(transitive_files = all_runfiles).merge_all(trees)),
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

def _cc_dynamic_facade_impl(ctx):
    library = ctx.attr.library[CcInfo]
    if CcSharedLibraryInfo not in ctx.attr.shared:
        # Nothing to link (a header-only system library).
        return [DefaultInfo(), library]
    shared = ctx.attr.shared[CcSharedLibraryInfo]
    linker_inputs = [shared.linker_input] + [dep.linker_input for dep in shared.dynamic_deps.to_list()]
    return [
        DefaultInfo(runfiles = ctx.attr.shared[DefaultInfo].default_runfiles),
        CcInfo(
            compilation_context = library.compilation_context,
            linking_context = cc_common.create_linking_context(linker_inputs = depset(linker_inputs)),
        ),
    ]

cc_dynamic_facade = rule(
    implementation = _cc_dynamic_facade_impl,
    doc = """A library's headers with a shared library to link, instead of its objects.

A rosdep proxy offers a library twice: a cc_library facade to compile against
(`foo_library`) and one shared library to link (`foo`), which a package names
in `deps` and `dynamic_deps`. Code that only has `deps` (a vendored BCR
module's own BUILD files) would link the library's objects into every shared
library it builds. This target gives it the headers of `library` and links
`shared`, so the library still exists once per process, as it does when a
distribution provides it.""",
    attrs = {
        "library": attr.label(mandatory = True, providers = [CcInfo], doc = "The cc_library facade: its headers and defines."),
        "shared": attr.label(mandatory = True, doc = "The shared library to link (a cc_shared_library, or a system library)."),
    },
    provides = [CcInfo],
)
