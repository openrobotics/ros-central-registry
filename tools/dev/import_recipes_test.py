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

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from tools.dev import import_recipes as ir
from tools.dev import recipes_lib as rl

IDENTITY = {
    "GIT_AUTHOR_NAME": "Dev", "GIT_AUTHOR_EMAIL": "dev@example.org",
    "GIT_COMMITTER_NAME": "Dev", "GIT_COMMITTER_EMAIL": "dev@example.org",
    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
}


class TestRelabel(unittest.TestCase):

    def test_owned_targets_move_to_proxies(self):
        text = ('deps = ["@rosdistro//cc:tinyxml2", "@rosdistro//cc:unknown"]\n'
                'load("@rosdistro//cc:defs.bzl", "x")\n')
        out, used, unowned = ir.relabel(text, {"tinyxml2": "tinyxml2"})
        self.assertIn('"@rosdep-tinyxml2//:tinyxml2"', out)
        self.assertIn('"@rosdistro//cc:unknown"', out)     # no owner: left alone
        self.assertIn('"@rosdistro//cc:defs.bzl"', out)    # unmapped symbol stays
        self.assertEqual(used, {"rosdep-tinyxml2"})
        self.assertEqual(unowned, {"unknown"})

    def test_dissolves_rosdistro_loads_labels_and_requirements(self):
        text = (
            'load("@pip_ros//:requirements.bzl", "requirement")\n'
            'load("@rosdistro//ament:defs.bzl", "ament_index", "ament_package")\n'
            'load("@rosdistro//cc:defs.bzl", "collect_transitive_dynamic_deps", "ros_local_defines")\n'
            'load("@rosdistro//python:defs.bzl", "py_pytest")\n'
            'deps = [\n'
            '    "@rosdistro//cc:bazel_test_helper",\n'
            '    "@rosdistro//cc:googletest",\n'
            '    "@rosdistro//:rmw",\n'
            '    "@rosdistro//:tracing_enabled_linux",\n'
            '    "@rosdistro//:ament_package",\n'
            '    requirement("PyYAML"),\n'
            ']\n'
        )
        out, used, unowned = ir.relabel(text, {}, {"pyyaml": ("rosdep-python3-yaml", "pyyaml")})
        self.assertNotIn("@rosdistro", out)
        self.assertNotIn("@pip_ros", out)
        self.assertIn('load("@ament_cmake_core//:defs.bzl", "ament_index", "ament_package")', out)
        self.assertIn('load("@ament_cmake_ros_core//:defs.bzl", "ros_local_defines")', out)
        self.assertIn('load("@rosdep//cc:defs.bzl", "collect_transitive_dynamic_deps")', out)
        self.assertIn('load("@ament_cmake_pytest//:defs.bzl", "py_pytest")', out)
        self.assertIn('"@ament_cmake_gtest//:bazel_test_helper"', out)
        self.assertIn('"@ament_cmake_gtest//:googletest"', out)
        self.assertIn('"@rmw_implementation//:rmw"', out)
        self.assertIn('"@tracetools//:tracing_enabled_linux"', out)
        self.assertIn('"@rosdep-python3-yaml//:pyyaml"', out)
        self.assertEqual(used, {
            "ament_cmake_core", "ament_cmake_ros_core", "rosdep",
            "ament_cmake_pytest", "ament_cmake_gtest", "rmw_implementation",
            "tracetools", "rosdep-python3-yaml",
        })
        self.assertEqual(unowned, set())

    def test_migrate_ament_runtime(self):
        text = (
            'load("@ament_cmake_core//:defs.bzl", "ament_package")\n'
            '\n'
            'ament_package(\n'
            '    name = "ament_package",\n'
            '    libraries = [":foo"],\n'
            '    package_xml = "package.xml",\n'
            '    deps = [\n'
            '        ":ament_index",\n'
            '        "@rclcpp//:ament_package",\n'
            '    ],\n'
            ')\n'
        )
        out, deps = ir.migrate_ament_runtime(text)
        self.assertIn('load("@ament_cmake_core//:defs.bzl", "ament_index", "ament_package")', out)
        self.assertIn('name = "ament_runtime",', out)
        self.assertIn('":ament_runtime",', out)
        self.assertEqual(deps, {"ament_cmake_core"})

    def test_add_proxy_deps_drops_rosdistro_and_self(self):
        module = (
            'module(name = "ament_cmake_core")\n'
            'bazel_dep(name = "rosdistro", version = "1.0.0")\n'
            'bazel_dep(name = "rosdep-yaml", version = "0.0.0")\n'
            'pip_ros = use_extension("@rosdistro//python:defs.bzl", "pip_ros")\n'
            'use_repo(pip_ros, "pip_ros")\n'
        )
        out = ir.add_proxy_deps(module, {"ament_cmake_core", "rosdep-yaml", "rosdep-gtest"})
        self.assertNotIn("rosdistro", out)
        self.assertNotIn("pip_ros", out)
        self.assertNotIn('bazel_dep(name = "ament_cmake_core"', out)
        self.assertIn('bazel_dep(name = "rosdep-gtest", version = "0.0.0")', out)
        self.assertEqual(out.count("rosdep-yaml"), 1)
        self.assertEqual(ir.add_proxy_deps(out, {"rosdep-gtest"}), out)


class TestImportRepo(unittest.TestCase):

    def setUp(self):
        self._env = dict(os.environ)
        os.environ.update(IDENTITY)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(self._env)))
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)

    def test_repackages_a_module_under_its_package_path(self):
        # Upstream: one package in a subdirectory, with a LICENSE the overlay replaces.
        repo = self.tmp / "src" / "repo"
        (repo / "pkg" / "src").mkdir(parents=True)
        (repo / "pkg" / "package.xml").write_text("<package><name>pkg</name></package>\n")
        (repo / "pkg" / "src" / "a.c").write_text("int a;\n")
        (repo / "pkg" / "LICENSE").write_text("old\n")
        rl.git(repo, "init", "--quiet", "-b", "main")
        rl.git(repo, "add", ".")
        rl.git(repo, "commit", "--quiet", "-m", "upstream")
        pin = rl.head(repo)

        # The RCR module: overlay, MODULE.bazel and two patches (one stale).
        module = self.tmp / "modules" / "pkg" / "1.0.0-1.rcr.0"
        (module / "overlay").mkdir(parents=True)
        (module / "overlay" / "BUILD.bazel").write_text('cc_library(deps = ["@rosdistro//cc:tinyxml2"])\n')
        (module / "overlay" / "LICENSE").write_text("new\n")
        (module / "MODULE.bazel").write_text('module(name = "pkg")\n')
        (module / "patches").mkdir()
        (module / "patches" / "good.patch").write_text(
            "--- a/src/a.c\n+++ b/src/a.c\n@@ -1 +1 @@\n-int a;\n+int a = 1;\n")
        (module / "patches" / "stale.patch").write_text(
            "--- a/src/a.c\n+++ b/src/a.c\n@@ -1 +1 @@\n-int b;\n+int b = 1;\n")
        (module / "source.json").write_text(json.dumps(
            {"patch_strip": 1, "patches": {"good.patch": "", "stale.patch": ""}}))

        recipe = self.tmp / "recipes" / "repo"
        report = ir.import_repo(repo, recipe, pin, "rcr/test", self.tmp / "modules",
                                {"pkg": "1.0.0-1.rcr.0"}, {"tinyxml2": "tinyxml2"}, force=False)
        self.assertEqual(report.action, "imported")
        pkg = report.packages[0]
        self.assertEqual(pkg.path, "pkg")
        self.assertEqual(pkg.patches_applied, ["good.patch"])
        self.assertEqual(pkg.patches_failed, ["stale.patch"])
        self.assertEqual(pkg.replaced_upstream, ["pkg/LICENSE"])

        # The recipe: new files in the overlay (relabelled), upstream changes as patches.
        self.assertEqual(sorted(p.relative_to(recipe / "overlay").as_posix()
                                for p in (recipe / "overlay").rglob("*") if p.is_file()),
                         ["pkg/BUILD.bazel", "pkg/MODULE.bazel"])
        self.assertIn("@rosdep-tinyxml2//:tinyxml2", (recipe / "overlay" / "pkg" / "BUILD.bazel").read_text())
        self.assertIn("rosdep-tinyxml2", (recipe / "overlay" / "pkg" / "MODULE.bazel").read_text())
        patches = sorted(p.name for p in (recipe / "patches").glob("*.patch"))
        self.assertEqual(len(patches), 2)          # the LICENSE replacement and good.patch
        self.assertFalse((recipe / "PIN").exists())      # the pin lives in the .repos files

        # Re-running doesn't touch a repository that already has a recipe.
        again = ir.import_repo(repo, recipe, pin, "rcr/test", self.tmp / "modules",
                               {"pkg": "1.0.0-1.rcr.0"}, {}, force=False)
        self.assertEqual(again.action, "skipped")


if __name__ == "__main__":
    unittest.main()
