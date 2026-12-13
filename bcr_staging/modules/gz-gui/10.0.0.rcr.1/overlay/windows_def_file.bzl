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

"""DEF file for a cc_shared_library that bundles many repositories on Windows."""

load("@rules_cc//cc/common:cc_info.bzl", "CcInfo")
load("@rules_cc//cc/common:cc_shared_library_info.bzl", "CcSharedLibraryInfo")

def _module_name(label):
    # Canonical repository names start with the module's name ("assimp+",
    # "rules_python++pip+..."); the main repository's name is empty.
    return label.repo_name.split("+")[0]

def _windows_def_file_impl(ctx):
    # The libraries a dynamic dependency links (whether it exports them or
    # not) are not linked into this DLL, so it cannot export their symbols.
    provided = {}
    for dep in ctx.attr.dynamic_deps:
        info = dep[CcSharedLibraryInfo]
        for entry in [info] + info.dynamic_deps.to_list():
            for label in entry.exports + list(entry.link_once_static_libs):
                provided[label] = True

    repos = {repo: True for repo in ctx.attr.repos}
    objects = []
    seen = {}
    for dep in ctx.attr.deps:
        for linker_input in dep[CcInfo].linking_context.linker_inputs.to_list():
            owner = linker_input.owner
            if str(owner) in provided or _module_name(owner) not in repos:
                continue
            for library in linker_input.libraries:
                for obj in library.pic_objects or library.objects or []:
                    if obj.path not in seen:
                        seen[obj.path] = True
                        objects.append(obj)

    def_file = ctx.actions.declare_file(ctx.label.name + ".def")
    args = ctx.actions.args()
    args.add(ctx.executable._llvm_nm)
    args.add(def_file)
    args.add(ctx.attr.dll_name)
    objects_args = ctx.actions.args()
    objects_args.use_param_file("%s", use_always = True)
    objects_args.set_param_file_format("multiline")
    objects_args.add_all(objects)

    ctx.actions.run(
        executable = ctx.executable._def_gen,
        arguments = [args, objects_args],
        inputs = objects,
        tools = [ctx.executable._llvm_nm],
        outputs = [def_file],
        mnemonic = "DefFile",
        progress_message = "Generating DEF file %{output}",
    )
    return [DefaultInfo(files = depset([def_file]))]

windows_def_file = rule(
    doc = """Generates the DEF file of a cc_shared_library for Windows.

    With MinGW, lld exports every symbol of a DLL by default, and
    libgz-gui-shared bundles the whole Gazebo stack together with its
    third-party dependencies: far more than the 65535 symbols a PE image can
    export. This exports only the symbols of the objects of `repos` (the
    libraries that the DLL's users program against) that the DLL links
    itself (not those of its `dynamic_deps`), minus the C++ standard
    library's (see tools/def_gen.c). Use it as `win_def_file` together
    with `features = ["-mingw_export_all_symbols"]`.
    """,
    implementation = _windows_def_file_impl,
    attrs = {
        "deps": attr.label_list(mandatory = True, providers = [CcInfo], doc = "The cc_shared_library's deps."),
        "dll_name": attr.string(mandatory = True, doc = "File name of the DLL."),
        "dynamic_deps": attr.label_list(providers = [CcSharedLibraryInfo], doc = "The cc_shared_library's dynamic_deps."),
        "repos": attr.string_list(mandatory = True, doc = "Modules whose symbols to export (\"\" is the main repository)."),
        "_def_gen": attr.label(
            default = "//tools:def_gen",
            executable = True,
            cfg = "exec",
        ),
        "_llvm_nm": attr.label(
            default = "@llvm//tools:llvm-nm",
            allow_single_file = True,
            executable = True,
            cfg = "exec",
        ),
    },
)
