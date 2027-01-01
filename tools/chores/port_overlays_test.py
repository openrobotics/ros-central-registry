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

from tools.chores import port_overlays

FILES = frozenset({
    "BUILD.bazel",
    "pkg/__init__.py",
    "test/BUILD.bazel",
    "test/test_a.cpp",
    "test/test_c.cpp",
    "test/test_flake8.py",
    "msg/Present.msg",
})


class TestDropUndeclared(unittest.TestCase):

    def test_drops_list_and_dict_items_and_reports_other_references(self):
        text = (
            'deps = [\n'
            '    "@declared//:lib",\n'
            '    "@missing//:lib",\n'
            ']\n'
            'DEPS = {\n'
            '    "x": "@missing//:x",\n'
            '}\n'
            'alias(name = "y", actual = "@missing//:y")\n'
        )
        new, removed, remaining = port_overlays.drop_undeclared(text, {"declared"})
        self.assertNotIn('"@missing//:lib"', new)
        self.assertNotIn('"x": "@missing//:x"', new)
        self.assertEqual(removed, ['3: "@missing//:lib",', '6: "x": "@missing//:x",'])
        self.assertEqual(remaining, ['8: alias(name = "y", actual = "@missing//:y")'])

    def test_drops_items_from_one_line_lists(self):
        text = (
            'py_test(\n'
            '    name = "a",\n'
            '    deps = ["@missing//:ament_index"],\n'
            '    data = ["@declared//:x", "@missing//:y"],\n'
            ')\n'
            'DEPS = BASE + ["@missing//:z"]\n'
        )
        new, removed, remaining = port_overlays.drop_undeclared(text, {"declared"})
        self.assertEqual(
            new,
            'py_test(\n'
            '    name = "a",\n'
            '    data = ["@declared//:x"],\n'
            ')\n'
            'DEPS = BASE + []\n',
        )
        self.assertEqual(
            removed,
            ['3: deps = ["@missing//:ament_index"],', '4: data = ["@declared//:x", "@missing//:y"],',
             '6: DEPS = BASE + ["@missing//:z"]'],
        )
        self.assertEqual(remaining, [])

    def test_reports_items_sharing_a_line_in_a_multi_line_list(self):
        text = 'deps = [\n    "@declared//:a", "@missing//:b",\n]\n'
        new, removed, remaining = port_overlays.drop_undeclared(text, {"declared"})
        self.assertEqual((new, removed), (text, []))
        self.assertEqual(remaining, ['2: "@declared//:a", "@missing//:b",'])

    def test_leaves_text_alone_without_undeclared_references(self):
        text = 'deps = ["@declared//:lib"]\n'
        self.assertEqual(port_overlays.drop_undeclared(text, {"declared"}), (text, [], []))


class TestDeclaredRepos(unittest.TestCase):

    def test_collects_deps_repo_names_and_use_repo(self):
        module = (
            'bazel_dep(name = "rcutils", version = "1")\n'
            'bazel_dep(name = "googletest", version = "1", repo_name = "gtest")\n'
            'use_repo(ext, "a", b = "c")\n'
        )
        self.assertEqual(
            port_overlays.declared_repos(module, "self"),
            {"rcutils", "googletest", "gtest", "a", "b", "c", "bazel_tools", "self"},
        )


class TestDropTestsInSelects(unittest.TestCase):

    def test_drops_file_entries_inside_select(self):
        text = (
            'srcs = select({\n'
            '    "//conditions:default": [],\n'
            '    "test_clamp": ["test_clamp.cpp"],\n'
            '})\n'
        )
        new, dropped = port_overlays.drop_tests_in_selects(text)
        self.assertNotIn("test_clamp", new)
        self.assertEqual(dropped, ['"test_clamp": ["test_clamp.cpp"],'])


class TestDropMissingPyTyped(unittest.TestCase):

    def test_drops_line_items_and_concatenated_lists(self):
        text = (
            'data = [\n'
            '    "pkg/py.typed",\n'
            ']\n'
            'other = ["pkg/py.typed"] + [":entry_points"]\n'
            'more = [":x"] + ["pkg/py.typed"]\n'
        )
        new, missing = port_overlays.drop_missing_py_typed(text, "", FILES)
        self.assertEqual(new, 'data = [\n]\nother = [":entry_points"]\nmore = [":x"]\n')
        self.assertEqual(missing, ["pkg/py.typed"])


class TestDropLintersInLoops(unittest.TestCase):

    def test_drops_linters_without_repository_or_test_file(self):
        text = (
            '[py_test(\n'
            '    name = "{0}".format(linter),\n'
            '    srcs = ["test_{0}.py".format(linter)],\n'
            '    deps = ["@ament_{0}".format(linter)],\n'
            ') for linter in [\n'
            '    "flake8",\n'
            '    "pep257",\n'
            '    "xmllint",\n'
            ']]\n'
        )
        new, dropped = port_overlays.drop_missing_loop_items(text, "test", FILES, {"ament_flake8", "ament_xmllint"})
        self.assertIn('    "flake8",\n', new)
        self.assertEqual(dropped, ["pep257", "xmllint"])

    def test_drops_a_loop_left_empty(self):
        text = '[py_test(\n    deps = ["@ament_{0}".format(linter)],\n) for linter in [\n    "pep257",\n]]\n'
        self.assertEqual(port_overlays.drop_missing_loop_items(text, "", FILES, set()), ("", ["pep257"]))


class TestDropMissingLoopItems(unittest.TestCase):

    def test_drops_items_whose_source_file_is_absent(self):
        text = (
            '[cc_test(\n'
            '    name = test,\n'
            '    srcs = ["{}.cpp".format(test)],\n'
            ') for test in [\n'
            '    "test_a",\n'
            '    "test_b",\n'
            '    "test_c",\n'
            ']]\n'
        )
        new, dropped = port_overlays.drop_missing_loop_items(text, "test", FILES)
        self.assertNotIn("test_b", new)
        self.assertIn('    "test_a",\n    "test_c",\n', new)
        self.assertEqual(dropped, ["test_b"])

    def test_handles_nested_loops_and_every_template_form(self):
        text = (
            '[\n'
            '    cc_test(\n'
            '        name = test + suffix,\n'
            '        srcs = ["test/%s.cpp" % test, "//test:" + test + ".cpp"],\n'
            '        env = {"LC_ALL": lc_all},\n'
            '    )\n'
            '    for test in [\n'
            '        "test_a",\n'
            '        "test_b",\n'
            '    ]\n'
            '    for suffix, lc_all in [\n'
            '        ("", "C"),\n'
            '    ]\n'
            ']\n'
        )
        new, dropped = port_overlays.drop_missing_loop_items(text, "", FILES)
        self.assertEqual(dropped, ["test_b"])
        self.assertIn('        "test_a",\n    ]\n    for suffix', new)

    def test_ignores_labels_names_and_other_repositories(self):
        text = (
            '[cc_test(\n'
            '    name = "test_{}".format(test),\n'
            '    deps = [":{}_lib".format(test), "@other//:{}.cpp".format(test)],\n'
            ') for test in [\n'
            '    "missing",\n'
            ']]\n'
        )
        self.assertEqual(port_overlays.drop_missing_loop_items(text, "", FILES), (text, []))

    def test_ignores_brackets_and_for_inside_strings_and_comments(self):
        text = (
            '# for x in [\n'
            '[cc_test(\n'
            '    name = "[for y in [",\n'
            '    srcs = [test + ".cpp"],\n'
            ') for test in [\n'
            '    "test_b",\n'
            ']]\n'
        )
        _, dropped = port_overlays.drop_missing_loop_items(text, "test", FILES)
        self.assertEqual(dropped, ["test_b"])


class TestDropMissingInterfaces(unittest.TestCase):

    def test_keeps_interfaces_with_a_file_or_a_build_mention(self):
        text = 'deps = [\n    "//msg:Present",\n    "//msg:Generated",\n    "//msg:Gone",\n]\n'
        new, missing = port_overlays.drop_missing_interfaces(text, FILES, {"msg": 'name = "Generated"'})
        self.assertEqual(new, 'deps = [\n    "//msg:Present",\n    "//msg:Generated",\n]\n')
        self.assertEqual(missing, ['"//msg:Gone",'])


class TestDropEmptyRules(unittest.TestCase):

    def test_drops_rule_and_references(self):
        text = (
            'cc_library(\n'
            '    name = "gone",\n'
            '    srcs = [\n'
            '    ],\n'
            ')\n'
            '\n'
            'cc_library(\n'
            '    name = "kept",\n'
            '    deps = [\n'
            '        ":gone",\n'
            '    ],\n'
            ')\n'
        )
        new, names = port_overlays.drop_empty_rules(text)
        self.assertEqual(names, ["gone"])
        self.assertEqual(new, 'cc_library(\n    name = "kept",\n    deps = [\n    ],\n)\n')


class TestReseedOverlay(unittest.TestCase):

    def test_copies_overlay_over_vendored_tree(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            overlay = root / "pkg" / "6.10.1-1.rcr.0" / "overlay"
            (overlay / "test").mkdir(parents=True)
            (overlay / "BUILD.bazel").write_text("full\n")
            (overlay / "test" / "BUILD.bazel").write_text("tests\n")
            vendored = root / "vendor"
            vendored.mkdir()
            (vendored / "BUILD.bazel").write_text("packaging only\n")
            (vendored / "MODULE.bazel").write_text("module\n")

            files = port_overlays.reseed_overlay(root / "pkg", "6.10.1-1.rcr.0", vendored)

            self.assertEqual(files, ["BUILD.bazel", "test/BUILD.bazel"])
            self.assertEqual((vendored / "BUILD.bazel").read_text(), "full\n")
            self.assertEqual((vendored / "test" / "BUILD.bazel").read_text(), "tests\n")
            self.assertEqual((vendored / "MODULE.bazel").read_text(), "module\n")

    def test_rejects_version_without_overlay(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(LookupError):
                port_overlays.reseed_overlay(Path(tmp), "1.0.0-1.rcr.0", Path(tmp))


if __name__ == "__main__":
    unittest.main()
