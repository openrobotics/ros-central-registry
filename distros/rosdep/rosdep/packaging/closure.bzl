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

"""
ros_closure_test: a binary and its runfiles are all it needs.

Two descriptions of a package exist side by side: what its targets pull into a
binary's runfiles (the closure: shared libraries, `ament_index` entries, share
data), and what `ament_package` installs. Tests pass on the first even when a
program only works because of files the build happens to leave beside it, or
because the host has a library. This test takes one binary and checks that

  - it runs in a root filesystem that has a C library and nothing else
    (@rosdep//container:distroless-cc), with only its runfiles; and
  - the ROS packages in those runfiles are exactly the ones listed, so a
    dependency that quietly pulls in more is noticed.

It is for the `bcr` dependency source: there the closure has to be complete,
because no distribution supplies the rest.
"""

load("@rules_shell//shell:sh_test.bzl", "sh_test")

def ros_closure_test(
        name,
        binary,
        packages,
        args = [],
        expect_output = "",
        run_seconds = 30,
        **kwargs):
    """Runs `binary` from its runfiles alone and checks which ROS packages they hold.

    Args:
        name: the test's name.
        binary: the executable (a cc_binary, usually), with the `ament_index`
            targets it needs at run time in its `data`.
        packages: the ROS packages expected in the runfiles' ament index, all
            of them. The test fails on any other, and on any missing one.
        args: arguments for the binary.
        expect_output: text the binary must print.
        run_seconds: how long to wait for `expect_output` (the test ends as
            soon as it appears). Without it, a binary still running after this
            long has passed; one that exited must have exited with 0.
        **kwargs: passed to the underlying sh_test.
    """
    sh_test(
        name = name,
        srcs = [Label("//packaging:closure_test.sh")],
        args = [
            "$(rootpath {})".format(binary),
            "$(rootpath {})".format(Label("//container:distroless-cc")),
        ] + args,
        data = [
            binary,
            Label("//container:distroless-cc"),
        ],
        env = {
            "ROS_CLOSURE_EXPECT_OUTPUT": expect_output,
            "ROS_CLOSURE_PACKAGES": " ".join(sorted(packages)),
            "ROS_CLOSURE_RUN_SECONDS": str(run_seconds),
        },
        target_compatible_with = kwargs.pop("target_compatible_with", []) + [
            Label("//:bcr"),
            "@platforms//os:linux",
        ],
        **kwargs
    )
