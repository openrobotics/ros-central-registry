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

import io
import subprocess
import tarfile
import unittest

from tools.ci import rosdistro_lib


class TestListNewTags(unittest.TestCase):

    def _fake_run(self, tag_names):
        class _FakeResult:
            stdout = "\n".join(tag_names) + "\n"

        def _run(*args, **kwargs):
            return _FakeResult()
        return _run

    def test_only_returns_tags_newer_than_latest_bootstrapped(self):
        # lyrical/2026-05-22 predates the already-bootstrapped 2026-06-08
        # and was intentionally never bootstrapped -- must not resurface.
        tags = ["lyrical/2026-05-22", "lyrical/2026-06-08", "lyrical/2026-06-23", "rolling/2026-01-21"]
        original_run = subprocess.run
        rosdistro_lib.subprocess.run = self._fake_run(tags)
        try:
            result = rosdistro_lib.list_new_tags("lyrical", {"lyrical.2026-06-08"})
        finally:
            rosdistro_lib.subprocess.run = original_run
        self.assertEqual(result, ["2026-06-23"])

    def test_no_prior_bootstrap_returns_everything(self):
        tags = ["lyrical/2026-05-22", "lyrical/2026-06-08"]
        original_run = subprocess.run
        rosdistro_lib.subprocess.run = self._fake_run(tags)
        try:
            result = rosdistro_lib.list_new_tags("lyrical", set())
        finally:
            rosdistro_lib.subprocess.run = original_run
        self.assertEqual(result, ["2026-05-22", "2026-06-08"])


def _xml(name, version="1.2.3", deps=()):
    return (
        '<?xml version="1.0"?><package format="3">'
        f"<name>{name}</name><version>{version}</version>"
        + "".join(f"<depend>{d}</depend>" for d in deps)
        + "</package>"
    )


def _tarball(top_dir, files):
    """A .tar.gz (bytes) holding `files` ({relative path: content}) under top_dir/."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        dirs = {top_dir}
        for path in files:
            parts = path.split("/")[:-1]
            for i in range(len(parts)):
                dirs.add(top_dir + "/" + "/".join(parts[: i + 1]))
        for d in sorted(dirs):
            info = tarfile.TarInfo(d)
            info.type = tarfile.DIRTYPE
            tar.addfile(info)
        for path, content in files.items():
            data = content.encode()
            info = tarfile.TarInfo(f"{top_dir}/{path}")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


class TestParsePackageXml(unittest.TestCase):

    def test_name_version_and_dependencies(self):
        parsed = rosdistro_lib.parse_package_xml(_xml("foo", "2.0.1", ["rclcpp"]))
        self.assertEqual((parsed.name, parsed.version, parsed.dependencies), ("foo", "2.0.1", {"rclcpp"}))

    def test_missing_version_is_an_error(self):
        with self.assertRaises(ValueError):
            rosdistro_lib.parse_package_xml("<package><name>foo</name></package>")


class TestSelectPackageDirs(unittest.TestCase):

    def test_ignore_markers_and_nested_packages(self):
        kept, skipped = rosdistro_lib.select_package_dirs(
            ["", "sub/a", "sub/a/test/fixture", "ignored/b", "ignored/deeper/c", "d"],
            ignored_dirs=["ignored"],
        )
        # The root package.xml makes every other package nested in it.
        self.assertEqual(kept, [""])
        self.assertIn(("sub/a", "nested inside another package"), skipped)
        self.assertIn(("ignored/b", "ignore marker"), skipped)
        self.assertIn(("ignored/deeper/c", "ignore marker"), skipped)

    def test_sibling_packages_are_all_kept(self):
        kept, skipped = rosdistro_lib.select_package_dirs(
            ["rclcpp", "rclcpp_action", "rclcpp/test/resources/pkg"], ignored_dirs=[])
        self.assertEqual(kept, ["rclcpp", "rclcpp_action"])
        self.assertEqual(skipped, [("rclcpp/test/resources/pkg", "nested inside another package")])

    def test_marker_in_the_package_directory_itself(self):
        kept, _ = rosdistro_lib.select_package_dirs(["a", "b"], ignored_dirs=["b"])
        self.assertEqual(kept, ["a"])


class TestScanSourceArchive(unittest.TestCase):

    def test_finds_packages_and_applies_rules(self):
        data = _tarball("rclcpp-32.0.7", {
            "rclcpp/package.xml": _xml("rclcpp", "32.0.7", ["rcl"]),
            "rclcpp/test/resources/package.xml": _xml("fixture"),
            "test_rclcpp/package.xml": _xml("test_rclcpp", "32.0.7"),
            "experimental/package.xml": _xml("experimental"),
            "experimental/COLCON_IGNORE": "",
            "broken/package.xml": "<package>",
            "README.md": "hi",
        })
        scanned = rosdistro_lib.scan_source_archive(data)
        self.assertEqual(scanned.top_dir, "rclcpp-32.0.7")
        by_name = {p.name: p for p in scanned.packages}
        self.assertEqual(set(by_name), {"rclcpp", "test_rclcpp"})
        self.assertEqual(by_name["rclcpp"].path, "rclcpp")
        self.assertEqual(by_name["rclcpp"].dependencies, {"rcl"})
        reasons = dict(scanned.skipped)
        self.assertEqual(reasons["experimental"], "ignore marker")
        self.assertEqual(reasons["rclcpp/test/resources"], "nested inside another package")
        self.assertIn("unparseable", reasons["broken"])

    def test_single_package_at_root(self):
        scanned = rosdistro_lib.scan_source_archive(_tarball("rcutils-7.1.4", {"package.xml": _xml("rcutils")}))
        self.assertEqual([(p.name, p.path) for p in scanned.packages], [("rcutils", "")])


class TestResolveRepositories(unittest.TestCase):

    def test_release_and_source_fields(self):
        repos = rosdistro_lib.resolve_repositories({"repositories": {
            "rclcpp": {
                "release": {
                    "url": "https://github.com/ros2-gbp/rclcpp-release.git", "version": "32.0.7-1",
                    "packages": ["rclcpp", "rclcpp_action"], "tags": {"release": "release/lyrical/{package}/{version}"},
                },
                "source": {"type": "git", "url": "https://github.com/ros2/rclcpp.git", "version": "rolling"},
            },
            "rcutils": {"release": {
                "url": "https://github.com/ros2-gbp/rcutils-release.git", "version": "7.1.4-2",
                "tags": {"release": "release/lyrical/{package}/{version}"},
            }},
            "doc_only": {"doc": {"type": "git", "url": "https://github.com/x/y.git", "version": "main"}},
        }})
        self.assertEqual(set(repos), {"rclcpp", "rcutils"})
        self.assertEqual(repos["rclcpp"].upstream_version, "32.0.7")
        self.assertEqual(repos["rclcpp"].released_packages, ["rclcpp", "rclcpp_action"])
        self.assertEqual(repos["rclcpp"].source_url, "https://github.com/ros2/rclcpp.git")
        self.assertEqual(repos["rcutils"].released_packages, ["rcutils"])
        self.assertIsNone(repos["rcutils"].source_url)

    def test_strip_debian_increment(self):
        self.assertEqual(rosdistro_lib.strip_debian_increment("32.0.7-1"), "32.0.7")
        self.assertEqual(rosdistro_lib.strip_debian_increment("1.0.0-rc1"), "1.0.0-rc1")
        self.assertEqual(rosdistro_lib.strip_debian_increment("2026.11.11"), "2026.11.11")


class TestChooseSourceArchive(unittest.TestCase):

    def _repo(self, **kwargs):
        defaults = dict(
            name="foo", release_version="1.2.3-1", release_url="https://github.com/ros2-gbp/foo-release.git",
            release_tag_template="release/lyrical/{package}/{version}", released_packages=["foo"],
            source_url="https://github.com/org/foo.git")
        defaults.update(kwargs)
        return rosdistro_lib.RepoRelease(**defaults)

    def test_prefers_the_upstream_tag(self):
        archive = rosdistro_lib.choose_source_archive(self._repo(), {"v1.2.3", "1.2.2"}, {"upstream/1.2.3"})
        self.assertEqual(archive.kind, "source")
        self.assertEqual(archive.url, "https://github.com/org/foo/archive/refs/tags/v1.2.3.tar.gz")

    def test_source_archive_override(self):
        archive = rosdistro_lib.choose_source_archive(self._repo(name="robotraconteur"), None, None)
        self.assertEqual(archive.kind, "source")
        self.assertEqual(
            archive.url,
            "https://github.com/robotraconteur/robotraconteur/releases/download/v1.2.3/RobotRaconteur-1.2.3-Source.tar.gz")

    def test_prefer_gbp_snapshot_list(self):
        archive = rosdistro_lib.choose_source_archive(
            self._repo(name="gtsam"), {"1.2.3"}, {"upstream/1.2.3"})
        self.assertEqual(archive.kind, "gbp")

    def test_falls_back_to_the_gbp_upstream_snapshot(self):
        archive = rosdistro_lib.choose_source_archive(self._repo(), {"1.2.2"}, {"upstream/1.2.3"})
        self.assertEqual(archive.kind, "gbp")
        self.assertEqual(archive.url, "https://github.com/ros2-gbp/foo-release/archive/refs/tags/upstream/1.2.3.tar.gz")

    def test_non_github_source_uses_gbp(self):
        repo = self._repo(source_url="https://gitlab.com/org/foo.git")
        self.assertEqual(rosdistro_lib.choose_source_archive(repo, {"1.2.3"}, {"upstream/1.2.3"}).kind, "gbp")

    def test_nothing_available(self):
        self.assertIsNone(rosdistro_lib.choose_source_archive(self._repo(), None, None))

    def test_candidate_tags_include_package_prefixed_forms(self):
        tags = rosdistro_lib.candidate_source_tags(self._repo(released_packages=["foo_core"]))
        self.assertEqual(tags[:2], ["1.2.3", "v1.2.3"])
        self.assertIn("foo_core-1.2.3", tags)

    def test_github_owner_repo(self):
        self.assertEqual(rosdistro_lib.github_owner_repo("https://github.com/ros2/rclcpp.git"), ("ros2", "rclcpp"))
        self.assertEqual(rosdistro_lib.github_owner_repo("https://github.com/ros2/rclcpp"), ("ros2", "rclcpp"))
        self.assertIsNone(rosdistro_lib.github_owner_repo("https://gitlab.com/a/b.git"))


class TestParsePackageXmlDependencies(unittest.TestCase):

    def test_every_rep149_depend_tag_is_collected(self):
        xml = (
            '<?xml version="1.0"?>'
            '<package format="3">'
            "<name>foo</name>"
            "<buildtool_depend>ament_cmake</buildtool_depend>"
            "<buildtool_export_depend>ament_cmake_core</buildtool_export_depend>"
            "<build_depend>rcutils</build_depend>"
            "<build_export_depend>rcpputils</build_export_depend>"
            "<depend>rclcpp</depend>"
            "<exec_depend>rosidl_default_runtime</exec_depend>"
            "<run_depend>legacy_pkg</run_depend>"
            "<test_depend>ament_lint_auto</test_depend>"
            "<doc_depend>rosdoc2</doc_depend>"
            "</package>"
        )
        self.assertEqual(rosdistro_lib.parse_package_xml_dependencies(xml), {
            "ament_cmake", "ament_cmake_core", "rcutils", "rcpputils", "rclcpp",
            "rosidl_default_runtime", "legacy_pkg", "ament_lint_auto", "rosdoc2",
        })

    def test_non_depend_tags_are_ignored(self):
        xml = (
            '<package format="3">'
            "<name>foo</name>"
            "<version>1.0.0</version>"
            "<maintainer email=\"a@b.c\">A</maintainer>"
            "<license>Apache-2.0</license>"
            "<export><build_type>ament_cmake</build_type></export>"
            "</package>"
        )
        self.assertEqual(rosdistro_lib.parse_package_xml_dependencies(xml), set())

    def test_conditional_deps_are_evaluated_for_ros2(self):
        xml = (
            '<package format="3">'
            "<name>foo</name>"
            '<buildtool_depend condition="$ROS_VERSION == 1">catkin</buildtool_depend>'
            '<buildtool_depend condition="$ROS_VERSION == 2">ament_cmake</buildtool_depend>'
            '<depend condition="$ROS_DISTRO != humble">unknown_var_kept</depend>'
            "</package>"
        )
        self.assertEqual(
            rosdistro_lib.parse_package_xml_dependencies(xml), {"ament_cmake", "unknown_var_kept"})

    def test_whitespace_stripped_and_empty_skipped(self):
        xml = (
            '<package format="3">'
            "<name>foo</name>"
            "<depend>\n  rclcpp\n</depend>"
            "<depend></depend>"
            "</package>"
        )
        self.assertEqual(rosdistro_lib.parse_package_xml_dependencies(xml), {"rclcpp"})


class TestEvaluateCondition(unittest.TestCase):
    def test_conditions(self):
        ev = rosdistro_lib.evaluate_condition
        self.assertTrue(ev(None))
        self.assertTrue(ev("$ROS_VERSION == 2"))
        self.assertFalse(ev("$ROS_VERSION == 1"))
        self.assertTrue(ev("$ROS_VERSION >= 2 and $ROS_PYTHON_VERSION == 3"))
        self.assertFalse(ev("$ROS_PYTHON_VERSION == 2 or $ROS_VERSION != 2"))
        self.assertTrue(ev("($ROS_VERSION == 1 or $ROS_VERSION == 2) and $ROS_PYTHON_VERSION == 3"))
        self.assertTrue(ev("$ROS_DISTRO == noetic"))  # unknown variable: keep
        self.assertTrue(ev("$ROS_VERSION =="))  # malformed: keep


class TestMissingSubmodules(unittest.TestCase):
    GITMODULES = (
        '[submodule "a"]\n\tpath = pkg_a/external/lib\n\turl = https://x\n'
        '[submodule "b"]\n\tpath = other/lib\n\turl = https://y\n'
    )

    def test_reports_empty_submodules_inside_packages(self):
        data = _tarball("repo-1.0", {".gitmodules": self.GITMODULES, "pkg_a/package.xml": _xml("pkg_a")})
        self.assertEqual(rosdistro_lib.missing_submodules(data, ["pkg_a"]), ["pkg_a/external/lib"])
        self.assertEqual(rosdistro_lib.missing_submodules(data, [""]), ["other/lib", "pkg_a/external/lib"])
        self.assertEqual(rosdistro_lib.missing_submodules(data, ["pkg_b"]), [])

    def test_populated_submodules_and_no_gitmodules(self):
        data = _tarball("repo-1.0", {
            ".gitmodules": self.GITMODULES, "pkg_a/package.xml": _xml("pkg_a"), "pkg_a/external/lib/x.h": ""})
        self.assertEqual(rosdistro_lib.missing_submodules(data, ["pkg_a"]), [])
        self.assertEqual(rosdistro_lib.missing_submodules(_tarball("r", {"package.xml": _xml("p")}), [""]), [])

    def test_archive_has_files_under(self):
        data = _tarball("repo-1.0", {"pkg_a/external/lib/x.h": ""})
        self.assertTrue(rosdistro_lib.archive_has_files_under(data, ["pkg_a/external/lib"]))
        self.assertFalse(rosdistro_lib.archive_has_files_under(data, ["pkg_a/external/lib", "other/lib"]))


if __name__ == "__main__":
    unittest.main()
