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

import os
import shutil
import tempfile
import unittest
from pathlib import Path

from tools.dev import check_recipes as c
from tools.dev import recipes_lib as rl

IDENTITY = {
    "GIT_AUTHOR_NAME": "Dev", "GIT_AUTHOR_EMAIL": "dev@example.org",
    "GIT_COMMITTER_NAME": "Dev", "GIT_COMMITTER_EMAIL": "dev@example.org",
    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
    # Allow fetching an arbitrary commit by SHA from the local "remote".
    "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "uploadpack.allowAnySHA1InWant",
    "GIT_CONFIG_VALUE_0": "true",
}


class TestCheckRecipes(unittest.TestCase):

    def setUp(self):
        self._env = dict(os.environ)
        os.environ.update(IDENTITY)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(self._env)))
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)

    def test_unknown_repository(self):
        self.assertIn("not in the distribution", c.check_known("gone", {"rclcpp": {}}))
        self.assertIsNone(c.check_known("rclcpp", {"rclcpp": {}}))

    def test_recipe_must_apply_to_the_repos_pin(self):
        up = self.tmp / "up"
        up.mkdir()
        rl.git(up, "init", "--quiet", "-b", "main")
        (up / "a.txt").write_text("one\n")
        rl.git(up, "add", ".")
        rl.git(up, "commit", "--quiet", "-m", "one")
        pin = rl.head(up)

        # A recipe saved against `pin`: one new file and one patch.
        work = self.tmp / "work"
        rl.git(self.tmp, "clone", "--quiet", str(up), str(work))
        recipe = self.tmp / "recipe"
        rl.apply_recipe(work, recipe, pin, "rcr/test")
        (work / "BUILD.bazel").write_text("# build\n")
        (work / "a.txt").write_text("two\n")
        rl.git(work, "commit", "--quiet", "-am", "change a")
        rl.write_recipe(recipe, rl.recipe_from_clone(work, pin))
        self.assertFalse((recipe / "PIN").exists())

        url = f"file://{up}"
        self.assertIsNone(c.check_applies("repo", recipe, url, pin, self.tmp / "s1"))

        # Upstream moves on in a way that conflicts with the patch.
        (up / "a.txt").write_text("three\n")
        rl.git(up, "commit", "--quiet", "-am", "three")
        problem = c.check_applies("repo", recipe, url, rl.head(up), self.tmp / "s2")
        self.assertIn("does not apply", problem)


if __name__ == "__main__":
    unittest.main()
