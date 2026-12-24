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

"""Source-aware Qt 6 Bazel macros (bcr from-source via rules_qt, or OS system Qt6).

On --config=bcr (the default):
  - moc/uic/rcc come from @rules_qt (qt.compile) via @rosdep-qt6-base-dev//toolchains.
  - Qt6 libraries are linked dynamically via cc_shared_library (*_shared) collected
    automatically from QtSharedLibraryInfo, and QPA/image/implied plugins are linked.

On OS dependency sources (--config=ubuntu-resolute, ubuntu-noble, ubuntu-jammy,
debian-trixie, fedora-44, fedora-45, rhel-9, rhel-10):
  - moc/uic/rcc come from the OS's locked qt6-base-dev-tools / qt6-qtbase-devel
    packages via @rosdep-qt6-base-dev//toolchains (exact Qt version match, zero
    Qt C++ compilation).
  - Qt6 libraries are prebuilt system .so files provided by rosdep_system_library;
    no source-built Qt plugins or cc_shared_library dynamic_deps are added.
"""

load("@qt//:qt_internal_library.bzl", "QT_PLATFORM_COPTS", "QT_PLATFORM_DEFINES", "QT_SHARED_PLATFORM_LINKOPTS", "QtSharedLibraryInfo")
load("@rules_cc//cc:defs.bzl", "cc_binary", "cc_library", "cc_shared_library", "cc_test")
load("@rules_cc//cc/common:cc_common.bzl", "cc_common")
load("@rules_cc//cc/common:cc_info.bzl", "CcInfo")
load("@rules_cc//cc/common:cc_shared_library_hint_info.bzl", "CcSharedLibraryHintInfo")
load("@rules_cc//cc/common:cc_shared_library_info.bzl", "CcSharedLibraryInfo")

_QT_TOOLCHAIN_TYPE = Label("@rosdep-qt6-base-dev//toolchains:toolchain_type")
_BCR_COND = Label("@rosdep//:bcr")

_MOC_PLATFORM_DEFINES = select({
    Label("@platforms//os:linux"): ["__linux__", "__unix__"],
    Label("@platforms//os:macos"): ["__APPLE__", "__MACH__", "__unix__"],
    Label("@platforms//os:windows"): ["_WIN32", "_WIN64"],
    "//conditions:default": [],
})

def _moc_out_dir(target_name):
    return "_moc_" + target_name

def _moc_out_copts(moc_target):
    parts = [native.package_name()] if native.package_name() else []
    parts.append(_moc_out_dir(moc_target))
    rel = "/".join(parts)
    return ["-I$(GENDIR)/" + rel, "-I$(BINDIR)/" + rel]

def _moc_gen_impl(ctx):
    qt_tools = ctx.toolchains[_QT_TOOLCHAIN_TYPE].qt_tools
    moc = qt_tools.moc
    moc_files = qt_tools.moc_files

    inc_dirs = []
    seen_inc = {}
    defs = []
    seen_def = {}

    for d in ctx.attr.defines:
        if d not in seen_def:
            seen_def[d] = True
            defs.append("-D" + d)

    for opt in ctx.attr.copts:
        if opt.startswith("-D") and opt[2:] not in seen_def:
            seen_def[opt[2:]] = True
            defs.append(opt)
        elif opt.startswith("-I") and len(opt) > 2:
            p = opt[2:]
            if p not in seen_inc:
                seen_inc[p] = True
                inc_dirs.append(p)

    pkg_dir = ctx.label.package
    for inc in ctx.attr.includes:
        p = (pkg_dir + "/" + inc).strip("/") if inc != "." else pkg_dir
        if p and p not in seen_inc:
            seen_inc[p] = True
            inc_dirs.append(p)

    dep_hdrs = []
    for d in ctx.attr.deps:
        if CcInfo in d:
            cc = d[CcInfo].compilation_context
            dep_hdrs.append(cc.headers)
            for inc in cc.includes.to_list() + cc.system_includes.to_list() + cc.quote_includes.to_list():
                if inc not in seen_inc:
                    seen_inc[inc] = True
                    inc_dirs.append(inc)
            for df in cc.defines.to_list():
                if df not in seen_def:
                    seen_def[df] = True
                    defs.append("-D" + df)

    all_inputs = depset(
        direct = list(ctx.files.hdrs) + list(ctx.files.srcs) + list(ctx.files.other_hdrs),
        transitive = dep_hdrs,
    )

    out_dir = _moc_out_dir(ctx.label.name)
    hdr_outs = []
    src_outs = []

    for hdr in ctx.files.hdrs:
        stem = hdr.basename.rsplit(".", 1)[0]
        out = ctx.actions.declare_file(out_dir + "/moc_" + stem + ".cpp")
        hdr_outs.append(out)
        rsp = ctx.actions.declare_file(out_dir + "/moc_" + stem + ".rsp")
        rsp_lines = list(defs) + ["-I" + i for i in inc_dirs] + ["-o", out.path, hdr.path]
        ctx.actions.write(output = rsp, content = "\n".join(rsp_lines) + "\n")
        ctx.actions.run_shell(
            inputs = depset(direct = [rsp], transitive = [all_inputs]),
            outputs = [out],
            tools = depset(direct = [moc], transitive = [moc_files]),
            command = '"{moc}" "@{rsp}"'.format(moc = moc.path, rsp = rsp.path),
            mnemonic = "QtMoc",
            progress_message = "Running moc on header %s" % hdr.short_path,
        )

    for src in ctx.files.srcs:
        stem = src.basename.rsplit(".", 1)[0]
        out = ctx.actions.declare_file(out_dir + "/" + stem + ".moc")
        src_outs.append(out)
        rsp = ctx.actions.declare_file(out_dir + "/" + stem + ".moc.rsp")
        rsp_lines = list(defs) + ["-I" + i for i in inc_dirs] + ["-o", out.path, src.path]
        ctx.actions.write(output = rsp, content = "\n".join(rsp_lines) + "\n")
        ctx.actions.run_shell(
            inputs = depset(direct = [rsp], transitive = [all_inputs]),
            outputs = [out],
            tools = depset(direct = [moc], transitive = [moc_files]),
            command = '"{moc}" "@{rsp}"'.format(moc = moc.path, rsp = rsp.path),
            mnemonic = "QtMoc",
            progress_message = "Running moc on source %s" % src.short_path,
        )

    all_outs = hdr_outs + src_outs
    if ctx.attr.unity and hdr_outs:
        unity = ctx.actions.declare_file(out_dir + "/mocs_compilation.cpp")

        # Include every non-empty moc_*.cpp into a single unity TU.
        lines = [
            'echo "// Generated unity moc TU" > "{out}"'.format(out = unity.path),
        ]
        for f in hdr_outs:
            lines.append('if [ -s "{p}" ]; then echo \'#include "{b}"\' >> "{out}"; fi'.format(
                p = f.path,
                b = f.basename,
                out = unity.path,
            ))
        ctx.actions.run_shell(
            inputs = hdr_outs,
            outputs = [unity],
            command = "\n".join(lines),
            mnemonic = "QtMocUnity",
            progress_message = "Generating mocs_compilation.cpp for %s" % ctx.label.name,
        )
        return [
            DefaultInfo(files = depset([unity] + src_outs)),
            OutputGroupInfo(all_moc = depset(all_outs + [unity])),
        ]

    return [
        DefaultInfo(files = depset(all_outs)),
        OutputGroupInfo(all_moc = depset(all_outs)),
    ]

_moc_gen_rule = rule(
    implementation = _moc_gen_impl,
    attrs = {
        "copts": attr.string_list(),
        "defines": attr.string_list(),
        "deps": attr.label_list(),
        "hdrs": attr.label_list(allow_files = True),
        "includes": attr.string_list(),
        "other_hdrs": attr.label_list(allow_files = True),
        "srcs": attr.label_list(allow_files = True),
        "unity": attr.bool(default = True),
    },
    toolchains = [_QT_TOOLCHAIN_TYPE],
)

def _uic_gen_impl(ctx):
    qt_tools = ctx.toolchains[_QT_TOOLCHAIN_TYPE].qt_tools
    uic = qt_tools.uic
    ctx.actions.run_shell(
        inputs = [ctx.file.src],
        outputs = [ctx.outputs.out],
        tools = depset(direct = [uic], transitive = [qt_tools.uic_files]),
        command = 'LC_ALL=C.UTF-8 "{uic}" "{src}" -o "{out}"'.format(
            uic = uic.path,
            src = ctx.file.src.path,
            out = ctx.outputs.out.path,
        ),
        mnemonic = "QtUic",
        progress_message = "Running uic on %s" % ctx.file.src.short_path,
    )
    return [DefaultInfo(files = depset([ctx.outputs.out]))]

_uic_gen_rule = rule(
    implementation = _uic_gen_impl,
    attrs = {
        "out": attr.output(mandatory = True),
        "src": attr.label(allow_single_file = True, mandatory = True),
    },
    toolchains = [_QT_TOOLCHAIN_TYPE],
)

def _rcc_gen_impl(ctx):
    qt_tools = ctx.toolchains[_QT_TOOLCHAIN_TYPE].qt_tools
    rcc = qt_tools.rcc
    qrc = ctx.file.qrc
    ctx.actions.run_shell(
        inputs = [qrc] + list(ctx.files.data),
        outputs = [ctx.outputs.out],
        tools = depset(direct = [rcc], transitive = [qt_tools.rcc_files]),
        command = 'ROOT="$PWD" && cd "{d}" && "$ROOT/{rcc}" --name "{name}" --output "$ROOT/{out}" "{base}"'.format(
            d = qrc.dirname,
            rcc = rcc.path,
            name = ctx.attr.qrc_name,
            out = ctx.outputs.out.path,
            base = qrc.basename,
        ),
        mnemonic = "QtRcc",
        progress_message = "Running rcc on %s" % qrc.short_path,
    )
    return [DefaultInfo(files = depset([ctx.outputs.out]))]

_rcc_gen_rule = rule(
    implementation = _rcc_gen_impl,
    attrs = {
        "data": attr.label_list(allow_files = True),
        "out": attr.output(mandatory = True),
        "qrc": attr.label(allow_single_file = True, mandatory = True),
        "qrc_name": attr.string(mandatory = True),
    },
    toolchains = [_QT_TOOLCHAIN_TYPE],
)

def _moc_file_impl(ctx):
    qt_tools = ctx.toolchains[_QT_TOOLCHAIN_TYPE].qt_tools
    moc = qt_tools.moc
    ctx.actions.run_shell(
        inputs = [ctx.file.src],
        outputs = [ctx.outputs.out],
        tools = depset(direct = [moc], transitive = [qt_tools.moc_files]),
        command = '"{moc}" "{src}" -o "{out}"'.format(
            moc = moc.path,
            src = ctx.file.src.path,
            out = ctx.outputs.out.path,
        ),
        mnemonic = "QtMoc",
        progress_message = "Running moc on %s" % ctx.file.src.short_path,
    )
    return [DefaultInfo(files = depset([ctx.outputs.out]))]

qt_moc_file = rule(
    implementation = _moc_file_impl,
    attrs = {
        "out": attr.output(mandatory = True),
        "src": attr.label(allow_single_file = True, mandatory = True),
    },
    toolchains = [_QT_TOOLCHAIN_TYPE],
)

qt_rcc_file = _rcc_gen_rule

_CollectedQtSharedInfo = provider(
    doc = "Aggregated QtSharedLibraryInfo across transitive dependencies.",
    fields = {
        "dynamic_deps": "depset of dynamic_dep_entry structs in topological order.",
        "qt_lib_labels": "depset of Label of internal *_qt_lib targets.",
        "runfiles_files": "depset of runtime File artifacts.",
    },
)

def _qt_shared_aspect_impl(target, ctx):
    trans_dyn = []
    trans_rf = []
    trans_qt_libs = []

    if QtSharedLibraryInfo in target:
        info = target[QtSharedLibraryInfo]
        trans_dyn.append(info.dynamic_deps)
        trans_rf.append(info.runfiles_files)
        trans_qt_libs.append(info.qt_lib_labels)

    for attr_name in ("deps", "lib", "implementation_deps", "actual"):
        val = getattr(ctx.rule.attr, attr_name, None)
        if not val:
            continue
        for dep in (val if type(val) == type([]) else [val]):
            if type(dep) == "Target" and _CollectedQtSharedInfo in dep:
                ainfo = dep[_CollectedQtSharedInfo]
                trans_dyn.append(ainfo.dynamic_deps)
                trans_rf.append(ainfo.runfiles_files)
                trans_qt_libs.append(ainfo.qt_lib_labels)

    return [_CollectedQtSharedInfo(
        dynamic_deps = depset(transitive = trans_dyn, order = "topological"),
        runfiles_files = depset(transitive = trans_rf),
        qt_lib_labels = depset(transitive = trans_qt_libs, order = "topological"),
    )]

_qt_shared_aspect = aspect(
    implementation = _qt_shared_aspect_impl,
    attr_aspects = ["deps", "lib", "implementation_deps", "actual"],
    provides = [_CollectedQtSharedInfo],
)

def _qt_dynamic_deps_collector_impl(ctx):
    dyn_depsets = []
    rf_depsets = []
    qt_lib_depsets = []
    runfiles = ctx.runfiles()

    for dep in ctx.attr.dynamic_deps:
        info = dep[CcSharedLibraryInfo]
        entry = struct(
            exports = info.exports,
            linker_input = info.linker_input,
            link_once_static_libs = info.link_once_static_libs,
        )
        dyn_depsets.append(depset(direct = [entry], transitive = [info.dynamic_deps], order = "topological"))
        if dep[DefaultInfo].default_runfiles != None:
            runfiles = runfiles.merge(dep[DefaultInfo].default_runfiles)
        if dep[DefaultInfo].data_runfiles != None:
            runfiles = runfiles.merge(dep[DefaultInfo].data_runfiles)

    for dep in ctx.attr.deps + ctx.attr.qt_deps:
        if _CollectedQtSharedInfo in dep:
            ainfo = dep[_CollectedQtSharedInfo]
            dyn_depsets.append(ainfo.dynamic_deps)
            rf_depsets.append(ainfo.runfiles_files)
            qt_lib_depsets.append(ainfo.qt_lib_labels)

    raw_dyn_entries = depset(transitive = dyn_depsets, order = "topological").to_list()
    seen_dyn_owners = {}
    deduped_dyn_entries = []
    transitive_exports = {}
    for entry in raw_dyn_entries:
        owner_key = str(entry.linker_input.owner)
        if owner_key in seen_dyn_owners:
            continue
        seen_dyn_owners[owner_key] = True
        deduped_dyn_entries.append(entry)
        for exp in entry.exports:
            transitive_exports[exp] = True

    linker_input_owners = {}
    for dep in ctx.attr.deps:
        if CcInfo in dep:
            for li in dep[CcInfo].linking_context.linker_inputs.to_list():
                linker_input_owners[str(li.owner)] = li.owner

    active_exports = []
    seen_active = {}
    for lbl in depset(transitive = qt_lib_depsets, order = "topological").to_list():
        s = str(lbl)
        if s in transitive_exports and s in linker_input_owners and s not in seen_active:
            seen_active[s] = True
            active_exports.append(lbl)

    runfiles = runfiles.merge(ctx.runfiles(transitive_files = depset(transitive = rf_depsets)))

    return [
        DefaultInfo(runfiles = runfiles),
        CcInfo(),
        CcSharedLibraryInfo(
            dynamic_deps = depset(direct = deduped_dyn_entries, order = "topological"),
            exports = [],
            link_once_static_libs = [],
            linker_input = cc_common.create_linker_input(owner = ctx.label),
        ),
        CcSharedLibraryHintInfo(
            owners = [ctx.label],
            attributes = [],
        ),
    ]

_qt_dynamic_deps_collector = rule(
    implementation = _qt_dynamic_deps_collector_impl,
    attrs = {
        "deps": attr.label_list(aspects = [_qt_shared_aspect]),
        "dynamic_deps": attr.label_list(providers = [CcSharedLibraryInfo]),
        "qt_deps": attr.label_list(aspects = [_qt_shared_aspect]),
    },
    provides = [CcInfo, CcSharedLibraryInfo, CcSharedLibraryHintInfo],
)

_GUI_TARGET_NAMES = {
    "gui": True,
    "widgets": True,
    "printsupport": True,
    "opengl": True,
    "openglwidgets": True,
    "svg": True,
    "svgwidgets": True,
    "quick": True,
    "quickcontrols2": True,
    "quicktest": True,
    "multimedia": True,
    "multimediawidgets": True,
    "charts": True,
    "statemachine": True,
}

def _needs_gui_plugin(deps):
    if type(deps) != type([]):
        return False
    for dep in deps:
        s = str(dep)
        if "qt" not in s:
            continue
        target = s.rsplit(":", 1)[-1]
        if target in _GUI_TARGET_NAMES:
            return True
    return False

def _bcr_gui_plugins():
    """Returns flat select()s of QPA/image plugins (no-op aliases on OS sources)."""
    return select({
        _BCR_COND: [
            Label("@rosdep-qt6-base-dev//:offscreen"),
            Label("@rosdep-qt6-base-dev//:qgif"),
            Label("@rosdep-qt6-base-dev//:qico"),
            Label("@rosdep-qt6-base-dev//:qjpeg"),
        ],
        "//conditions:default": [],
    }) + select({
        Label("@platforms//os:linux"): [
            Label("@rosdep-qt6-base-dev//:xcb"),
            Label("@rosdep-qt6-base-dev//:qxcb_glx_integration"),
            Label("@rosdep-qt6-base-dev//:qxcb_egl_integration"),
            Label("@rosdep-qt6-base-dev//:glvnd_stubs"),
        ],
        Label("@platforms//os:macos"): [Label("@rosdep-qt6-base-dev//:cocoa")],
        Label("@platforms//os:windows"): [Label("@rosdep-qt6-base-dev//:windows")],
        "//conditions:default": [],
    })

def _bcr_implied_plugins(deps):
    if type(deps) != type([]):
        return []
    plugins = []
    seen = {}
    for dep in deps:
        s = str(dep)
        target = s.rsplit(":", 1)[-1]
        if target == "network" and "qt6-base" in s:
            for p in (Label("@rosdep-qt6-base-dev//:tls_plugins"),):
                if p not in seen:
                    seen[p] = True
                    plugins.append(p)
        elif target in ("svg", "svgwidgets") and "qt6-svg" in s:
            for p in ("@rosdep-qt6-svg-dev//:qsvg", "@rosdep-qt6-svg-dev//:qsvgicon"):
                if p not in seen:
                    seen[p] = True
                    plugins.append(p)
        elif target == "qml" and "qt6-declarative" in s:
            for p in ("@rosdep-qt6-declarative-dev//:qmlplugin",):
                if p not in seen:
                    seen[p] = True
                    plugins.append(p)
        elif target == "multimedia" and "qt6-multimedia" in s:
            for p in ("@rosdep-qt6-multimedia-dev//:multimedia_plugins",):
                if p not in seen:
                    seen[p] = True
                    plugins.append(p)
    if not plugins:
        return []
    return select({
        _BCR_COND: plugins,
        "//conditions:default": [],
    })

def qt_ui_library(name, src = None, uis = None, deps = None, **kwargs):
    """Compiles one or more Qt Designer .ui files to C++ headers via uic."""
    if deps == None:
        deps = [Label("@rosdep-qt6-base-dev//:widgets")]
    gen_kwargs = {}
    for k in ("testonly", "target_compatible_with"):
        if kwargs.get(k) != None:
            gen_kwargs[k] = kwargs[k]
    ui_list = list(uis) if uis != None else ([src] if src != None else [])
    out_dir = ("%s_ui_out" % name) if uis != None else ""
    uic_hdrs = []
    for i, u in enumerate(ui_list):
        base = u.split("/")[-1]
        if base.endswith(".ui"):
            base = base[:-3]
        out_hdr = ("%s/ui_%s.h" % (out_dir, base)) if out_dir else ("ui_%s.h" % base)
        gen_name = "%s_uic" % name if len(ui_list) == 1 else "%s_%d_%s_uic" % (name, i, base)
        _uic_gen_rule(
            name = gen_name,
            src = u,
            out = out_hdr,
            **gen_kwargs
        )
        uic_hdrs.append(":" + gen_name)
    cc_library(
        name = name,
        hdrs = uic_hdrs,
        includes = [out_dir if out_dir else "."],
        deps = deps,
        **kwargs
    )

def qt_resource_via_qrc(name, qrc_file, files = [], deps = None, **kwargs):
    """Compiles a .qrc file with rcc and wraps the generated C++ source in a cc_library."""
    if deps == None:
        deps = [Label("@rosdep-qt6-base-dev//:core")]
    gen_kwargs = {}
    for k in ("testonly", "target_compatible_with"):
        if kwargs.get(k) != None:
            gen_kwargs[k] = kwargs[k]
    rcc_target = "%s_rcc" % name
    _rcc_gen_rule(
        name = rcc_target,
        qrc = qrc_file,
        qrc_name = name,
        data = list(files),
        out = "qrc_%s.cpp" % name,
        **gen_kwargs
    )
    cc_library(
        name = name,
        srcs = [":" + rcc_target],
        deps = deps,
        alwayslink = True,
        **kwargs
    )

def qt_cc_library(
        name,
        srcs = [],
        hdrs = [],
        included_moc_hdrs = [],
        moc_hdrs = None,
        moc_srcs = None,
        includes = [],
        copts = [],
        defines = [],
        local_defines = [],
        deps = [],
        moc_unity = True,
        create_shared = False,
        dynamic_deps = [],
        exports_filter = [],
        **kwargs):
    """A cc_library wrapper that runs Qt's moc on headers and sources."""
    actual_moc_hdrs = hdrs if moc_hdrs == None else moc_hdrs
    if included_moc_hdrs:
        if type(actual_moc_hdrs) == type([]):
            seen_h = {h: True for h in actual_moc_hdrs}
            for h in included_moc_hdrs:
                if h not in seen_h:
                    seen_h[h] = True
                    actual_moc_hdrs = actual_moc_hdrs + [h]
        else:
            actual_moc_hdrs = actual_moc_hdrs + included_moc_hdrs
    if moc_srcs == None:
        moc_srcs = []

    common_kwargs = {}
    for k in ("target_compatible_with", "testonly", "tags"):
        if kwargs.get(k) != None:
            common_kwargs[k] = kwargs[k]

    extra_srcs = []
    extra_deps = []
    out_copts = list(copts) if type(copts) == type([]) else copts
    if actual_moc_hdrs or moc_srcs:
        moc_target = "%s_moc" % name
        moc_all_group = "%s_moc_all" % name
        _moc_gen_rule(
            name = moc_target,
            hdrs = actual_moc_hdrs,
            srcs = moc_srcs,
            other_hdrs = hdrs,
            includes = includes,
            defines = (defines + local_defines if type(defines) == type([]) and type(local_defines) == type([]) else defines) + _MOC_PLATFORM_DEFINES,
            copts = copts,
            deps = deps,
            unity = moc_unity,
            **common_kwargs
        )
        native.filegroup(
            name = moc_all_group,
            srcs = [":" + moc_target],
            output_group = "all_moc",
            **common_kwargs
        )
        moc_lib = "%s_moc_lib" % name
        cc_library(
            name = moc_lib,
            textual_hdrs = [":" + moc_all_group],
            **common_kwargs
        )
        extra_deps.append(":" + moc_lib)
        out_copts = out_copts + _moc_out_copts(moc_target)
        if actual_moc_hdrs:
            extra_srcs.append(":" + moc_target)

    cc_library(
        name = name,
        srcs = srcs + extra_srcs,
        hdrs = hdrs,
        includes = includes,
        copts = out_copts + QT_PLATFORM_COPTS,
        defines = defines + QT_PLATFORM_DEFINES,
        local_defines = local_defines,
        deps = deps + extra_deps,
        **kwargs
    )

    if create_shared:
        qt_cc_shared_library(
            name = name + "_shared",
            deps = [":" + name],
            dynamic_deps = dynamic_deps,
            exports_filter = exports_filter,
            **common_kwargs
        )

def qt_cc_binary(
        name,
        srcs = [],
        hdrs = [],
        moc_hdrs = None,
        moc_srcs = None,
        includes = [],
        copts = [],
        defines = [],
        deps = [],
        dynamic_deps = [],
        env = {},
        autolink_plugins = True,
        **kwargs):
    """A cc_binary wrapper that runs moc and links Qt dynamically on bcr."""
    actual_moc_hdrs = hdrs if moc_hdrs == None else moc_hdrs
    if moc_srcs == None:
        moc_srcs = [s for s in srcs if type(s) == type("") and s.endswith((".cpp", ".cc", ".cxx", ".mm"))] if type(srcs) == type([]) else []

    common_kwargs = {}
    for k in ("target_compatible_with", "testonly", "tags"):
        if kwargs.get(k) != None:
            common_kwargs[k] = kwargs[k]

    lib_deps = list(deps)
    extra_srcs = []
    extra_deps = []
    out_copts = list(copts) if type(copts) == type([]) else copts
    if actual_moc_hdrs or moc_srcs:
        moc_target = "%s_moc" % name
        moc_all_group = "%s_moc_all" % name
        _moc_gen_rule(
            name = moc_target,
            hdrs = actual_moc_hdrs,
            srcs = moc_srcs,
            other_hdrs = hdrs,
            includes = includes,
            defines = defines + _MOC_PLATFORM_DEFINES,
            copts = copts,
            deps = lib_deps,
            **common_kwargs
        )
        native.filegroup(
            name = moc_all_group,
            srcs = [":" + moc_target],
            output_group = "all_moc",
            **common_kwargs
        )
        moc_lib = "%s_moc_lib" % name
        cc_library(
            name = moc_lib,
            textual_hdrs = [":" + moc_all_group],
            **common_kwargs
        )
        extra_deps.append(":" + moc_lib)
        out_copts = out_copts + _moc_out_copts(moc_target)
        if actual_moc_hdrs:
            extra_srcs.append(":" + moc_target)

    if hdrs:
        hdr_lib = "%s_hdrs_lib" % name
        cc_library(
            name = hdr_lib,
            hdrs = hdrs,
            includes = ["."] + includes,
            deps = lib_deps,
            **common_kwargs
        )
        extra_deps.append(":" + hdr_lib)

    bin_deps = lib_deps + extra_deps
    if _needs_gui_plugin(lib_deps):
        bin_deps = bin_deps + _bcr_gui_plugins()
    if autolink_plugins:
        bin_deps = bin_deps + _bcr_implied_plugins(lib_deps)

    dyn_helper = name + "_qt_dynamic_deps"
    _qt_dynamic_deps_collector(
        name = dyn_helper,
        deps = bin_deps,
        **common_kwargs
    )

    cc_bin_kwargs = dict(kwargs)
    cc_bin_kwargs["features"] = list(cc_bin_kwargs.get("features", [])) + ["compiler_param_file"]

    cc_binary(
        name = name,
        srcs = srcs + extra_srcs,
        copts = out_copts + QT_PLATFORM_COPTS,
        defines = defines + QT_PLATFORM_DEFINES,
        deps = [":" + dyn_helper] + bin_deps,
        dynamic_deps = list(dynamic_deps) + [":" + dyn_helper],
        env = env,
        **cc_bin_kwargs
    )

def qt_cc_test(
        name,
        srcs = [],
        hdrs = [],
        moc_hdrs = None,
        moc_srcs = None,
        includes = [],
        copts = [],
        defines = [],
        deps = [],
        dynamic_deps = [],
        env = {},
        autolink_plugins = True,
        **kwargs):
    """A cc_test wrapper that runs moc, defaults QT_QPA_PLATFORM=offscreen, and links Qt dynamically on bcr."""
    actual_moc_hdrs = hdrs if moc_hdrs == None else moc_hdrs
    if moc_srcs == None:
        moc_srcs = [s for s in srcs if type(s) == type("") and s.endswith((".cpp", ".cc", ".cxx", ".mm"))] if type(srcs) == type([]) else []

    common_kwargs = {"testonly": kwargs.get("testonly", True)}
    for k in ("target_compatible_with", "tags"):
        if kwargs.get(k) != None:
            common_kwargs[k] = kwargs[k]

    lib_deps = list(deps)
    extra_srcs = []
    extra_deps = []
    out_copts = list(copts) if type(copts) == type([]) else copts
    if actual_moc_hdrs or moc_srcs:
        moc_target = "%s_moc" % name
        moc_all_group = "%s_moc_all" % name
        _moc_gen_rule(
            name = moc_target,
            hdrs = actual_moc_hdrs,
            srcs = moc_srcs,
            other_hdrs = hdrs,
            includes = includes,
            defines = defines + _MOC_PLATFORM_DEFINES,
            copts = copts,
            deps = lib_deps,
            **common_kwargs
        )
        native.filegroup(
            name = moc_all_group,
            srcs = [":" + moc_target],
            output_group = "all_moc",
            **common_kwargs
        )
        moc_lib = "%s_moc_lib" % name
        cc_library(
            name = moc_lib,
            textual_hdrs = [":" + moc_all_group],
            **common_kwargs
        )
        extra_deps.append(":" + moc_lib)
        out_copts = out_copts + _moc_out_copts(moc_target)
        if actual_moc_hdrs:
            extra_srcs.append(":" + moc_target)

    if hdrs:
        hdr_lib = "%s_hdrs_lib" % name
        cc_library(
            name = hdr_lib,
            hdrs = hdrs,
            includes = ["."] + includes,
            deps = lib_deps,
            **common_kwargs
        )
        extra_deps.append(":" + hdr_lib)

    test_deps = lib_deps + extra_deps
    test_env = dict(env)
    if _needs_gui_plugin(lib_deps):
        test_deps = test_deps + _bcr_gui_plugins()
        if "QT_QPA_PLATFORM" not in test_env:
            test_env["QT_QPA_PLATFORM"] = "offscreen"
    if autolink_plugins:
        test_deps = test_deps + _bcr_implied_plugins(lib_deps)

    dyn_helper = name + "_qt_dynamic_deps"
    _qt_dynamic_deps_collector(
        name = dyn_helper,
        deps = test_deps,
        **common_kwargs
    )

    cc_test_kwargs = dict(kwargs)
    cc_test_kwargs["features"] = list(cc_test_kwargs.get("features", [])) + ["compiler_param_file"]

    cc_test(
        name = name,
        srcs = srcs + extra_srcs,
        copts = out_copts + QT_PLATFORM_COPTS,
        defines = defines + QT_PLATFORM_DEFINES,
        deps = [":" + dyn_helper] + test_deps,
        dynamic_deps = list(dynamic_deps) + [":" + dyn_helper],
        env = test_env,
        **cc_test_kwargs
    )

def qt_cc_shared_library(
        name,
        deps,
        qt_deps = None,
        dynamic_deps = [],
        exports_filter = [],
        **kwargs):
    """A cc_shared_library that links Qt dynamically on bcr and cleanly on OS sources."""
    if qt_deps == None:
        qt_deps = [Label("@rosdep-qt6-base-dev//:core")]
    user_link_flags = kwargs.pop("user_link_flags", [])
    if "shared_lib_name" not in kwargs:
        kwargs["shared_lib_name"] = select({
            Label("@platforms//os:windows"): "lib" + name + ".dll",
            "//conditions:default": "",
        })
    common_kwargs = {}
    for k in ("target_compatible_with", "testonly", "tags"):
        if kwargs.get(k) != None:
            common_kwargs[k] = kwargs[k]

    dyn_helper = name + "_qt_dynamic_deps"
    _qt_dynamic_deps_collector(
        name = dyn_helper,
        deps = deps,
        qt_deps = list(qt_deps),
        **common_kwargs
    )

    cc_shared_library(
        name = name,
        deps = [":" + dyn_helper] + list(deps),
        dynamic_deps = list(dynamic_deps) + [":" + dyn_helper],
        exports_filter = exports_filter,
        user_link_flags = user_link_flags + QT_SHARED_PLATFORM_LINKOPTS,
        **kwargs
    )
