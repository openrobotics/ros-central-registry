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

import tempfile
import unittest
from pathlib import Path

from tools.dev import check_deps as c

BUILD = '''load("@rosdistro//ament:defs.bzl", "ament_index", "ament_package")

cc_library(
    name = "lib",
    deps = ["@rcutils//:rcutils"],
)

ament_index(
    name = "ament_index",
    deps = ["@rcutils//:ament_package"],
)

ament_package(
    name = "ament_package",
    deps = ["@rcutils//:ament_package"],
)

cc_test(
    name = "test",
    data = [":ament_package"],
)
'''


class TestViolations(unittest.TestCase):

    def test_only_ament_package_may_depend_on_ament_package(self):
        self.assertEqual(c.violations(BUILD, "x/BUILD.bazel"), [
            "x/BUILD.bazel:ament_index:ament_index",
            "x/BUILD.bazel:cc_test:test",
        ])

    def test_ament_package_may_not_declare_runtime_content(self):
        build = """ament_index(
    name = "ament_runtime",
    executables = [":talker"],
    libraries = [":lib"],
)

ament_package(
    name = "ament_package",
    cmake = ["x.cmake"],
    data = ["params.yaml"],
    headers = ["include/x.hpp"],
    libraries = [":lib"],
    deps = [":ament_runtime"],
)
"""
        self.assertEqual(c.runtime_on_package(build, "x/BUILD.bazel"), [
            "x/BUILD.bazel:ament_package:ament_package:data",
            "x/BUILD.bazel:ament_package:ament_package:libraries",
        ])

    def test_baseline_round_trip(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "b.txt"
            path.write_text(c.render_baseline(["b", "a"]))
            self.assertEqual(c.read_baseline(path), {"a", "b"})

    def test_scan_recipes_and_proxies(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            recipe = root / "distros" / "lyrical" / "recipes" / "rcutils" / "overlay" / "rcutils"
            recipe.mkdir(parents=True)
            (recipe / "BUILD.bazel").write_text(BUILD)
            proxy = root / "distros" / "rosdep" / "rosdep-yaml"
            proxy.mkdir(parents=True)
            (proxy / "BUILD.bazel").write_text('cc_library(\n    name = "yaml",\n)\n')
            self.assertEqual(len(c.scan(root, "lyrical")), 2)


class TestRosdistro(unittest.TestCase):

    def test_proxies_must_not_use_rosdistro(self):
        with tempfile.TemporaryDirectory() as d:
            rosdep = Path(d)
            ok = rosdep / "rosdep-tinyxml2"
            ok.mkdir()
            (ok / "MODULE.bazel").write_text('# not bazel_dep(name = "rosdistro")\nbazel_dep(name = "tinyxml2")\n')
            (ok / "BUILD.bazel").write_text('alias(name = "x", actual = "@tinyxml2")\n')
            bad = rosdep / "rosdep-mimick"
            (bad / "sub").mkdir(parents=True)
            (bad / "MODULE.bazel").write_text('bazel_dep(name = "rosdistro", version = "lyrical.1")\n')
            (bad / "sub" / "BUILD.bazel").write_text('select({"@rosdistro//:dynamic_mode_off": []})\n')
            self.assertEqual(c.rosdistro_uses(rosdep), ["rosdep-mimick/MODULE.bazel", "rosdep-mimick/sub/BUILD.bazel"])


if __name__ == "__main__":
    unittest.main()
