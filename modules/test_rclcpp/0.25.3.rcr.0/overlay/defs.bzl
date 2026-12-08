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

"""Helpers mirroring test_rclcpp's custom_launch_* CMake macros."""

load("@launch_testing_ros//:defs.bzl", "launch_ros_test")

def configured_launch_test(
        name,
        template,
        substitutions = {},
        expected_outputs = {},
        executables = [],
        data = [],
        deps = [],
        **kwargs):
    """configure_file(<template> @ONLY) followed by add_launch_test().

    Executables listed in `executables` are exposed by launch_test on PATH
    (as <runfiles>/_main/bin/<target name>), so templates can refer to them by
    their bare target name, standing in for CMake's $<TARGET_FILE:...>.

    Args:
        name: test name.
        template: the .py.in template.
        substitutions: @KEY@ -> literal replacement value.
        expected_outputs: @KEY@ -> label of an expected-output file. Replaced
            by that file's path relative to the test working directory, minus
            its extension (launch_testing.tools.expected_output_from_file()
            appends .txt / .regex itself).
        executables: executable targets launched by the template.
        data: extra runtime data.
        deps: extra Python dependencies.
        **kwargs: forwarded to launch_ros_test.
    """
    cmd = []
    seds = ["-e 's|@{}@|{}|g'".format(k, v) for k, v in substitutions.items()]
    for i, (key, label) in enumerate(expected_outputs.items()):
        cmd.append("P{0}=../$(rlocationpath {1}); P{0}=$${{P{0}%.*}};".format(i, label))
        seds.append("-e \"s|@{}@|$$P{}|g\"".format(key, i))
    cmd.append("sed {} $(execpath {}) > $@".format(" ".join(seds), template))
    native.genrule(
        name = name + "_configure",
        srcs = [template] + expected_outputs.values(),
        outs = [name + "_launch.py"],
        cmd = " ".join(cmd),
        visibility = ["//visibility:private"],
    )
    launch_ros_test(
        name = name,
        src = name + "_launch.py",
        data = data + expected_outputs.values(),
        deps = executables + deps,
        **kwargs
    )
