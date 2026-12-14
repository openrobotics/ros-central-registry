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

"""pytest test macro for ROS packages (Bazel counterpart of ament_add_pytest_test)."""

load("@rules_python//python:defs.bzl", _py_test = "py_test")

def py_pytest(name, srcs, deps = [], args = [], **kwargs):
    _py_test(
        name = name,
        main = Label("//bazel:pytest_main.py"),
        srcs = srcs + [
            Label("//bazel:pytest_main.py"),
        ],
        deps = deps + [
            Label("@rosdep-python3-pytest//:pytest"),
        ],
        args = args + [
            "$(location %s)" % (s if s.startswith((":", "/", "@")) else ":" + s)
            for s in srcs
        ],
        **kwargs
    )
