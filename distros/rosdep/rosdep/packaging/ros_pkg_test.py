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

import gzip
import io
import os
import tarfile
import tempfile
import unittest

import ros_pkg

PACKAGE_XML = """<?xml version="1.0"?>
<package format="3">
  <name>demo_pkg</name>
  <version>1.2.3</version>
  <description>
    A demo   package. With details.
  </description>
  <maintainer email="me@example.com">Some One</maintainer>
  <maintainer email="you@example.com">Some Body</maintainer>
  <license>Apache License 2.0</license>
  <url type="repository">https://example.com/repo</url>
  <url type="website">https://example.com</url>
</package>
"""


def isolated_tar() -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as tf:
        for name in ["opt/", "opt/ros/", "opt/ros/lyrical/", "opt/ros/lyrical/demo_pkg/",
                     "opt/ros/lyrical/demo_pkg/lib/"]:
            info = tarfile.TarInfo(name)
            info.type = tarfile.DIRTYPE
            tf.addfile(info)
        for name, data in [("opt/ros/lyrical/demo_pkg/lib/libdemo.so", b"\x7fELF..."),
                           ("opt/ros/lyrical/demo_pkg/share/demo_pkg/package.xml", b"<package/>")]:
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(data), 0o555
            tf.addfile(info, io.BytesIO(data))
    return out.getvalue()


def ar_members(data: bytes) -> dict:
    assert data.startswith(b"!<arch>\n")
    pos, members = 8, {}
    while pos < len(data):
        header = data[pos:pos + 60]
        name, size = header[:16].decode().strip(), int(header[48:58].decode())
        members[name] = data[pos + 60:pos + 60 + size]
        pos += 60 + size + (size % 2)
    return members


class RosPkgTest(unittest.TestCase):
    def test_parse_package_xml(self):
        pkg = ros_pkg.parse_package_xml(PACKAGE_XML)
        self.assertEqual(pkg.name, "demo_pkg")
        self.assertEqual(pkg.version, "1.2.3")
        self.assertEqual(pkg.description, "A demo package. With details.")
        self.assertEqual(pkg.maintainer, "Some One <me@example.com>")
        self.assertEqual(pkg.license, "Apache License 2.0")
        self.assertEqual(pkg.url, "https://example.com")

    def test_ros_package_name(self):
        self.assertEqual(ros_pkg.ros_package_name("lyrical", "rcl_interfaces"), "ros-lyrical-rcl-interfaces")

    def test_merge_tree(self):
        tree = ros_pkg.merge_tree(isolated_tar(), "demo_pkg")
        self.assertEqual(tree.prefix, "opt/ros/lyrical")
        self.assertEqual(tree.distro, "lyrical")
        self.assertIn("opt/ros/lyrical/lib/libdemo.so", tree.entries)
        self.assertIn("opt/ros/lyrical/share/demo_pkg/package.xml", tree.entries)
        self.assertNotIn("opt/ros/lyrical/demo_pkg", tree.entries)
        self.assertEqual(tree.entries["opt/ros/lyrical/lib/libdemo.so"].mode, 0o755)
        self.assertEqual(tree.entries["opt/ros/lyrical/share/demo_pkg/package.xml"].mode, 0o644)
        self.assertIn("opt/ros/lyrical/share", tree.entries)

    def test_merge_tree_without_package_directory(self):
        with self.assertRaisesRegex(ValueError, "other_pkg"):
            ros_pkg.merge_tree(isolated_tar(), "other_pkg")

    def test_isolated_tar_from_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            lib = os.path.join(tmp, "libdemo.so")
            with open(lib, "wb") as f:
                f.write(b"\x7fELF...")
            share = os.path.join(tmp, "share")  # a tree artifact
            os.makedirs(os.path.join(share, "demo_pkg"))
            with open(os.path.join(share, "demo_pkg", "package.xml"), "w") as f:
                f.write("<package/>")
            tar = ros_pkg.isolated_tar_from_manifest({
                "/opt/ros/lyrical/demo_pkg/lib/libdemo.so": lib,
                "/opt/ros/lyrical/demo_pkg/share": share,
            })
        tree = ros_pkg.merge_tree(tar, "demo_pkg")
        self.assertIn("opt/ros/lyrical/lib/libdemo.so", tree.entries)
        self.assertIn("opt/ros/lyrical/share/demo_pkg/package.xml", tree.entries)

    def test_isolated_tar_from_manifest_dereferences_inputs(self):
        # Bazel action inputs can be absolute symlinks into the output tree.
        with tempfile.TemporaryDirectory() as tmp:
            real = os.path.join(tmp, "real.so")
            with open(real, "wb") as f:
                f.write(b"\x7fELF...")
            link = os.path.join(tmp, "input.so")
            os.symlink(real, link)
            libdir = os.path.join(tmp, "lib")  # a tree with a relative soname link
            os.makedirs(libdir)
            with open(os.path.join(libdir, "libfoo.so.1"), "wb") as f:
                f.write(b"\x7fELF...")
            os.symlink("libfoo.so.1", os.path.join(libdir, "libfoo.so"))
            tar = ros_pkg.isolated_tar_from_manifest({
                "/opt/ros/lyrical/demo_pkg/lib/libdemo.so": link,
                "/opt/ros/lyrical/demo_pkg/lib/extra": libdir,
            })
        tree = ros_pkg.merge_tree(tar, "demo_pkg")
        entry = tree.entries["opt/ros/lyrical/lib/libdemo.so"]
        self.assertEqual(entry.type, tarfile.REGTYPE)
        self.assertEqual(entry.data, b"\x7fELF...")
        soname = tree.entries["opt/ros/lyrical/lib/extra/libfoo.so"]
        self.assertEqual(soname.type, tarfile.SYMTYPE)
        self.assertEqual(soname.linkname, "libfoo.so.1")

    def test_build_deb(self):
        tree = ros_pkg.merge_tree(isolated_tar(), "demo_pkg")
        pkg = ros_pkg.parse_package_xml(PACKAGE_XML)
        deb = ros_pkg.build_deb(tree, pkg, "1resolute", "amd64", ["libc6", "ros-lyrical-rcutils"])
        members = ar_members(deb)
        self.assertEqual(list(members), ["debian-binary", "control.tar.gz", "data.tar.gz"])
        self.assertEqual(members["debian-binary"], b"2.0\n")
        with tarfile.open(fileobj=io.BytesIO(gzip.decompress(members["control.tar.gz"]))) as tf:
            control = tf.extractfile("./control").read().decode()
        self.assertIn("Package: ros-lyrical-demo-pkg\n", control)
        self.assertIn("Version: 1.2.3-1resolute\n", control)
        self.assertIn("Architecture: amd64\n", control)
        self.assertIn("Depends: libc6, ros-lyrical-rcutils\n", control)
        self.assertIn("Maintainer: Some One <me@example.com>\n", control)
        with tarfile.open(fileobj=io.BytesIO(gzip.decompress(members["data.tar.gz"]))) as tf:
            names = tf.getnames()
        self.assertIn("./opt/ros/lyrical/lib/libdemo.so", names)
        # Reproducible.
        self.assertEqual(deb, ros_pkg.build_deb(tree, pkg, "1resolute", "amd64", ["libc6", "ros-lyrical-rcutils"]))

    def test_package_file_name(self):
        pkg = ros_pkg.parse_package_xml(PACKAGE_XML)
        self.assertEqual(ros_pkg.package_file_name("deb", "lyrical", pkg, "1resolute", "amd64"),
                         "ros-lyrical-demo-pkg_1.2.3-1resolute_amd64.deb")
        self.assertEqual(ros_pkg.package_file_name("rpm", "lyrical", pkg, "1.el10", "x86_64"),
                         "ros-lyrical-demo-pkg-1.2.3-1.el10.x86_64.rpm")

    def test_rpm_macros(self):
        macros = ros_pkg.rpm_macros("%__mkdir @__MKDIR@\n%__git @__GIT@\n%_db_backend @DB_BACKEND@\n")
        self.assertEqual(macros, "%__mkdir /usr/bin/env mkdir\n%__git /bin/false\n%_db_backend dummy\n")

    def test_rpm_spec(self):
        tree = ros_pkg.merge_tree(isolated_tar(), "demo_pkg")
        pkg = ros_pkg.parse_package_xml(PACKAGE_XML)
        spec = ros_pkg.rpm_spec(tree, pkg, "1.el10", ["glibc"])
        self.assertIn("Name: ros-lyrical-demo-pkg\n", spec)
        self.assertIn("Release: 1.el10\n", spec)
        self.assertIn("Requires: glibc\n", spec)
        self.assertIn('"/opt/ros/lyrical/lib"\n', spec)
        self.assertIn('"/opt/ros/lyrical/share"\n', spec)
        self.assertNotIn('"/opt/ros/lyrical"\n', spec)

    def test_setup_sh(self):
        text = ros_pkg.setup_sh("opt/ros/lyrical", "3.14")
        self.assertIn("export ROS_DISTRO=lyrical\n", text)
        self.assertIn('/opt/ros/lyrical/lib/python3.14/site-packages', text)


if __name__ == "__main__":
    unittest.main()
