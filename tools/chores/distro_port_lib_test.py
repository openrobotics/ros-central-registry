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

from tools.chores import distro_port_lib


class TestSourceVersion(unittest.TestCase):

    def _package(self, versions):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        package_dir = Path(tmp.name)
        for version in versions:
            (package_dir / version).mkdir()
        return package_dir

    def test_takes_the_last_version_in_the_bootstrap_order(self):
        package_dir = self._package(["6.9.0-3.rcr.10", "6.9.0-3.rcr.2", "5.0.0-1.rcr.0"])
        self.assertEqual(distro_port_lib.source_version(package_dir, "jazzy"), "6.9.0-3.rcr.10")

    def test_skips_the_target_distro_and_versions_without_rcr(self):
        package_dir = self._package(["2.8.8-1.rcr.0", "jazzy.2.5.7-1.rcr.0", "0.0.0"])
        self.assertEqual(distro_port_lib.source_version(package_dir, "jazzy"), "2.8.8-1.rcr.0")

    def test_returns_none_without_a_candidate(self):
        package_dir = self._package(["jazzy.2.5.7-1.rcr.0", "0.0.0"])
        self.assertIsNone(distro_port_lib.source_version(package_dir, "jazzy"))


class TestParseSources(unittest.TestCase):

    def test_maps_packages_to_versions(self):
        self.assertEqual(
            distro_port_lib.parse_sources(["a=6.10.1-1.rcr.0", "b=1.0.0-1.rcr.2"]),
            {"a": "6.10.1-1.rcr.0", "b": "1.0.0-1.rcr.2"},
        )

    def test_rejects_item_without_version(self):
        for item in ["a", "a=", "=1.0.0"]:
            with self.assertRaises(ValueError):
                distro_port_lib.parse_sources([item])


if __name__ == "__main__":
    unittest.main()
