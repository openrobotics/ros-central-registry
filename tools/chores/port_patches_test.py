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

from tools.chores import port_patches


def block(ours: str, base: str, theirs: str) -> str:
    return f"<<<<<<< new\n{ours}||||||| base\n{base}=======\n{theirs}>>>>>>> patched\n"


class TestTargetPath(unittest.TestCase):

    def test_reads_the_new_file_header(self):
        self.assertEqual(port_patches.target_path("--- a/src/x.cpp\n+++ b/src/x.cpp\n@@\n"), "src/x.cpp")

    def test_rejects_a_patch_without_header(self):
        with self.assertRaises(ValueError):
            port_patches.target_path("@@ -1 +1 @@\n")


class TestParseResolve(unittest.TestCase):

    def test_parses_file_and_block_specs(self):
        self.assertEqual(port_patches.parse_resolve("rclcpp+/src/a.cpp=ours"), ("rclcpp+/src/a.cpp", None, "ours"))
        self.assertEqual(port_patches.parse_resolve("rclcpp+/src/a.cpp:2=theirs"), ("rclcpp+/src/a.cpp", 2, "theirs"))

    def test_rejects_an_unknown_mode(self):
        with self.assertRaises(ValueError):
            port_patches.parse_resolve("a.cpp=mine")


class TestParseMerged(unittest.TestCase):

    def test_splits_text_and_conflicts_in_order(self):
        conflict = block("a\n", "b\n", "c\n")
        self.assertEqual(
            port_patches.parse_merged("head\n" + conflict + "tail\n"),
            ["head\n", port_patches.Conflict("a\n", "b\n", "c\n", conflict), "tail\n"],
        )

    def test_keeps_text_without_conflicts_whole(self):
        self.assertEqual(port_patches.parse_merged("only\n"), ["only\n"])


class TestResolveText(unittest.TestCase):

    def test_graft_keeps_ours_and_what_theirs_added_after_the_base(self):
        text = "head\n" + block("new\n", "old\n", "old\nadded\n") + "tail\n"
        self.assertEqual(port_patches.resolve_text(text, {}), ("head\nnew\nadded\ntail\n", []))

    def test_graft_keeps_what_theirs_added_before_the_base(self):
        text = block("new\n", "old\n", "added\nold\n")
        self.assertEqual(port_patches.resolve_text(text, {}), ("added\nnew\n", []))

    def test_graft_keeps_only_added_includes_when_ours_is_empty(self):
        text = block("", "#include <a>\ncode\n", "#include <a>\n#include <b>\ncode changed\n")
        self.assertEqual(port_patches.resolve_text(text, {}), ("#include <b>\n", []))

    def test_graft_leaves_a_block_it_does_not_fit(self):
        text = block("new\n", "old\n", "other\n")
        self.assertEqual(port_patches.resolve_text(text, {}), (text, [0]))

    def test_modes_apply_per_block_or_per_file(self):
        text = block("a\n", "b\n", "c\n") + block("d\n", "e\n", "f\n")
        self.assertEqual(port_patches.resolve_text(text, {1: "theirs", None: "ours"}), ("a\nf\n", []))

    def test_rejects_a_block_the_text_lacks(self):
        with self.assertRaises(ValueError):
            port_patches.resolve_text(block("a\n", "b\n", "c\n"), {1: "ours"})


class TestDroppedPatches(unittest.TestCase):

    def test_lists_source_patches_the_target_lacks(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        package_dir = Path(tmp.name)
        for version, names in [
            ("jazzy.4.50.0-1.rcr.0", ["kept.patch"]),
            ("6.10.1-1.rcr.1", ["kept.patch", "b.patch", "a.patch", "notes.txt"]),
        ]:
            (package_dir / version / "patches").mkdir(parents=True)
            for name in names:
                (package_dir / version / "patches" / name).write_text("")
        self.assertEqual(
            [path.name for path in port_patches.dropped_patches(package_dir, "jazzy.4.50.0-1.rcr.0", "6.10.1-1.rcr.1")],
            ["a.patch", "b.patch"],
        )

    def test_is_empty_when_the_source_has_no_patches(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.assertEqual(port_patches.dropped_patches(Path(tmp.name), "jazzy.1.0.0-1.rcr.0", "1.0.0-1.rcr.0"), [])


if __name__ == "__main__":
    unittest.main()
