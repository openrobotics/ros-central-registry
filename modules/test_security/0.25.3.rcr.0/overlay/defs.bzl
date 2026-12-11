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
"""Helpers mirroring test_security's CMake macros.

Upstream generates one copy of every test per available RMW implementation. Here every test runs
once, against whatever RMW_IMPLEMENTATION the test environment selects (the workspace default, see
.bazelrc): the template's @*_RMW@ placeholders are resolved from that variable at test time rather
than baked in.
"""

load("@launch_testing_ros//:defs.bzl", "launch_ros_test")

def rl(label):
    """Working-directory-relative path of a target in the runfiles tree.

    Args:
        label: the target.

    Returns:
        A path relative to the test working directory (<runfiles>/_main), standing in for
        CMake's $<TARGET_FILE:...> / ${CMAKE_CURRENT_BINARY_DIR}/... paths.
    """
    return "../$(rlocationpath {})".format(label)

def configured_launch_test(name, template, substitutions, srcs = [], data = [], deps = [], **kwargs):
    """configure_file(<template> @ONLY) + add_launch_test().

    Args:
        name: test name.
        template: the .py.in file.
        substitutions: @KEY@ -> value; values may use $(rlocationpath <label>) of `srcs`. A value
            of the form ABS::<path> becomes os.path.abspath('<path>') in the generated file (the
            security keystore must be an absolute path, as the processes resolve it themselves).
            Every '@<ROLE>_RMW@' (quoted) placeholder is replaced by the test-time value of
            RMW_IMPLEMENTATION.
        srcs: executables and files the template refers to.
        data: extra runtime data.
        deps: python libraries.
        **kwargs: forwarded to launch_ros_test.
    """
    cmd = "sed " + " ".join([
        "-e 's|@{}@|{}|g'".format(k, v)
        for k, v in substitutions.items()
    ]) + (
        " -e \"s|'@[A-Z_]*_RMW@'|os.environ['RMW_IMPLEMENTATION']|g\"" +
        " -e \"s|'ABS::\\([^']*\\)'|os.path.abspath('\\1')|g\"" +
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

def _sros_keystore_impl(ctx):
    out = ctx.actions.declare_directory(ctx.label.name)
    args = ctx.actions.args()
    args.add(out.path)
    args.add(ctx.file.invalid_cert)
    ctx.actions.run(
        executable = ctx.executable.tool,
        arguments = [args],
        inputs = [ctx.file.invalid_cert],
        outputs = [out],
        mnemonic = "SrosKeystore",
        progress_message = "Generating SROS2 keystore %{label}",
    )
    return [DefaultInfo(files = depset([out]), runfiles = ctx.runfiles([out]))]

sros_keystore = rule(
    doc = "The keystore test_security's sros_artifacts fixture creates (test/sros_artifacts.cmake).",
    implementation = _sros_keystore_impl,
    attrs = {
        "invalid_cert": attr.label(allow_single_file = True, mandatory = True),
        "tool": attr.label(executable = True, cfg = "exec", mandatory = True),
    },
)
