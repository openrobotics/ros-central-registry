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

import unittest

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


if __name__ == "__main__":
    unittest.main()
