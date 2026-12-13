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
from unittest import mock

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


class TestNotRedistributable(MirrorSourcesTestCase):
    """RTI Connext DDS is proprietary and must never reach the public mirror."""

    RTI_URLS = (
        "http://packages.ros.org/ros2/ubuntu/pool/main/r/rti-connext-dds-7.7.0/"
        "rti-connext-dds-7.7.0-runtime_7.7.0_amd64.deb",
        "https://files.pythonhosted.org/packages/c8/62/abc/"
        "rti_connext-7.7.0-cp312-cp312-macosx_11_0_arm64.whl",
        "https://www.rti.com/downloads/RTI_Connext_DDS-7.7.0.tar.gz",
    )

    def test_refused_even_from_a_mirrored_host(self):
        for url in self.RTI_URLS:
            self.assertFalse(mirror_sources.is_redistributable(url), url)
            # Even if its host were (mistakenly) added to the mirrored hosts.
            host = url.split("/")[2]
            self.assertIsNone(mirror_sources.mirror_object_name(url, (host,)), url)

    def test_never_a_candidate_nor_a_suggested_host(self):
        sources = []
        for url in self.RTI_URLS:
            content = url.encode()
            self.add_to_cache(content)
            sources.append({"url": url, "integrity": sri(content)})
        hosts = [url.split("/")[2] for url in self.RTI_URLS]
        for mirrored_hosts in (hosts, HOSTS):
            candidates, unlisted_hosts = mirror_sources.collect_candidates(
                sources, self.cache, mirrored_hosts)
            self.assertEqual(candidates, {})
            # Nor should the tool suggest mirroring the hosts they came from.
            self.assertEqual(unlisted_hosts, set())

    def test_hosts_serving_the_sdk_are_not_mirrored(self):
        for host in ("packages.ros.org", "files.pythonhosted.org", "www.rti.com"):
            self.assertNotIn(host, mirror_sources.SOURCE_MIRROR_ALL_HOSTS)

    def test_ordinary_tarballs_are_redistributable(self):
        self.assertTrue(mirror_sources.is_redistributable(ALSA_URL))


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
            {"url": "https://storage.googleapis.com/a/b/1.tar.gz", "integrity": sri(b"github")},
            {"url": "https://flaky.example.org/c.tar.gz", "integrity": sri(b"other")},
            # Not an archive with a sha256 integrity.
            {"type": "git_repository", "remote": "https://example.org/r.git"},
        ]
        candidates, unlisted_hosts = mirror_sources.collect_candidates(sources, self.cache, HOSTS)
        self.assertEqual(candidates, {
            "www.alsa-project.org/files/pub/lib/alsa-lib-1.2.9.tar.bz2":
                (alsa, hashlib.sha256(b"alsa").hexdigest()),
        })
        # storage.googleapis.com is deliberately not mirrored, so only the
        # unknown host is reported.
        self.assertEqual(unlisted_hosts, {"flaky.example.org"})

    def test_github_archives_and_release_assets(self):
        archive = self.add_to_cache(b"archive")
        asset = self.add_to_cache(b"asset")
        sources = [
            {"url": "https://github.com/ros2-gbp/rclcpp-release/archive/refs/tags/"
                    "release/lyrical/rclcpp/32.0.0-1.tar.gz", "integrity": sri(b"archive")},
            {"url": "https://github.com/hermeticbuild/rules_rs/releases/download/v0.1.0/"
                    "rules_rs-v0.1.0.tar.gz", "integrity": sri(b"asset")},
        ]
        candidates, unlisted_hosts = mirror_sources.collect_candidates(sources, self.cache)
        self.assertEqual(candidates, {
            "github.com/ros2-gbp/rclcpp-release/archive/refs/tags/release/lyrical/rclcpp/"
            "32.0.0-1.tar.gz": (archive, hashlib.sha256(b"archive").hexdigest()),
            "github.com/hermeticbuild/rules_rs/releases/download/v0.1.0/rules_rs-v0.1.0.tar.gz":
                (asset, hashlib.sha256(b"asset").hexdigest()),
        })
        self.assertEqual(unlisted_hosts, set())


class TestMirrorTarballs(MirrorSourcesTestCase):

    def test_uploads_everything_and_reports_failures(self):
        tarballs = {}
        for i in range(20):
            content = f"tarball {i}".encode()
            tarballs[f"github.com/a/b/{i}.tar.gz"] = (
                self.add_to_cache(content), hashlib.sha256(content).hexdigest())
        # Corrupt in the cache: must not be published.
        corrupt = self.add_to_cache(b"expected")
        corrupt.write_bytes(b"something else")
        tarballs["github.com/a/b/corrupt.tar.gz"] = (
            corrupt, hashlib.sha256(b"expected").hexdigest())
        # Not redistributable: must not be published even if it got this far.
        tarballs["github.com/a/rmw_connextdds/1.tar.gz"] = tarballs["github.com/a/b/0.tar.gz"]

        uploaded = []

        def upload(path, name):
            if name.endswith("/7.tar.gz"):
                raise RuntimeError("gcloud failed")
            uploaded.append((name, path))

        failed = mirror_sources.mirror_tarballs(tarballs, upload, jobs=4)
        self.assertEqual(failed, [
            "github.com/a/b/7.tar.gz",
            "github.com/a/b/corrupt.tar.gz",
            "github.com/a/rmw_connextdds/1.tar.gz",
        ])
        self.assertEqual(
            sorted(uploaded),
            sorted((name, tarballs[name][0]) for name in tarballs if name not in failed),
        )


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
            # Cached, but resolved from a registry that isn't public.
            "https://registry.corp.example/modules/secret/1.0/source.json":
                hashlib.sha256(source).hexdigest(),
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


class TestGcloudExecutable(unittest.TestCase):

    def test_resolved_to_full_path(self):
        # On Windows this is gcloud.cmd, which subprocess can't find by name.
        cmd = r"C:\google-cloud-sdk\bin\gcloud.cmd"
        with mock.patch.object(mirror_sources.shutil, "which", return_value=cmd) as which:
            self.assertEqual(mirror_sources.gcloud_executable(), cmd)
        which.assert_called_once_with("gcloud")

    def test_missing(self):
        with mock.patch.object(mirror_sources.shutil, "which", return_value=None):
            with self.assertRaises(FileNotFoundError):
                mirror_sources.gcloud_executable()

    def test_list_and_upload_use_resolved_path(self):
        cmd = "/opt/gcloud/bin/gcloud"
        done = mock.Mock(returncode=0, stdout="", stderr="")
        with mock.patch.object(mirror_sources.shutil, "which", return_value=cmd):
            with mock.patch.object(mirror_sources.subprocess, "run", return_value=done) as run:
                mirror_sources.list_mirrored("gs://bucket/mirror/")
                mirror_sources.upload(Path("a.tar.gz"), "gs://bucket/mirror/", "a.tar.gz")
        self.assertEqual([c.args[0][0] for c in run.call_args_list], [cmd, cmd])


class TestSha256OfFile(MirrorSourcesTestCase):

    def test_matches_cache_key(self):
        path = self.add_to_cache(b"alsa")
        self.assertEqual(mirror_sources.sha256_of_file(path), path.parent.name)


if __name__ == "__main__":
    unittest.main()
