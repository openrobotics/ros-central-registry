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

import subprocess
import tempfile
import unittest
from pathlib import Path

import yaml

from tools.dev import update_distros as g

SHA_A = "a" * 40
SHA_B = "b" * 40
SHA_C = "c" * 40

DISTRIBUTION = {
    "repositories": {
        "rclcpp": {
            "source": {"type": "git", "url": "https://github.com/ros2/rclcpp.git",
                       "version": "rolling", "test_pull_requests": True},
            "release": {"url": "https://github.com/ros2-gbp/rclcpp-release.git"},
        },
        "system_tests": {
            "source": {"type": "git", "url": "https://github.com/ros2/system_tests.git", "version": "rolling"},
        },
        "soar_ros": {
            "doc": {"type": "git", "url": "https://github.com/x/soar_ros.git", "version": "main"},
        },
        "libg2o": {
            "release": {"url": "https://github.com/ros2-gbp/libg2o-release.git", "version": "1-1"},
        },
        "empty": None,
    },
}


def _src(name, url="https://h/x.git", ref="main", origin="source"):
    return g.RepoSource(name=name, type="git", url=url, ref=ref, origin=origin)


class TestSelectSources(unittest.TestCase):

    def test_source_doc_and_skipped(self):
        sources, skipped = g.select_sources(DISTRIBUTION)
        self.assertEqual(set(sources), {"rclcpp", "system_tests", "soar_ros"})
        self.assertEqual(sources["rclcpp"].ref, "rolling")
        self.assertEqual(sources["rclcpp"].origin, "source")
        self.assertEqual(sources["soar_ros"].origin, "doc")
        self.assertIn("release-only", skipped["libg2o"])
        self.assertIn("empty", skipped)


class TestParseLsRemote(unittest.TestCase):

    def test_branch_wins_over_tag(self):
        out = f"{SHA_A}\trefs/heads/main\n{SHA_B}\trefs/tags/main\n"
        self.assertEqual(g.parse_ls_remote(out, "main"), SHA_A)

    def test_annotated_tag_is_peeled(self):
        out = f"{SHA_B}\trefs/tags/1.0\n{SHA_C}\trefs/tags/1.0^{{}}\n"
        self.assertEqual(g.parse_ls_remote(out, "1.0"), SHA_C)

    def test_missing(self):
        self.assertIsNone(g.parse_ls_remote("", "main"))


class TestResolveRef(unittest.TestCase):

    def test_full_sha_passes_through_without_network(self):
        def _boom(url, ref):
            raise AssertionError("should not be called")
        self.assertEqual(g.resolve_ref("u", SHA_A, _boom), SHA_A)

    def test_unknown_ref_raises(self):
        with self.assertRaises(LookupError):
            g.resolve_ref("u", "gone", lambda url, ref: "")


class TestPinSources(unittest.TestCase):

    def test_resolves_and_falls_back_to_previous_pin(self):
        sources = {
            "ok": _src("ok", url="https://h/ok.git"),
            "flaky": _src("flaky", url="https://h/flaky.git"),
            "moved": _src("moved", url="https://h/new.git"),
            "gone": _src("gone", url="https://h/gone.git"),
        }
        previous = {
            "flaky": {"url": "https://h/flaky.git", "version": SHA_B},
            "moved": {"url": "https://h/old.git", "version": SHA_B},  # different URL: not reused
        }

        def _ls(url, ref):
            if url == "https://h/ok.git":
                return f"{SHA_A}\trefs/heads/main\n"
            raise subprocess.CalledProcessError(128, ["git"], stderr="fatal: nope")

        pinned, failed = g.pin_sources(sources, previous, ls_remote=_ls, jobs=2)
        self.assertEqual(pinned["ok"].sha, SHA_A)
        self.assertFalse(pinned["ok"].stale)
        self.assertEqual(pinned["flaky"].sha, SHA_B)
        self.assertTrue(pinned["flaky"].stale)
        self.assertEqual(set(failed), {"moved", "gone"})


class TestRenderAndWrite(unittest.TestCase):

    def _render(self, rosdistro_sha=SHA_C, sha=SHA_A):
        pinned = {
            "zeta": g.PinnedRepo(_src("zeta", url="https://h/zeta.git", ref="rolling"), sha),
            "alpha": g.PinnedRepo(_src("alpha", url="https://h/alpha.git", origin="doc"), SHA_B, stale=True),
        }
        return g.render_repos("rolling", rosdistro_sha, pinned, {"libg2o": "release-only (u)"})

    def test_is_valid_sorted_vcstool_yaml(self):
        text = self._render()
        repos = yaml.safe_load(text)["repositories"]
        self.assertEqual(list(repos), ["alpha", "zeta"])
        self.assertEqual(repos["zeta"], {"type": "git", "url": "https://h/zeta.git", "version": SHA_A})
        self.assertIn("# rolling", text)
        self.assertIn("(from doc entry)", text)
        self.assertIn("stale", text)
        self.assertIn("#   libg2o: release-only (u)", text)
        self.assertNotIn("libg2o", repos)

    def test_header_only_change_is_not_written(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "rolling" / "ros2.repos"
            self.assertTrue(g.write_if_changed(path, self._render()))
            self.assertFalse(g.write_if_changed(path, self._render(rosdistro_sha=SHA_B)))
            self.assertTrue(g.write_if_changed(path, self._render(sha=SHA_B)))
            self.assertEqual(g.load_previous(path)["zeta"]["version"], SHA_B)


if __name__ == "__main__":
    unittest.main()
