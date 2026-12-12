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

"""The hermetic uv that rules_python resolves, as an ordinary target.

rules_python's own @rules_python//python/uv:current_toolchain is restricted
visibility (experimental); its toolchain type is public, so resolve it here.
"""

def _uv_binary_impl(ctx):
    toolchain = ctx.toolchains["@rules_python//python/uv:uv_toolchain_type"]
    uv = toolchain.uv_toolchain_info.uv[DefaultInfo].files_to_run.executable
    link = ctx.actions.declare_file(ctx.label.name + "/uv")
    ctx.actions.symlink(output = link, target_file = uv, is_executable = True)
    return [DefaultInfo(
        files = depset([link]),
        runfiles = ctx.runfiles(files = [link]).merge(toolchain.default_info.default_runfiles),
        executable = link,
    )]

uv_binary = rule(
    implementation = _uv_binary_impl,
    executable = True,
    toolchains = ["@rules_python//python/uv:uv_toolchain_type"],
)
