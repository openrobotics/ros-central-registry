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

import hashlib
import json
import unittest
from unittest import mock

from tools.dev import lock_system

PACKAGES = """\
Package: libtinyxml2-dev
Version: 11.0.0+dfsg-1build1
Architecture: amd64
Depends: libtinyxml2-11 (= 11.0.0+dfsg-1build1)
Filename: pool/universe/t/tinyxml2/libtinyxml2-dev_11.0.0+dfsg-1build1_amd64.deb
SHA256: aaaa

Package: libtinyxml2-11
Version: 11.0.0+dfsg-1build1
Architecture: amd64
Depends: libc6 (>= 2.38), libstdc++6 (>= 5)
Filename: pool/universe/t/tinyxml2/libtinyxml2-11_11.0.0+dfsg-1build1_amd64.deb
SHA256: bbbb

Package: libc6
Version: 2.43-2ubuntu1
Architecture: amd64
Filename: pool/main/g/glibc/libc6_2.43-2ubuntu1_amd64.deb
SHA256: cccc

Package: libc6
Version: 2.43-2ubuntu2
Architecture: amd64
Filename: pool/main/g/glibc/libc6_2.43-2ubuntu2_amd64.deb
SHA256: dddd

Package: libstdc++6
Version: 16-20260322-1ubuntu1
Architecture: amd64
Pre-Depends: libc6
Depends: gcc-16-base | gcc-base-virtual
Filename: pool/main/g/gcc-16/libstdc++6_16-20260322-1ubuntu1_amd64.deb
SHA256: eeee

Package: gcc-16-base-real
Version: 16-20260322-1ubuntu1
Architecture: amd64
Provides: gcc-base-virtual
Description: a package that
 spans several lines
Filename: pool/main/g/gcc-16/gcc-16-base-real_16_amd64.deb
SHA256: ffff
"""


class CompareVersionsTest(unittest.TestCase):
    def test_ordering(self):
        ordered = ["1.0~rc1", "1.0", "1.0-1", "1.0-1ubuntu1", "1.0-2", "1.0a", "1.1", "1.10", "1:0.1"]
        for a, b in zip(ordered, ordered[1:]):
            self.assertEqual(lock_system.compare_versions(a, b), -1, f"{a} < {b}")
            self.assertEqual(lock_system.compare_versions(b, a), 1, f"{b} > {a}")
        self.assertEqual(lock_system.compare_versions("2.43-2ubuntu2", "2.43-2ubuntu2"), 0)
        self.assertEqual(lock_system.compare_versions("4:15.2.0-5", "15.2.0-5"), 1)


class ParseAndResolveTest(unittest.TestCase):
    def setUp(self):
        self.packages = lock_system.parse_packages(PACKAGES, "https://snapshot.example/ubuntu/20261201T000000Z")

    def test_parse(self):
        dev = self.packages[0]
        self.assertEqual(dev.name, "libtinyxml2-dev")
        self.assertEqual(dev.depends, [["libtinyxml2-11"]])
        self.assertEqual(
            dev.urls,
            ["https://snapshot.example/ubuntu/20261201T000000Z/pool/universe/t/tinyxml2/"
             "libtinyxml2-dev_11.0.0+dfsg-1build1_amd64.deb"])
        stdcxx = [p for p in self.packages if p.name == "libstdc++6"][0]
        self.assertEqual(stdcxx.depends, [["libc6"], ["gcc-16-base", "gcc-base-virtual"]])

    def test_newest_version_wins(self):
        index = lock_system.Index(self.packages)
        self.assertEqual(index.packages["libc6"].version, "2.43-2ubuntu2")

    def test_closure_follows_alternatives_and_virtual_packages(self):
        closure, missing = lock_system.resolve(lock_system.Index(self.packages), ["libtinyxml2-dev"])
        self.assertEqual(missing, [])
        self.assertEqual(sorted(closure), ["gcc-16-base-real", "libc6", "libstdc++6",
                                           "libtinyxml2-11", "libtinyxml2-dev"])

    def test_missing_root_is_reported(self):
        _, missing = lock_system.resolve(lock_system.Index(self.packages), ["libnope-dev"])
        self.assertEqual(missing, ["libnope-dev"])

    def test_render_lock(self):
        closure, _ = lock_system.resolve(lock_system.Index(self.packages), ["libtinyxml2-dev"])
        lock = json.loads(lock_system.render_lock({"packages": ["libtinyxml2-dev"]}, {"amd64": closure}))
        self.assertEqual(lock["version"], lock_system.LOCK_VERSION)
        self.assertEqual(lock["roots"], ["libtinyxml2-dev"])
        self.assertEqual(lock["format"], "apt")
        entry = lock["packages"]["amd64"]["libstdc++6"]
        self.assertEqual(entry["depends"], ["gcc-16-base-real", "libc6"])
        self.assertEqual(entry["sha256"], "eeee")
        self.assertEqual(lock["packages"]["amd64"]["libc6"]["sha256"], "dddd")
        self.assertEqual(lock["rootfs"], {})
        self.assertEqual(lock["qemu"], "")
        self.assertEqual(lock["test_packages"], [])

    def test_render_lock_rootfs_and_test_packages(self):
        closure, _ = lock_system.resolve(lock_system.Index(self.packages), ["libtinyxml2-dev"])
        rootfs = {"amd64": {"url": "https://example.com/base.tar.gz", "sha256": "ffff"}}
        lock = json.loads(lock_system.render_lock(
            {"packages": ["libtinyxml2-dev"], "rootfs": rootfs, "test_packages": ["libtinyxml2-dev"]},
            {"amd64": closure},
        ))
        self.assertEqual(lock["rootfs"], rootfs)
        self.assertEqual(lock["test_packages"], ["libtinyxml2-dev"])

    def test_render_lock_rejects_unlocked_test_packages(self):
        with self.assertRaisesRegex(ValueError, "python3"):
            lock_system.render_lock({"packages": ["libtinyxml2-dev"], "test_packages": ["python3"]}, {})

    def test_render_lock_base_image(self):
        image = {"registry": "r.example", "repository": "ubi", "tag": "10", "digest": "sha256:aa"}
        rootfs = {"x86_64": {"layers": [{"urls": ["u"], "sha256": "bb", "media_type": "m"}]}}
        lock = json.loads(lock_system.render_lock({"packages": []}, {}, image, rootfs))
        self.assertEqual(lock["base_image"], image)
        self.assertEqual(lock["rootfs"], rootfs)


class FakeResponse:
    def __init__(self, body: dict, content_type: str):
        self.content = json.dumps(body).encode()
        self.headers = {"Content-Type": content_type}

    def json(self):
        return json.loads(self.content)


class BaseImageTest(unittest.TestCase):
    def test_registry_host(self):
        self.assertEqual(lock_system.registry_host("docker.io"), "registry-1.docker.io")
        self.assertEqual(lock_system.registry_host("registry.access.redhat.com"), "registry.access.redhat.com")

    def test_parse_bearer_challenge(self):
        challenge = 'Bearer realm="https://auth.docker.io/token",service="registry.docker.io",scope="repository:library/debian:pull"'
        self.assertEqual(lock_system.parse_bearer_challenge(challenge), {
            "realm": "https://auth.docker.io/token",
            "service": "registry.docker.io",
            "scope": "repository:library/debian:pull",
        })
        self.assertIsNone(lock_system.parse_bearer_challenge('Basic realm="x"'))

    def test_lock_base_image(self):
        index = FakeResponse({
            "mediaType": "application/vnd.oci.image.index.v1+json",
            "manifests": [
                {"digest": "sha256:m1", "platform": {"os": "linux", "architecture": "amd64"}},
                {"digest": "sha256:m2", "platform": {"os": "linux", "architecture": "arm64", "variant": "v8"}},
            ],
        }, "application/vnd.oci.image.index.v1+json")
        manifests = {
            "sha256:m1": {"layers": [{"digest": "sha256:l1", "mediaType": "application/vnd.oci.image.layer.v1.tar+gzip"}]},
            "sha256:m2": {"layers": [{"digest": "sha256:l2", "mediaType": "application/vnd.oci.image.layer.v1.tar+gzip"}]},
        }

        def get(reg, kind, ref, accept=()):
            if ref == "10":
                return index
            return FakeResponse(manifests[ref], "application/vnd.oci.image.manifest.v1+json")

        with mock.patch.object(lock_system.Registry, "get", get):
            image, rootfs = lock_system.lock_base_image(
                {"registry": "r.example", "repository": "ubi10/ubi-minimal", "tag": 10}, ["aarch64", "x86_64"])
        self.assertEqual(image["digest"], "sha256:" + hashlib.sha256(index.content).hexdigest())
        self.assertEqual(image["tag"], "10")
        self.assertNotIn("auth", image)
        self.assertEqual(rootfs["x86_64"]["layers"], [{
            "urls": ["https://r.example/v2/ubi10/ubi-minimal/blobs/sha256:l1"],
            "sha256": "l1",
            "media_type": "application/vnd.oci.image.layer.v1.tar+gzip",
        }])
        self.assertEqual(rootfs["aarch64"]["layers"][0]["sha256"], "l2")

    def test_lock_base_image_needs_an_index(self):
        single = FakeResponse({"mediaType": "application/vnd.oci.image.manifest.v1+json", "layers": []},
                              "application/vnd.oci.image.manifest.v1+json")
        with mock.patch.object(lock_system.Registry, "get", lambda *a, **k: single):
            with self.assertRaisesRegex(ValueError, "not a multi-architecture"):
                lock_system.lock_base_image({"registry": "r", "repository": "x", "tag": "1"}, ["x86_64"])


PRIMARY = b"""<?xml version="1.0" encoding="UTF-8"?>
<metadata xmlns="http://linux.duke.edu/metadata/common" xmlns:rpm="http://linux.duke.edu/metadata/rpm" packages="4">
<package type="rpm">
  <name>tinyxml2-devel</name><arch>x86_64</arch>
  <version epoch="0" ver="11.0.0" rel="2.fc44"/>
  <checksum type="sha256" pkgid="YES">aaaa</checksum>
  <location href="Packages/t/tinyxml2-devel-11.0.0-2.fc44.x86_64.rpm"/>
  <format>
    <rpm:sourcerpm>tinyxml2-11.0.0-2.fc44.src.rpm</rpm:sourcerpm>
    <rpm:provides><rpm:entry name="tinyxml2-devel" flags="EQ" epoch="0" ver="11.0.0" rel="2.fc44"/></rpm:provides>
    <rpm:requires>
      <rpm:entry name="libtinyxml2.so.11()(64bit)"/>
      <rpm:entry name="rpmlib(PayloadIsZstd)" flags="LE" epoch="0" ver="5.4.18" rel="1"/>
      <rpm:entry name="(tinyxml2 if foo)"/>
    </rpm:requires>
  </format>
</package>
<package type="rpm">
  <name>tinyxml2</name><arch>x86_64</arch>
  <version epoch="0" ver="11.0.0" rel="2.fc44"/>
  <checksum type="sha256" pkgid="YES">bbbb</checksum>
  <location href="Packages/t/tinyxml2-11.0.0-2.fc44.x86_64.rpm"/>
  <format>
    <rpm:sourcerpm>tinyxml2-11.0.0-2.fc44.src.rpm</rpm:sourcerpm>
    <rpm:provides><rpm:entry name="libtinyxml2.so.11()(64bit)"/></rpm:provides>
    <rpm:requires><rpm:entry name="/usr/bin/sh"/></rpm:requires>
  </format>
</package>
<package type="rpm">
  <name>bash</name><arch>x86_64</arch>
  <version epoch="0" ver="5.3" rel="1.fc44"/>
  <checksum type="sha256" pkgid="YES">cccc</checksum>
  <location href="Packages/b/bash-5.3-1.fc44.x86_64.rpm"/>
  <format>
    <rpm:sourcerpm>bash-5.3-1.fc44.src.rpm</rpm:sourcerpm>
    <file>/usr/bin/sh</file>
  </format>
</package>
<package type="rpm">
  <name>tinyxml2</name><arch>i686</arch>
  <version epoch="0" ver="11.0.0" rel="2.fc44"/>
  <checksum type="sha256" pkgid="YES">dddd</checksum>
  <location href="Packages/t/tinyxml2-11.0.0-2.fc44.i686.rpm"/>
  <format><rpm:sourcerpm>tinyxml2-11.0.0-2.fc44.src.rpm</rpm:sourcerpm></format>
</package>
</metadata>
"""


class RpmTest(unittest.TestCase):
    def test_rpmvercmp(self):
        ordered = ["1.0~rc1", "1.0", "1.0^git1", "1.0a", "1.0.1", "1.1", "1.10", "2"]
        for a, b in zip(ordered, ordered[1:]):
            self.assertEqual(lock_system.rpmvercmp(a, b), -1, f"{a} < {b}")
            self.assertEqual(lock_system.rpmvercmp(b, a), 1, f"{b} > {a}")
        self.assertEqual(lock_system.compare_evr("1:1.0-1", "2.0-1"), 1)
        self.assertEqual(lock_system.compare_evr("11.0.0-2.fc44", "11.0.0-10.fc44"), -1)

    def test_koji_url(self):
        self.assertEqual(
            lock_system.koji_url("https://koji.example/packages", "tinyxml2-11.0.0-2.fc44.src.rpm",
                                 "x86_64", "Packages/t/tinyxml2-11.0.0-2.fc44.x86_64.rpm"),
            "https://koji.example/packages/tinyxml2/11.0.0/2.fc44/x86_64/tinyxml2-11.0.0-2.fc44.x86_64.rpm")

    def test_parse_and_resolve_capabilities(self):
        packages = lock_system.parse_primary(PRIMARY, "https://repo.example/44/x86_64/os", ["x86_64"],
                                             "https://koji.example/packages")
        self.assertEqual(sorted(p.name for p in packages), ["bash", "tinyxml2", "tinyxml2-devel"])
        dev = [p for p in packages if p.name == "tinyxml2-devel"][0]
        self.assertEqual(dev.depends, [["libtinyxml2.so.11()(64bit)"]])  # rpmlib() and rich deps dropped
        self.assertEqual(dev.urls, [
            "https://koji.example/packages/tinyxml2/11.0.0/2.fc44/x86_64/tinyxml2-devel-11.0.0-2.fc44.x86_64.rpm",
            "https://repo.example/44/x86_64/os/Packages/t/tinyxml2-devel-11.0.0-2.fc44.x86_64.rpm",
        ])
        closure, missing = lock_system.resolve(lock_system.Index(packages, lock_system.compare_evr),
                                               ["tinyxml2-devel"])
        self.assertEqual(missing, [])
        self.assertEqual(sorted(closure), ["bash", "tinyxml2", "tinyxml2-devel"])
        lock = json.loads(lock_system.render_lock({"format": "rpm", "packages": ["tinyxml2-devel"]},
                                                  {"x86_64": closure}))
        self.assertEqual(lock["format"], "rpm")
        self.assertEqual(lock["packages"]["x86_64"]["tinyxml2-devel"]["depends"], ["tinyxml2"])
        self.assertEqual(lock["packages"]["x86_64"]["tinyxml2"]["depends"], ["bash"])


class PythonTest(unittest.TestCase):
    def test_python_minor(self):
        self.assertEqual(lock_system.python_minor("3.14.3-0ubuntu2"), "3.14")
        self.assertEqual(lock_system.python_minor("3.12.16-3.el10_3"), "3.12")
        self.assertEqual(lock_system.python_minor("1:3.13.5-1"), "3.13")

    def test_check_python(self):
        closure = {"python3": lock_system.Package("python3", "3.14.3-0ubuntu2", "amd64", [], "")}
        self.assertEqual(lock_system.check_python({"python": "3.14"}, {"amd64": closure}), [])
        self.assertEqual(len(lock_system.check_python({"python": "3.12"}, {"amd64": closure})), 1)
        self.assertEqual(lock_system.check_python({}, {"amd64": closure}), [])

    def test_render_pip_in(self):
        self.assertEqual(lock_system.render_pip_in(["orjson", "Flask", "orjson"]), "Flask\norjson\n")



class ProtocTest(unittest.TestCase):
    def test_protoc_release(self):
        self.assertEqual(lock_system.protoc_release("3.21.12-15ubuntu1.1"), "21.12")
        self.assertEqual(lock_system.protoc_release("3.19.6-20.fc44"), "3.19.6")
        self.assertEqual(lock_system.protoc_release("6.33.5-7.fc45"), "33.5")
        self.assertEqual(lock_system.protoc_release("1:3.21.12-1"), "21.12")

    def test_lock_protoc(self):
        fetched = []

        def fetch(url):
            fetched.append(url)
            return b"zip"

        lock = lock_system.lock_protoc("3.21.12-11+deb13u1", fetch)
        self.assertEqual(lock["version"], "21.12")
        self.assertEqual(sorted(lock["archives"]), ["aarch64", "x86_64"])
        self.assertTrue(lock["archives"]["aarch64"]["url"].endswith("/v21.12/protoc-21.12-linux-aarch_64.zip"))
        self.assertEqual(lock["archives"]["x86_64"]["sha256"], hashlib.sha256(b"zip").hexdigest())
        self.assertEqual(len(fetched), 2)


class RpmRequirementTest(unittest.TestCase):
    def test_plain_and_rpmlib(self):
        self.assertEqual(lock_system._parse_rpm_requirement("python3-iniconfig"), "python3-iniconfig")
        self.assertEqual(lock_system._parse_rpm_requirement("libfoo.so.1()(64bit)"), "libfoo.so.1()(64bit)")
        self.assertIsNone(lock_system._parse_rpm_requirement("rpmlib(CompressedFileNames)"))

    def test_version_range(self):
        self.assertEqual(
            lock_system._parse_rpm_requirement("(python3.14dist(pluggy) < 2~~ with python3.14dist(pluggy) >= 1.5)"),
            "python3.14dist(pluggy)")
        self.assertEqual(lock_system._parse_rpm_requirement("(foo >= 1 with foo < 2 with foo != 1.5)"), None)
        self.assertEqual(lock_system._parse_rpm_requirement("(foo >= 1 with foo < 2)"), "foo")

    def test_other_rich_dependencies_are_skipped(self):
        self.assertIsNone(lock_system._parse_rpm_requirement("(foo if bar)"))
        self.assertIsNone(lock_system._parse_rpm_requirement("(foo or bar)"))
        self.assertIsNone(lock_system._parse_rpm_requirement("(foo >= 1 with bar < 2)"))
        self.assertIsNone(lock_system._parse_rpm_requirement("((foo with bar) or baz)"))


if __name__ == "__main__":
    unittest.main()
