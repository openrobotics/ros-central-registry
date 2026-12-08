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
"""Helpers mirroring test_communication's CMake macros.

Upstream generates one copy of every test per available RMW implementation (and per pair of
implementations for the cross-vendor launch tests). Here every test runs once, against whatever
RMW_IMPLEMENTATION the test environment selects (the workspace default, see .bazelrc): the
templates' @*_RMW@ placeholders are resolved from that variable at test time rather than baked in.

`ros2 daemon stop` in the templates is replaced by `true`: there is no daemon in a hermetic run.
"""

load("@launch_testing_ros//:defs.bzl", "launch_ros_test")

def rl(label):
    """Working-directory-relative path of a target in the runfiles tree.

    Args:
        label: the target.

    Returns:
        A path relative to the test working directory (<runfiles>/_main), standing in for
        CMake's $<TARGET_FILE:...> / ${CMAKE_CURRENT_SOURCE_DIR}/... paths.
    """
    return "../$(rlocationpath {})".format(label)

def configured_launch_test(name, template, substitutions, srcs = [], data = [], deps = [], **kwargs):
    """configure_file(<template> @ONLY) + add_launch_test().

    Args:
        name: test name.
        template: the .py.in file.
        substitutions: @KEY@ -> value; values may use $(rlocationpath <label>) of `srcs`.
            Every '@<ROLE>_RMW@' (quoted) placeholder is replaced by the test-time value of
            RMW_IMPLEMENTATION.
        srcs: executables and scripts the template starts.
        data: extra runtime data.
        deps: python libraries for helper scripts started with the test interpreter.
        **kwargs: forwarded to launch_ros_test.
    """
    cmd = "sed " + " ".join([
        "-e 's|@{}@|{}|g'".format(k, v)
        for k, v in substitutions.items()
    ]) + (
        " -e \"s|'@[A-Z_]*_RMW@'|os.environ['RMW_IMPLEMENTATION']|g\"" +
        " -e \"s|\\['ros2', 'daemon', 'stop'\\]|['true']|\"" +
        " $(execpath {}) > $@"
    ).format(template)
    native.genrule(
        name = name + "_configure",
        srcs = [template] + srcs,
        outs = [name + "_launch.py"],
        cmd = cmd,
        visibility = ["//visibility:private"],
    )
    launch_ros_test(
        name = name,
        src = name + "_launch.py",
        data = data + srcs,
        deps = deps,
        **kwargs
    )

def comm_launch_tests(name, cpp, py, data, py_deps, message_types, service_types, action_types):
    """multi_targets(): publisher/subscriber, requester/replier and action client/server launch tests.

    One test per (client library 1, client library 2) pair, as configure_template() does.

    Args:
        name: prefix of the test names (upstream uses "test").
        cpp: role -> label of the rclcpp executable.
        py: role -> label of the rclpy script.
        data: runtime data.
        py_deps: python libraries for the rclpy scripts.
        message_types: message names to exercise.
        service_types: service names to exercise.
        action_types: action names to exercise.
    """
    for kind, role1, role2, types_var, types in [
        ("publisher_subscriber", "publisher", "subscriber", "MESSAGE_TYPES", message_types),
        ("requester_replier", "requester", "replier", "SERVICE_TYPES", service_types),
        ("action_client_server", "action_client", "action_server", "ACTION_TYPES", action_types),
    ]:
        for lib1 in ["rclpy", "rclcpp"]:
            for lib2 in ["rclpy", "rclcpp"]:
                exe1 = cpp[role1] if lib1 == "rclcpp" else py[role1]
                exe2 = cpp[role2] if lib2 == "rclcpp" else py[role2]
                suffix = lib1 if lib1 == lib2 else lib1 + "__" + lib2
                configured_launch_test(
                    name = "{}_{}__{}".format(name, kind, suffix),
                    template = "test/test_{}.py.in".format(kind),
                    data = data,
                    srcs = [exe1, exe2],
                    deps = py_deps if "rclpy" in [lib1, lib2] else [],
                    substitutions = {
                        "TEST_" + role1.upper() + "_EXECUTABLE": rl(exe1),
                        "TEST_" + role2.upper() + "_EXECUTABLE": rl(exe2),
                        "TEST_" + role1.upper() + "_RCL": lib1,
                        "TEST_" + role2.upper() + "_RCL": lib2,
                        "TEST_" + types_var: ";".join(types),
                    },
                    # Upstream: 15 s per message type / 30 s per service or action type.
                    timeout = "moderate",
                    # The rclpy action server occasionally segfaults (exit -11) while handling the
                    # SIGINT that ends the test, after all goals were served (seen 2 in 34 runs,
                    # only under heavy machine load).
                    flaky = kind == "action_client_server" and lib2 == "rclpy",
                )
