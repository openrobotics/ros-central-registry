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

load("@rules_cc//cc/common:cc_common.bzl", "cc_common")
load("@rules_cc//cc/common:cc_info.bzl", "CcInfo")

def _reown_simulate_libs_impl(ctx):
    dep_cc_info = ctx.attr.dep[CcInfo]
    reowned_libs = []
    for linker_input in dep_cc_info.linking_context.linker_inputs.to_list():
        if linker_input.owner.package == "simulate":
            for lib in linker_input.libraries:
                reowned_libs.append(lib)
    linking_context = cc_common.create_linking_context(
        linker_inputs = depset([
            cc_common.create_linker_input(
                owner = ctx.label,
                libraries = depset(reowned_libs),
            ),
        ]),
    )
    return [CcInfo(linking_context = linking_context)]

reown_simulate_libs = rule(
    implementation = _reown_simulate_libs_impl,
    attrs = {
        "dep": attr.label(mandatory = True, providers = [CcInfo]),
    },
)
