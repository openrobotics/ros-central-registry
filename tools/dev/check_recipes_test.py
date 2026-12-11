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

from tools.dev import check_recipes as c


class TestCheckPin(unittest.TestCase):

    def test_pin_must_match_repos(self):
        with tempfile.TemporaryDirectory() as d:
            recipe = Path(d) / "rclcpp"
            recipe.mkdir()
            pins = {"rclcpp": {"url": "u", "version": "a" * 40}}
            self.assertEqual(c.check_pin("rclcpp", recipe, pins), "recipe has no PIN file")
            (recipe / "PIN").write_text("a" * 40 + "\n")
            self.assertIsNone(c.check_pin("rclcpp", recipe, pins))
            (recipe / "PIN").write_text("b" * 40 + "\n")
            self.assertIn("differs from the repos pin", c.check_pin("rclcpp", recipe, pins))
            self.assertIn("not in the distribution", c.check_pin("gone", recipe, pins))


if __name__ == "__main__":
    unittest.main()
