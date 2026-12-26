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
import unittest

import yaml

from tools.dev import resolve_release as rr

SHA_A = "a" * 40
SHA_B = "b" * 40
SHA_C = "c" * 40


class TestHelpers(unittest.TestCase):

    def test_upstream_version(self):
        self.assertEqual(rr.upstream_version("7.1.3-1"), "7.1.3")
        self.assertEqual(rr.upstream_version("32.0.3-12"), "32.0.3")
        self.assertEqual(rr.upstream_version("1.0.0-beta"), "1.0.0-beta")
        self.assertEqual(rr.upstream_version("1.0.0"), "1.0.0")

    def test_expand_release_tag(self):
        self.assertEqual(rr.expand_release_tag(":{version}", "7.1.3"), "7.1.3")
        self.assertEqual(rr.expand_release_tag("v:{version}", "1.2.3"), "v1.2.3")
        self.assertEqual(rr.expand_release_tag("ros2-:{version}", "2.0.0"), "ros2-2.0.0")
        self.assertIsNone(rr.expand_release_tag(":{ask}", "1.0.0"))
        self.assertIsNone(rr.expand_release_tag(":{none}", "1.0.0"))
        self.assertIsNone(rr.expand_release_tag(None, "1.0.0"))

    def test_parse_ls_remote_tags_peels_annotated(self):
        out = (
            f"{SHA_A}\trefs/tags/7.1.3\n"
            f"{SHA_B}\trefs/tags/7.1.3^{{}}\n"
            f"{SHA_C}\trefs/tags/v1.0.0\n"
            f"{SHA_A}\trefs/heads/main\n"
        )
        tags = rr.parse_ls_remote_tags(out)
        self.assertEqual(tags, {"7.1.3": SHA_B, "v1.0.0": SHA_C})


class TestResolveRelease(unittest.TestCase):

    def test_resolves_via_tracks_yaml_and_falls_back_to_gbp_upstream(self):
        distribution = {
            "repositories": {
                "rcutils": {
                    "source": {"type": "git", "url": "https://github.com/ros2/rcutils.git", "version": "lyrical"},
                    "release": {"url": "https://github.com/ros2-gbp/rcutils-release.git", "version": "7.1.3-1"},
                },
                "prefixed": {
                    "source": {"type": "git", "url": "https://github.com/org/prefixed.git", "version": "main"},
                    "release": {"url": "https://github.com/ros2-gbp/prefixed-release.git", "version": "2.0.0-1"},
                },
                "gbp_only": {
                    "release": {"url": "https://github.com/ros2-gbp/gbp_only-release.git", "version": "1.0.0-1"},
                },
                "broken": {
                    "source": {"type": "git", "url": "https://github.com/org/gone.git", "version": "main"},
                    "release": {"url": "https://github.com/ros2-gbp/broken-release.git", "version": "0.1.0-1"},
                },
                "unreleased": {
                    "source": {"type": "git", "url": "https://github.com/org/unreleased.git", "version": "main"},
                },
            }
        }

        def _tracks(gbp_url):
            if "rcutils" in gbp_url:
                return {"tracks": {"lyrical": {
                    "vcs_uri": "https://github.com/ros2/rcutils.git",
                    "release_tag": ":{version}",
                }}}
            if "prefixed" in gbp_url:
                return {"tracks": {"lyrical": {
                    "vcs_uri": "https://github.com/org/prefixed.git",
                    "release_tag": "rel-:{version}",
                }}}
            return None

        def _ls_remote(url):
            if url == "https://github.com/ros2/rcutils.git":
                return f"{SHA_A}\trefs/tags/7.1.3\n"
            if url == "https://github.com/org/prefixed.git":
                return f"{SHA_B}\trefs/tags/rel-2.0.0\n"
            if url == "https://github.com/ros2-gbp/gbp_only-release.git":
                return f"{SHA_C}\trefs/tags/upstream/1.0.0\n"
            raise subprocess.CalledProcessError(128, ["git"], stderr="fatal: repository not found")

        resolved, failed = rr.resolve_release(
            distribution, "lyrical", fetch_tracks=_tracks, ls_remote_tags=_ls_remote, jobs=2,
        )
        self.assertEqual(set(resolved), {"rcutils", "prefixed", "gbp_only"})
        self.assertEqual(resolved["rcutils"].sha, SHA_A)
        self.assertFalse(resolved["rcutils"].from_gbp_upstream)
        self.assertEqual(resolved["prefixed"].sha, SHA_B)
        self.assertEqual(resolved["prefixed"].tag, "rel-2.0.0")
        self.assertEqual(resolved["gbp_only"].sha, SHA_C)
        self.assertTrue(resolved["gbp_only"].from_gbp_upstream)
        self.assertEqual(set(failed), {"broken"})

        rendered = rr.render_release_repos("lyrical", "2026-10-05", resolved, failed)
        parsed = yaml.safe_load(rendered)
        self.assertEqual(parsed["repositories"]["rcutils"]["version"], SHA_A)
        self.assertEqual(parsed["repositories"]["gbp_only"]["url"], "https://github.com/ros2-gbp/gbp_only-release.git")
        self.assertIn("# Unresolved repositories:", rendered)
        self.assertIn("#   broken:", rendered)


    def test_list_dated_releases_filters_and_sorts(self):
        out = (
            f"{SHA_A}\trefs/tags/lyrical/2026-10-05\n"
            f"{SHA_B}\trefs/tags/lyrical/2026-06-08\n"
            f"{SHA_C}\trefs/tags/lyrical/not-a-date\n"
            f"{SHA_A}\trefs/tags/jazzy/2025-01-01\n"
        )
        self.assertEqual(
            rr.list_dated_releases("lyrical", ls_remote_tags=lambda _u: out),
            ["2026-06-08", "2026-10-05"],
        )


if __name__ == "__main__":
    unittest.main()
