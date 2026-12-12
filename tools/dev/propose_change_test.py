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

from tools.dev import propose_change as pc

OLD = "a" * 40
NEW = "b" * 40

REPOS_OLD = f"""# header
repositories:
  rclcpp:
    type: git
    url: https://github.com/ros2/rclcpp.git
    version: {OLD}  # rolling
  rcutils:
    type: git
    url: https://github.com/ros2/rcutils.git
    version: {OLD}  # rolling
"""
REPOS_NEW = REPOS_OLD.replace(f"version: {OLD}  # rolling\n  rcutils", f"version: {NEW}  # rolling\n  rcutils")


class ProposeChangeTest(unittest.TestCase):
    def test_compare_url(self):
        self.assertEqual(pc.compare_url("https://github.com/ros2/rclcpp.git", OLD, NEW),
                         f"https://github.com/ros2/rclcpp/compare/{OLD}...{NEW}")
        self.assertEqual(pc.compare_url("https://gitlab.com/a/b", OLD, NEW),
                         f"https://gitlab.com/a/b/-/compare/{OLD}...{NEW}")
        self.assertEqual(pc.compare_url("https://example.org/x.git", OLD, NEW), "")

    def test_classify_recipe_changes(self):
        name_status = "\n".join([
            "A\tdistros/lyrical/recipes/rclcpp/patches/0003-fix.patch",
            "D\tdistros/lyrical/recipes/rclcpp/patches/0001-old.patch",
            "M\tdistros/lyrical/recipes/rclcpp/overlay/rclcpp/BUILD.bazel",
            "M\tdistros/lyrical/repos/ros_core.repos",
            "M\tdistros/rolling/recipes/rclcpp/overlay/BUILD.bazel",
        ])
        got = pc.classify_recipe_changes(name_status, "distros/lyrical/recipes")
        self.assertEqual(got, {"rclcpp": {
            "patches": {"added": ["0003-fix.patch"], "deleted": ["0001-old.patch"]},
            "overlay": {"modified": ["rclcpp/BUILD.bazel"]},
        }})

    def test_collect_changes(self):
        base = {"rclcpp": {"url": "u", "version": OLD}, "rcutils": {"url": "v", "version": OLD}}
        new = {"rclcpp": {"url": "u", "version": NEW}, "rcutils": {"url": "v", "version": OLD},
               "demos": {"url": "w", "version": NEW}}
        recipes = {"rcutils": {"overlay": {"modified": ["BUILD.bazel"]}}}
        changes = {c.name: c for c in pc.collect_changes(base, new, recipes)}
        self.assertEqual(sorted(changes), ["demos", "rclcpp", "rcutils"])
        self.assertTrue(changes["rclcpp"].pin_moved)
        self.assertFalse(changes["rclcpp"].recipe_changed)
        self.assertFalse(changes["rcutils"].pin_moved)
        self.assertTrue(changes["rcutils"].recipe_changed)

    def test_commit_message_links_pin_and_recipe(self):
        c = pc.RepoChange("rclcpp", "https://github.com/ros2/rclcpp.git", OLD, NEW,
                          overlay={"modified": ["rclcpp/BUILD.bazel"]},
                          patches={"deleted": ["0001-old.patch"]})
        msg = pc.commit_message("lyrical", c)
        self.assertTrue(msg.startswith(f"lyrical/rclcpp: move to {NEW[:12]} and update its recipe\n"))
        self.assertIn(f"https://github.com/ros2/rclcpp/compare/{OLD}...{NEW}", msg)
        self.assertIn("  deleted: 0001-old.patch", msg)
        self.assertIn("  modified: rclcpp/BUILD.bazel", msg)
        self.assertIn("fix is upstream", msg)

    def test_pr_body(self):
        c = pc.RepoChange("rclcpp", "https://github.com/ros2/rclcpp.git", OLD, NEW,
                          patches={"added": ["0002-x.patch"]})
        body = pc.pr_body("lyrical", [c])
        self.assertIn("| `rclcpp` |", body)
        self.assertIn("patches: 1 added", body)

    def test_apply_entry_moves_one_pin(self):
        moved = pc.apply_entry(REPOS_OLD, REPOS_NEW, "rclcpp")
        self.assertEqual(moved, REPOS_NEW)
        self.assertEqual(pc.apply_entry(REPOS_OLD, REPOS_NEW, "rcutils"), REPOS_OLD)
        self.assertIsNone(pc.apply_entry(REPOS_OLD, REPOS_NEW, "demos"))

    def test_repo_entry(self):
        self.assertEqual(pc.repo_entry(REPOS_OLD, "rclcpp"), (2, 6))
        self.assertIsNone(pc.repo_entry(REPOS_OLD, "nope"))


if __name__ == "__main__":
    unittest.main()
