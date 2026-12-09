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

import base64
import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from tools.ci import mirror_sources

HOSTS = ("www.alsa-project.org",)
ALSA_URL = "https://www.alsa-project.org/files/pub/lib/alsa-lib-1.2.9.tar.bz2"


def sri(content: bytes) -> str:
    return "sha256-" + base64.b64encode(hashlib.sha256(content).digest()).decode()


class MirrorSourcesTestCase(unittest.TestCase):

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.cache = self.tmp / "cache"

    def add_to_cache(self, content: bytes) -> Path:
        path = mirror_sources.cached_file(self.cache, hashlib.sha256(content).hexdigest())
        path.parent.mkdir(parents=True)
        path.write_bytes(content)
        return path


class TestSriToSha256Hex(unittest.TestCase):

    def test_sha256(self):
        self.assertEqual(
            mirror_sources.sri_to_sha256_hex(sri(b"tarball")),
            hashlib.sha256(b"tarball").hexdigest(),
        )

    def test_other_algorithms_and_garbage_are_rejected(self):
        sha512 = "sha512-" + base64.b64encode(hashlib.sha512(b"x").digest()).decode()
        self.assertIsNone(mirror_sources.sri_to_sha256_hex(sha512))
        self.assertIsNone(mirror_sources.sri_to_sha256_hex(""))
        self.assertIsNone(mirror_sources.sri_to_sha256_hex("sha256-"))
        self.assertIsNone(mirror_sources.sri_to_sha256_hex("sha256-!!!"))
        self.assertIsNone(mirror_sources.sri_to_sha256_hex("sha256-AAAA"))


class TestMirrorObjectName(unittest.TestCase):

    def test_mirrored_host(self):
        self.assertEqual(
            mirror_sources.mirror_object_name(ALSA_URL, HOSTS),
            "www.alsa-project.org/files/pub/lib/alsa-lib-1.2.9.tar.bz2",
        )

    def test_percent_encoding_is_decoded(self):
        self.assertEqual(
            mirror_sources.mirror_object_name("https://www.alsa-project.org/a%2Bb.tar.gz", HOSTS),
            "www.alsa-project.org/a+b.tar.gz",
        )

    def test_unlisted_host(self):
        self.assertIsNone(mirror_sources.mirror_object_name(
            "https://github.com/ros2/rclcpp/archive/1.0.0.tar.gz", HOSTS))

    def test_query_string_and_other_schemes_are_not_mirrored(self):
        self.assertIsNone(mirror_sources.mirror_object_name(ALSA_URL + "?h=v1", HOSTS))
        self.assertIsNone(mirror_sources.mirror_object_name(
            "file:///www.alsa-project.org/x.tar.gz", HOSTS))
        self.assertIsNone(mirror_sources.mirror_object_name("https://www.alsa-project.org/", HOSTS))


class TestCollectCandidates(MirrorSourcesTestCase):

    def test_only_cached_tarballs_from_mirrored_hosts(self):
        alsa = self.add_to_cache(b"alsa")
        self.add_to_cache(b"github")
        self.add_to_cache(b"other")
        sources = [
            {"url": ALSA_URL, "integrity": sri(b"alsa")},
            # Mirrored host, but never fetched.
            {"url": "https://www.alsa-project.org/not-fetched.tar.gz",
             "integrity": sri(b"not fetched")},
            # Fetched, but from hosts that aren't mirrored.
            {"url": "https://github.com/a/b/archive/1.tar.gz", "integrity": sri(b"github")},
            {"url": "https://flaky.example.org/c.tar.gz", "integrity": sri(b"other")},
            # Not an archive with a sha256 integrity.
            {"type": "git_repository", "remote": "https://example.org/r.git"},
        ]
        candidates, unlisted_hosts = mirror_sources.collect_candidates(sources, self.cache, HOSTS)
        self.assertEqual(candidates, {
            "www.alsa-project.org/files/pub/lib/alsa-lib-1.2.9.tar.bz2":
                (alsa, hashlib.sha256(b"alsa").hexdigest()),
        })
        # github.com is deliberately not mirrored, so only the unknown host is
        # reported.
        self.assertEqual(unlisted_hosts, {"flaky.example.org"})


class TestIterSourceJsons(MirrorSourcesTestCase):

    def test_local_registries(self):
        for registry, module in ((".", "rclcpp"), ("bcr_staging", "qtbase")):
            module_dir = self.tmp / registry / "modules" / module / "1.0.0"
            module_dir.mkdir(parents=True)
            (module_dir / "source.json").write_text(json.dumps({"url": module}))
        # metadata.json sits one level up and must not be picked up.
        (self.tmp / "modules" / "rclcpp" / "metadata.json").write_text("{}")
        urls = [s["url"] for s in mirror_sources.iter_local_source_jsons(self.tmp)]
        self.assertEqual(urls, ["rclcpp", "qtbase"])

    def test_lockfile(self):
        source = json.dumps({"url": ALSA_URL, "integrity": sri(b"alsa")}).encode()
        self.add_to_cache(source)
        lockfile = self.tmp / "MODULE.bazel.lock"
        base = "https://bcr.bazel.build/modules"
        lockfile.write_text(json.dumps({"registryFileHashes": {
            f"{base}/alsa_lib/1.2.9/source.json": hashlib.sha256(source).hexdigest(),
            # Not a source.json.
            f"{base}/alsa_lib/1.2.9/MODULE.bazel": hashlib.sha256(source).hexdigest(),
            # Recorded as missing from this registry.
            f"{base}/rclcpp/1.0.0/source.json": None,
            # Not in the repository cache.
            f"{base}/zlib/1.3/source.json": "0" * 64,
        }}))
        self.assertEqual(
            list(mirror_sources.iter_lockfile_source_jsons(lockfile, self.cache)),
            [{"url": ALSA_URL, "integrity": sri(b"alsa")}],
        )


class TestParseListing(unittest.TestCase):

    def test_object_names_relative_to_mirror(self):
        listing = (
            "gs://bucket/mirror/www.alsa-project.org/files/:\n"
            "gs://bucket/mirror/www.alsa-project.org/files/a.tar.bz2\n"
            "gs://bucket/mirror/ffmpeg.org/\n"
            "gs://bucket/mirror/ffmpeg.org/b.tar.xz\n"
            "\n"
        )
        self.assertEqual(
            mirror_sources.parse_listing(listing, "gs://bucket/mirror/"),
            {"www.alsa-project.org/files/a.tar.bz2", "ffmpeg.org/b.tar.xz"},
        )


class TestSha256OfFile(MirrorSourcesTestCase):

    def test_matches_cache_key(self):
        path = self.add_to_cache(b"alsa")
        self.assertEqual(mirror_sources.sha256_of_file(path), path.parent.name)


if __name__ == "__main__":
    unittest.main()
