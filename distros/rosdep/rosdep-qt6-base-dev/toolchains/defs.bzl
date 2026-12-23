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

"""Toolchain rule providing Qt6 codegen tools (moc, uic, rcc) per dependency source."""

QtToolsInfo = provider(
    doc = "Qt6 codegen executables (moc, uic, rcc) matching the target dependency source.",
    fields = {
        "moc": "File: moc executable",
        "moc_files": "depset of File: files needed to run moc",
        "rcc": "File: rcc executable",
        "rcc_files": "depset of File: files needed to run rcc",
        "uic": "File: uic executable",
        "uic_files": "depset of File: files needed to run uic",
    },
)

def _tool_files(target):
    di = target[DefaultInfo]
    rf = di.default_runfiles.files if di.default_runfiles else depset()
    return depset(transitive = [di.files, rf])

def _qt_tools_toolchain_impl(ctx):
    return [
        platform_common.ToolchainInfo(
            qt_tools = QtToolsInfo(
                moc = ctx.executable.moc,
                moc_files = _tool_files(ctx.attr.moc),
                rcc = ctx.executable.rcc,
                rcc_files = _tool_files(ctx.attr.rcc),
                uic = ctx.executable.uic,
                uic_files = _tool_files(ctx.attr.uic),
            ),
        ),
        platform_common.TemplateVariableInfo({
            "QT_MOC": ctx.executable.moc.path,
            "QT_RCC": ctx.executable.rcc.path,
            "QT_UIC": ctx.executable.uic.path,
        }),
    ]

qt_tools_toolchain = rule(
    implementation = _qt_tools_toolchain_impl,
    attrs = {
        "moc": attr.label(cfg = "exec", executable = True, mandatory = True),
        "rcc": attr.label(cfg = "exec", executable = True, mandatory = True),
        "uic": attr.label(cfg = "exec", executable = True, mandatory = True),
    },
)
