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

"""Rules rosdep proxies use for system (OS-provided) dependency sources: C/C++ and Python."""

load("@rules_cc//cc:find_cc_toolchain.bzl", "find_cc_toolchain", "use_cc_toolchain")
load("@rules_cc//cc/common:cc_common.bzl", "cc_common")
load("@rules_cc//cc/common:cc_info.bzl", "CcInfo")
load("@rules_cc//cc/common:cc_shared_library_info.bzl", "CcSharedLibraryInfo")
load("@rules_python//python:py_info.bzl", "PyInfo")

RosdepSystemInfo = provider(
    doc = "System packages a target needs when built against a system dependency source.",
    fields = {
        "runtime_packages": "depset of system package names, e.g. 'libtinyxml2-11', for runtime Depends:/Requires:",
        "dev_packages": "depset of system dev package names, e.g. 'libtinyxml2-dev', for -dev Depends:/Requires:",
        "runtime_data": "depset of File: runtime OS package payloads (data.tar.* / package.rpm) for image layers.",
    },
)

RosdepBcrBundleInfo = provider(
    doc = "Explicit FHS runtime/dev assets contributed by a rosdep-* proxy under bcr (Tier 2).",
    fields = {
        "files": "depset of struct(dest = <relpath under prefix>, file = File): runtime assets.",
        "dev_files": "depset of struct(dest = <relpath under prefix>, file = File): dev assets.",
    },
)

def _rosdep_bcr_bundle_impl(ctx):
    rt = []
    for target, dest in ctx.attr.files.items():
        for f in target.files.to_list():
            rt.append(struct(dest = dest, file = f))
    dev = []
    for target, dest in ctx.attr.dev_files.items():
        for f in target.files.to_list():
            dev.append(struct(dest = dest, file = f))
    return [
        RosdepBcrBundleInfo(
            files = depset(rt),
            dev_files = depset(dev),
        ),
    ]

rosdep_bcr_bundle = rule(
    implementation = _rosdep_bcr_bundle_impl,
    doc = "Attaches explicit FHS runtime/dev assets (e.g. Qt plugins, qt.conf, share/ data) to a bcr rosdep proxy.",
    attrs = {
        "files": attr.label_keyed_string_dict(
            allow_files = True,
            doc = "Mapping of Label -> destination path relative to <prefix>/ (runtime).",
        ),
        "dev_files": attr.label_keyed_string_dict(
            allow_files = True,
            doc = "Mapping of Label -> destination path relative to <prefix>/ (dev).",
        ),
    },
    provides = [RosdepBcrBundleInfo],
)

def _repo_root(f):
    # external/<repo>/usr/include/foo.h -> external/<repo>; works for both
    # source files and files under bazel-out.
    root = f.owner.workspace_root
    return (f.root.path + "/" + root) if f.root.path else root

def _soname_file(files, name, allow_missing = False):
    # The runtime package ships libfoo.so.N (the soname, what DT_NEEDED will
    # record) and often libfoo.so.N.M.P beside it; link the soname.
    prefix = "lib{}.so.".format(name)
    matches = sorted([f for f in files if f.basename.startswith(prefix)], key = lambda f: len(f.basename))
    if not matches:
        # Some libraries carry their API version in the name, which differs
        # between distributions: `OpenEXR` is libOpenEXR-3_1.so.30 on one and
        # libOpenEXR-3_3.so.32 on another.
        versioned = "lib{}-".format(name)
        matches = sorted([
            f
            for f in files
            if f.basename.startswith(versioned) and ".so." in f.basename and f.basename[len(versioned)].isdigit()
        ], key = lambda f: len(f.basename))
    if not matches:
        # Unversioned or API-versioned sonames (e.g. liblua-5.1.so on Fedora/RHEL,
        # liblua5.1.so.0 on Debian/Ubuntu when library name is "lua").
        plain = "lib{}.so".format(name)
        bare = "lib{}".format(name)
        matches = sorted([
            f
            for f in files
            if f.basename == plain or (
                f.basename.startswith(bare) and
                len(f.basename) > len(bare) and
                (f.basename[len(bare)] == "-" or f.basename[len(bare)].isdigit()) and
                (f.basename.endswith(".so") or ".so." in f.basename)
            )
        ], key = lambda f: len(f.basename))
    if not matches:
        if allow_missing:
            return None
        fail("no {}* among {}".format(prefix, [f.short_path for f in files]))
    return matches[0]

def _rosdep_system_library_impl(ctx):
    cc_toolchain = find_cc_toolchain(ctx)
    feature_configuration = cc_common.configure_features(
        ctx = ctx,
        cc_toolchain = cc_toolchain,
        requested_features = ctx.features,
        unsupported_features = ctx.disabled_features,
    )

    hdrs = ctx.files.hdrs
    roots = {}
    multiarch_inc = {}
    include_subdirs = [
        inc[len("usr/include/"):]
        for inc in ctx.attr.includes
        if inc.startswith("usr/include/") and len(inc) > len("usr/include/")
    ]
    nested_include_markers = (
        "/numpy/_core/include/",
        "/numpy/core/include/",
        "/nanobind/include/",
    )
    for f in hdrs:
        root = _repo_root(f)
        roots[root] = True

        # Debian/Ubuntu multiarch headers live under usr/include/<triplet>/.
        idx = f.path.find("/usr/include/")
        if idx >= 0:
            rest = f.path[idx + len("/usr/include/"):]
            first = rest.split("/", 1)[0]
            if first.endswith("-linux-gnu"):
                multiarch_inc[root + "/usr/include/" + first] = True
                for sub in include_subdirs:
                    if rest.startswith(first + "/" + sub + "/"):
                        multiarch_inc[root + "/usr/include/" + first + "/" + sub] = True

        # Arch-specific config headers (e.g. glibconfig.h, dbus-arch-deps.h) live
        # under usr/lib/<triplet>/<pkg>/include (Debian/Ubuntu) or
        # usr/lib64/<pkg>/include (Fedora/RHEL).
        for sub in include_subdirs:
            rpm_marker = "/usr/lib64/" + sub + "/include/"
            if rpm_marker in f.path:
                multiarch_inc[root + "/usr/lib64/" + sub + "/include"] = True
            lib_idx = f.path.find("/usr/lib/")
            if lib_idx >= 0:
                lib_rest = f.path[lib_idx + len("/usr/lib/"):]
                triplet, sep, after = lib_rest.partition("/")
                if sep and triplet.endswith("-linux-gnu") and after.startswith(sub + "/include/"):
                    multiarch_inc[root + "/usr/lib/" + triplet + "/" + sub + "/include"] = True

        # Python/C++ packages that ship headers under site-packages/dist-packages
        # or usr/share (e.g. numpy, nanobind).
        for marker in nested_include_markers:
            m_idx = f.path.find(marker)
            if m_idx >= 0:
                multiarch_inc[f.path[:m_idx + len(marker) - 1]] = True

        # wxWidgets places wx/setup.h under usr/lib/<triplet>/wx/include/<cfg>/
        # (Debian/Ubuntu) or usr/lib64/wx/include/<cfg>/ (Fedora/RHEL).
        if f.path.endswith("/wx/setup.h"):
            multiarch_inc[f.path[:-len("/wx/setup.h")]] = True
    system_includes = [root + "/" + inc for root in roots for inc in ctx.attr.includes] + sorted(multiarch_inc.keys())

    compile_srcs = []
    compile_hdrs = []
    compile_includes = []
    if ctx.attr.compile_src_basenames:
        wanted = {b: True for b in ctx.attr.compile_src_basenames}
        for f in ctx.files.compile_src_files:
            if f.basename in wanted:
                compile_srcs.append(f)
                compile_includes.append(f.dirname)
            elif f.extension in ("h", "hh", "hpp", "hxx", "inl", "cpp", "cc", "c"):
                compile_hdrs.append(f)
        if not compile_srcs:
            fail("no {} among compile_src_files".format(ctx.attr.compile_src_basenames))

    # Compiled with no sources (unless compile_src_basenames is set, e.g.
    # nanobind's nb_combined.cpp), to get a compilation context that carries
    # a module map: packages built with layering_check (the Gazebo modules)
    # reject headers from a dependency that has none. The headers are textual,
    # so a toolchain with header modules never compiles the system's headers.
    compilation_context, compilation_outputs = cc_common.compile(
        name = ctx.label.name,
        actions = ctx.actions,
        feature_configuration = feature_configuration,
        cc_toolchain = cc_toolchain,
        srcs = compile_srcs,
        textual_hdrs = hdrs + compile_hdrs,
        includes = compile_includes,
        system_includes = system_includes,
        defines = ctx.attr.defines,
        compilation_contexts = [d[CcInfo].compilation_context for d in ctx.attr.deps],
    )

    libs = ctx.files.shared_libraries
    libs_by_name = {f.basename: f for f in libs}
    libraries_to_link = []
    if compile_srcs:
        _, linking_outputs = cc_common.create_linking_context_from_compilation_outputs(
            name = ctx.label.name,
            actions = ctx.actions,
            feature_configuration = feature_configuration,
            cc_toolchain = cc_toolchain,
            compilation_outputs = compilation_outputs,
            disallow_dynamic_library = True,
        )
        if linking_outputs.library_to_link:
            libraries_to_link.append(linking_outputs.library_to_link)
    for name in ctx.attr.libraries:
        so_file = _soname_file(libs, name, allow_missing = True)
        if so_file:
            libraries_to_link.append(cc_common.create_library_to_link(
                actions = ctx.actions,
                feature_configuration = feature_configuration,
                cc_toolchain = cc_toolchain,
                dynamic_library = so_file,
            ))
        else:
            archive = libs_by_name.get("lib{}.a".format(name))
            if not archive:
                fail("no lib{}.so* or lib{}.a among {}".format(name, name, [f.short_path for f in libs]))
            libraries_to_link.append(cc_common.create_library_to_link(
                actions = ctx.actions,
                feature_configuration = feature_configuration,
                cc_toolchain = cc_toolchain,
                static_library = archive,
                alwayslink = ctx.attr.alwayslink,
            ))

    # Every shared library named lib<prefix>*, where the source has any: its
    # soname file, the shortest of libfoo.so.N and libfoo.so.N.M.P.
    by_library = {}
    for f in libs:
        stem, sep, _ = f.basename.partition(".so.")
        if "test" in stem or "mock" in stem:
            # Test helpers (Fedora's abseil-cpp-testing), some with a main().
            continue
        if sep and [p for p in ctx.attr.library_prefixes if stem.startswith("lib" + p)]:
            if stem not in by_library or len(f.basename) < len(by_library[stem].basename):
                by_library[stem] = f
    libraries_to_link += [
        cc_common.create_library_to_link(
            actions = ctx.actions,
            feature_configuration = feature_configuration,
            cc_toolchain = cc_toolchain,
            dynamic_library = by_library[stem],
        )
        for stem in sorted(by_library)
    ]
    statics = {f.basename: f for f in ctx.files.static_libraries}
    for name in ctx.attr.static_library_names:
        archive = statics.get("lib{}.a".format(name))
        if not archive:
            fail("no lib{}.a among {}".format(name, sorted(statics.keys())))
        libraries_to_link.append(cc_common.create_library_to_link(
            actions = ctx.actions,
            feature_configuration = feature_configuration,
            cc_toolchain = cc_toolchain,
            static_library = archive,
            alwayslink = ctx.attr.alwayslink,
        ))
    linker_input = cc_common.create_linker_input(
        owner = ctx.label,
        libraries = depset(libraries_to_link),
    )
    deps = [d[CcInfo] for d in ctx.attr.deps]
    cc_info = cc_common.merge_cc_infos(
        direct_cc_infos = [CcInfo(
            compilation_context = compilation_context,
            linking_context = cc_common.create_linking_context(linker_inputs = depset([linker_input])),
        )],
        cc_infos = deps,
    )

    shared = [lib.dynamic_library for lib in libraries_to_link if lib.dynamic_library]
    lib_symlinks = {
        "lib/" + f.basename: f
        for f in libs
        if f.extension == "so" or ".so." in f.basename
    }
    providers = [
        # Lets the target stand in for a cc_shared_library in `dynamic_deps`
        # (including header-only libraries like asio/boost.asio that are
        # cc_shared_library targets under bcr): anything depending on it links
        # the system library instead of building its own copy.
        CcSharedLibraryInfo(
            dynamic_deps = depset(),
            exports = [str(ctx.label)],
            link_once_static_libs = [],
            linker_input = linker_input,
        ),
    ]
    return providers + [
        DefaultInfo(
            files = depset(shared),
            runfiles = ctx.runfiles(files = shared + libs, symlinks = lib_symlinks),
        ),
        cc_info,
        RosdepSystemInfo(
            runtime_packages = depset(
                ctx.attr.runtime_packages,
                transitive = [d[RosdepSystemInfo].runtime_packages for d in ctx.attr.deps if RosdepSystemInfo in d],
            ),
            dev_packages = depset(
                ctx.attr.dev_packages,
                transitive = [d[RosdepSystemInfo].dev_packages for d in ctx.attr.deps if RosdepSystemInfo in d],
            ),
            runtime_data = depset(
                ctx.files.runtime_data,
                transitive = [d[RosdepSystemInfo].runtime_data for d in ctx.attr.deps if RosdepSystemInfo in d],
            ),
        ),
    ]

_rosdep_system_library = rule(
    implementation = _rosdep_system_library_impl,
    doc = """A C/C++ library provided by system packages (see @rosdep//system_packages:extensions.bzl).

Provides CcInfo (headers and the shared libraries to link) and
CcSharedLibraryInfo, so a proxy can select it in place of both its
cc_library facade and its cc_shared_library.""",
    attrs = {
        "defines": attr.string_list(doc = "Preprocessor defines exported to dependents."),
        "deps": attr.label_list(providers = [CcInfo], doc = "Other system libraries this one's headers include."),
        "hdrs": attr.label_list(allow_files = True, doc = "Header files, usually a -dev package's :hdrs."),
        "includes": attr.string_list(
            default = ["usr/include"],
            doc = "Include directories, relative to the root of the repositories the headers come from.",
        ),
        "alwayslink": attr.bool(doc = "Link every object of the static libraries, as cc_library's alwayslink."),
        "compile_src_basenames": attr.string_list(doc = "Basenames of C/C++ sources to compile from compile_src_files (e.g. nanobind's nb_combined.cpp)."),
        "compile_src_files": attr.label_list(allow_files = True, doc = "Package :files targets containing sources to compile."),
        "libraries": attr.string_list(doc = "Shared (or static fallback) library names to link: 'tinyxml2' links libtinyxml2.so.N or libtinyxml2.a."),
        "library_prefixes": attr.string_list(doc = "Also link every shared library whose name starts with one of these, if the source has any: 'absl_' links each libabsl_*.so.N (what a libprotobuf built against Abseil needs beside it)."),
        "static_library_names": attr.string_list(doc = "Static library names to link: 'gtest' links libgtest.a."),
        "static_libraries": attr.label_list(allow_files = True, doc = "Static libraries, usually a -dev package's :libs."),
        "dev_packages": attr.string_list(doc = "System packages that provide the headers/dev files (derived from hdrs if omitted)."),
        "runtime_data": attr.label_list(allow_files = True, doc = "Transitive runtime OS package payloads (:runtime_data) for container images."),
        "runtime_packages": attr.string_list(doc = "System packages that provide the libraries at runtime."),
        "shared_libraries": attr.label_list(allow_files = True, doc = "Shared libraries, usually a runtime package's :libs."),
    },
    fragments = ["cpp"],
    # Advertising CcInfo lets rules_cc's graph_structure_aspect visit this
    # target. Without it, binaries with dynamic_deps drop our static
    # libraries from the link (no graph node is found for their owner).
    provides = [CcInfo, RosdepSystemInfo],
    toolchains = use_cc_toolchain(),
)

def _derive_runtime_data(labels):
    """Derive @rosdep_<os>//<pkg>:runtime_data targets from :libs/:files labels."""
    if type(labels) != "list":
        return []
    seen = {}
    for lbl in labels:
        if type(lbl) == "string" and lbl.startswith("@rosdep_") and "//" in lbl and ":" in lbl:
            repo_and_pkg = lbl.rsplit(":", 1)[0]
            if not repo_and_pkg.endswith("//"):
                seen[repo_and_pkg + ":runtime_data"] = True
    return sorted(seen.keys())

def rosdep_system_library(name, hdrs = [], shared_libraries = [], dev_packages = None, runtime_data = None, **kwargs):
    """A C/C++ library provided by system packages; derives dev_packages and runtime_data if omitted."""
    if dev_packages == None and type(hdrs) == "list":
        seen = {}
        for h in hdrs:
            if type(h) == "string" and "//" in h and h.endswith(":hdrs"):
                pkg = h.split("//", 1)[1].rsplit(":", 1)[0]
                if pkg:
                    seen[pkg] = True
        dev_packages = sorted(seen.keys())
    _rosdep_system_library(
        name = name,
        hdrs = hdrs,
        shared_libraries = shared_libraries,
        dev_packages = dev_packages if dev_packages != None else [],
        runtime_data = runtime_data if runtime_data != None else _derive_runtime_data(shared_libraries),
        **kwargs
    )

def _site_packages(files):
    """The runfiles paths of the site-packages/dist-packages directories `files` live in."""
    dirs = {}
    for f in files:
        path = f.short_path  # ../<repo>/usr/lib/python3/dist-packages/yaml/__init__.py
        for marker in ("/dist-packages/", "/site-packages/"):
            i = path.find(marker)
            if i >= 0:
                d = path[:i + len(marker) - 1]
                dirs[d[len("../"):] if d.startswith("../") else d] = True
    return sorted(dirs.keys())

def _rosdep_system_py_library_impl(ctx):
    files = ctx.files.srcs
    imports = _site_packages(files)
    if not imports:
        fail("{}: no site-packages or dist-packages directory among srcs".format(ctx.label))
    deps = [d[PyInfo] for d in ctx.attr.deps if PyInfo in d]
    lib_symlinks = {}
    for f in ctx.files.data:
        if f.extension == "so" or ".so." in f.basename:
            lib_symlinks["lib/" + f.basename] = f
    runfiles = ctx.runfiles(files = files + ctx.files.data, symlinks = lib_symlinks)
    for d in ctx.attr.deps + ctx.attr.data:
        runfiles = runfiles.merge(d[DefaultInfo].default_runfiles)
    return [
        DefaultInfo(files = depset(files), runfiles = runfiles),
        PyInfo(
            transitive_sources = depset(
                [f for f in files if f.extension == "py"],
                transitive = [d.transitive_sources for d in deps],
            ),
            imports = depset(imports, transitive = [d.imports for d in deps]),
            uses_shared_libraries = any([f.extension == "so" or ".so." in f.basename for f in files]),
        ),
        RosdepSystemInfo(
            runtime_packages = depset(
                ctx.attr.runtime_packages,
                transitive = [d[RosdepSystemInfo].runtime_packages for d in ctx.attr.deps if RosdepSystemInfo in d],
            ),
            dev_packages = depset(
                transitive = [d[RosdepSystemInfo].dev_packages for d in ctx.attr.deps if RosdepSystemInfo in d],
            ),
            runtime_data = depset(
                ctx.files.runtime_data,
                transitive = [d[RosdepSystemInfo].runtime_data for d in ctx.attr.deps if RosdepSystemInfo in d],
            ),
        ),
    ]

_rosdep_system_py_library = rule(
    implementation = _rosdep_system_py_library_impl,
    doc = """A Python package provided by a system package (see @rosdep//system_packages:extensions.bzl).

Puts the package's site-packages (Fedora/RHEL) or dist-packages (Debian/Ubuntu)
directory on the import path, so py_library/py_binary/py_test can depend on it
like any pip requirement. The platform's Python version must match the one the
distribution built the package for (each dependency source's platform sets it).""",
    attrs = {
        "data": attr.label_list(allow_files = True, doc = "Other runtime files, e.g. shared libraries its extensions load."),
        "deps": attr.label_list(doc = "Python packages this one imports."),
        "runtime_data": attr.label_list(allow_files = True, doc = "Transitive runtime OS package payloads (:runtime_data) for container images."),
        "runtime_packages": attr.string_list(doc = "System packages that provide it at runtime."),
        "srcs": attr.label_list(allow_files = True, mandatory = True, doc = "The package's files, usually a system package's :files."),
    },
)

def rosdep_system_py_library(name, srcs = [], data = [], runtime_data = None, **kwargs):
    """A Python package provided by system packages; derives runtime_data from srcs/data if omitted."""
    _rosdep_system_py_library(
        name = name,
        srcs = srcs,
        data = data,
        runtime_data = runtime_data if runtime_data != None else _derive_runtime_data(
            (srcs if type(srcs) == "list" else []) + (data if type(data) == "list" else []),
        ),
        **kwargs
    )

def _rloc(ctx, f):
    """Runfiles-relative path (same convention as Bazel's rlocationpath)."""
    sp = f.short_path
    if sp.startswith("../"):
        return sp[len("../"):]
    return ctx.workspace_name + "/" + sp

def _rosdep_system_tool_impl(ctx):
    tool_name = ctx.attr.tool
    tool_file = None
    for f in ctx.files.files:
        if f.basename == tool_name and ("/libexec/" in f.path or "/bin/" in f.path):
            tool_file = f
            break
    if not tool_file:
        for f in ctx.files.files:
            if f.basename == tool_name:
                tool_file = f
                break
    if not tool_file:
        fail("{}: no executable named '{}' among files".format(ctx.label, tool_name))

    ld_file = None
    for f in ctx.files.ld_files:
        if f.basename.startswith("ld-linux") and ".so" in f.basename:
            ld_file = f
            break
    if not ld_file:
        fail("{}: no ld-linux*.so* among ld_files".format(ctx.label))

    lib_dirs_rloc = {}
    lib_dirs_exec = {}
    lib_files = []
    for f in ctx.files.libs:
        if f.extension == "so" or ".so." in f.basename:
            lib_files.append(f)
            rl = _rloc(ctx, f)
            lib_dirs_rloc[rl.rsplit("/", 1)[0]] = True
            lib_dirs_exec[f.dirname] = True

    wrapper = ctx.actions.declare_file(ctx.label.name + ".sh")
    lib_path_rloc = ":".join(['"$RF/' + d + '"' for d in sorted(lib_dirs_rloc.keys())])
    lib_path_exec = ":".join(['"$ER/' + d + '"' for d in sorted(lib_dirs_exec.keys())])
    ctx.actions.write(
        output = wrapper,
        is_executable = True,
        content = """#!/bin/sh
set -eu
if [ -d "${{0}}.runfiles" ]; then
    RF="${{0}}.runfiles"
    exec "$RF/{ld_rloc}" --library-path {lib_path_rloc} "$RF/{tool_rloc}" "$@"
elif [ -n "${{RUNFILES_DIR:-}}" ] && [ -d "${{RUNFILES_DIR}}" ]; then
    RF="${{RUNFILES_DIR}}"
    exec "$RF/{ld_rloc}" --library-path {lib_path_rloc} "$RF/{tool_rloc}" "$@"
else
    case "$0" in
        */bazel-out/*) ER="${{0%/bazel-out/*}}" ;;
        *) ER="." ;;
    esac
    exec "$ER/{ld_exec}" --library-path {lib_path_exec} "$ER/{tool_exec}" "$@"
fi
""".format(
            ld_rloc = _rloc(ctx, ld_file),
            lib_path_rloc = lib_path_rloc,
            tool_rloc = _rloc(ctx, tool_file),
            ld_exec = ld_file.path,
            lib_path_exec = lib_path_exec,
            tool_exec = tool_file.path,
        ),
    )
    runfiles = ctx.runfiles(files = [tool_file, ld_file] + lib_files)
    return [
        DefaultInfo(
            executable = wrapper,
            files = depset([wrapper]),
            runfiles = runfiles,
        ),
    ]

rosdep_system_tool = rule(
    implementation = _rosdep_system_tool_impl,
    executable = True,
    doc = """Runs an unpacked system package executable (e.g. Qt's moc/uic/rcc) via its own
locked dynamic linker (ld-linux) and --library-path, so it runs hermetically on any Linux host
regardless of host glibc version.""",
    attrs = {
        "files": attr.label_list(allow_files = True, mandatory = True, doc = "Package :files containing the tool binary."),
        "ld_files": attr.label_list(allow_files = True, mandatory = True, doc = "libc6/glibc :files containing ld-linux*.so*."),
        "libs": attr.label_list(allow_files = True, mandatory = True, doc = "Shared library :libs targets in the tool's closure."),
        "tool": attr.string(mandatory = True, doc = "Basename of the executable to invoke (e.g. 'moc', 'uic', 'rcc')."),
    },
)
