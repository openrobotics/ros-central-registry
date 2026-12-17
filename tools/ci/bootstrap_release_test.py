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
import json
import shutil
import tarfile
import tempfile
import unittest
from pathlib import Path

from tools.ci import bootstrap_release


class TestAlreadyBootstrappedDates(unittest.TestCase):

    def setUp(self):
        self.modules_dir = Path(tempfile.mkdtemp())
        (self.modules_dir / "ros").mkdir()

    def tearDown(self):
        shutil.rmtree(self.modules_dir)

    def test_extracts_dates_from_rcr_versions(self):
        for name in ["0.0.0", "lyrical.2026-06-08.rcr.0", "lyrical.2026-06-08.rcr.1", "lyrical.2026-10-05.rcr.0", "rolling.2026-01-21.rcr.0"]:
            (self.modules_dir / "ros" / name).mkdir()
        result = bootstrap_release.already_bootstrapped_dates(self.modules_dir, "lyrical")
        self.assertEqual(result, {"lyrical.2026-06-08", "lyrical.2026-10-05"})

    def test_missing_ros_dir_returns_empty(self):
        shutil.rmtree(self.modules_dir / "ros")
        self.assertEqual(bootstrap_release.already_bootstrapped_dates(self.modules_dir, "lyrical"), set())


class TestRenderModuleDotBazel(unittest.TestCase):

    def test_includes_bcr_and_rcr_deps_plus_forced_rosdistro(self):
        content = bootstrap_release.render_module_dot_bazel(
            "rclcpp", "32.0.0-1.rcr.0", {"rcutils": "7.1.1-3.rcr.0"}, "lyrical", "2026-06-23")
        self.assertIn('module(\n    name = "rclcpp",\n    version = "32.0.0-1.rcr.0",', content)
        self.assertIn('bazel_dep(name = "rules_python", version = "2.4.5")', content)
        self.assertIn('bazel_dep(name = "rcutils", version = "7.1.1-3.rcr.0")', content)
        self.assertIn('bazel_dep(name = "rosdistro", version = "lyrical.2026-06-23.rcr.0")', content)
        self.assertIn('pip_ros = use_extension("@rosdistro//python:defs.bzl", "pip_ros")', content)

    def test_explicit_rosdistro_pin_overrides_default_fallback(self):
        content = bootstrap_release.render_module_dot_bazel(
            "rclcpp", "32.0.0-1.rcr.0", {"rosdistro": "lyrical.2026-06-23.rcr.1"}, "lyrical", "2026-06-23")
        self.assertIn('bazel_dep(name = "rosdistro", version = "lyrical.2026-06-23.rcr.1")', content)
        self.assertEqual(content.count('name = "rosdistro"'), 1)


    def test_custom_body_skips_generic_rcr_section(self):
        content = bootstrap_release.render_module_dot_bazel(
            "rosdistro", "lyrical.2026-06-23", {}, "lyrical", "2026-06-23",
            custom_body=bootstrap_release.ROSDISTRO_CUSTOM_BODY)
        self.assertNotIn("# RCR Dependencies", content)
        self.assertIn('bazel_dep(name = "assimp", version = "6.0.3")', content)
        self.assertIn('hub_name = "pip_ros"', content)

    def test_rules_qt_is_replaced_by_from_source_qt(self):
        for content in (
                bootstrap_release.render_module_dot_bazel(
                    "rclcpp", "32.0.0-1", {}, "lyrical", "2026-06-23"),
                bootstrap_release.render_module_dot_bazel(
                    "rosdistro", "lyrical.2026-06-23", {}, "lyrical", "2026-06-23",
                    custom_body=bootstrap_release.ROSDISTRO_CUSTOM_BODY)):
            self.assertNotIn("rules_qt", content)
            self.assertNotIn("qt.install(", content)
            for name in bootstrap_release.QT_MODULES:
                self.assertIn(
                    f'bazel_dep(name = "{name}", version = "{bootstrap_release.QT_VERSION}")',
                    content,
                )
            # No trailing blank line (buildifier).
            self.assertTrue(content.endswith(")\n"), content[-80:])


class TestSelectTags(unittest.TestCase):

    DATES = ["2026-06-23", "2026-08-07", "2026-10-05"]

    def test_default_keeps_every_tag_in_order(self):
        self.assertEqual(bootstrap_release.select_tags(self.DATES, only_latest=False), self.DATES)

    def test_only_latest_keeps_newest(self):
        self.assertEqual(bootstrap_release.select_tags(self.DATES, only_latest=True), ["2026-10-05"])

    def test_only_latest_on_empty_is_empty(self):
        self.assertEqual(bootstrap_release.select_tags([], only_latest=True), [])


class TestRenderStubModuleDotBazel(unittest.TestCase):

    def test_matches_real_stub_shape(self):
        content = bootstrap_release.render_stub_module_dot_bazel("rclcpp")
        self.assertIn('module(\n    name = "rclcpp",\n    version = "0.0.0",\n    bazel_compatibility = [">=7.2.1"],\n)\n', content)
        self.assertNotIn("bazel_dep", content)


class TestDeriveHomepage(unittest.TestCase):

    def test_truncates_github_url_to_owner_repo(self):
        self.assertEqual(
            bootstrap_release.derive_homepage(
                "https://github.com/ros2-gbp/rcutils-release/archive/refs/tags/release/lyrical/rcutils/7.1.1-3.tar.gz"),
            "https://github.com/ros2-gbp/rcutils-release",
        )

    def test_non_github_url_passthrough(self):
        url = "https://example.com/foo.tar.gz"
        self.assertEqual(bootstrap_release.derive_homepage(url), url)


class TestWriteMetadataJsonIfMissing(unittest.TestCase):

    def setUp(self):
        self.pkg_dir = Path(tempfile.mkdtemp()) / "some_pkg"

    def tearDown(self):
        shutil.rmtree(self.pkg_dir.parent)

    def test_creates_fresh_metadata(self):
        bootstrap_release.write_metadata_json_if_missing(
            self.pkg_dir, "https://github.com/ros2-gbp/foo-release/archive/x.tar.gz", "1.0.0")
        with open(self.pkg_dir / "metadata.json") as f:
            metadata = json.load(f)
        self.assertEqual(metadata["versions"], ["1.0.0"])
        self.assertEqual(metadata["homepage"], "https://github.com/ros2-gbp/foo-release")
        self.assertEqual(metadata["yanked_versions"], {})

    def test_appends_to_existing_metadata(self):
        self.pkg_dir.mkdir(parents=True)
        with open(self.pkg_dir / "metadata.json", "w") as f:
            json.dump({"homepage": "x", "maintainers": [], "versions": ["1.0.0"], "yanked_versions": {}}, f)
        bootstrap_release.write_metadata_json_if_missing(self.pkg_dir, "unused", "2.0.0")
        with open(self.pkg_dir / "metadata.json") as f:
            metadata = json.load(f)
        self.assertEqual(metadata["versions"], ["1.0.0", "2.0.0"])


RCR_PINS = {"rclcpp": "32.0.0-1.rcr.0", "rosdistro": "lyrical.2026-10-05.rcr.0"}


def _legacy_module(version: str = "1.2.3-1.rcr.2") -> str:
    """A MODULE.bazel as an older bootstrap would have rendered it."""
    return (
        bootstrap_release.bzlmod_lib.get_copyright_header()
        + "# ROS package information\n"
        + f'module(\n    name = "foo",\n    version = "{version}",\n    bazel_compatibility = [">=7.2.1"],\n)\n'
        + "\n# BCR dependencies\n"
        + 'bazel_dep(name = "aspect_rules_py", version = "1.11.7")\n'
        + 'bazel_dep(name = "bazel_skylib", version = "1.9.0")\n'
        + 'bazel_dep(name = "rules_rust", version = "0.71.3")\n'
        + "\n# RCR Dependencies\n"
        + 'bazel_dep(name = "rclcpp", version = "32.0.0-1.rcr.0")\n'
        + 'bazel_dep(name = "rosdistro", version = "lyrical.2026-10-05.rcr.0")\n'
        + bootstrap_release.LEGACY_BOOTSTRAP_TRAILERS[0]
        + '\nbazel_dep(name = "launch_ros", version = "0.29.9-1.rcr.0")\n'
    )


class TestParseAndRefreshModuleDotBazel(unittest.TestCase):
    def test_fresh_module_is_current_and_roundtrips(self):
        fresh = bootstrap_release.render_module_dot_bazel("foo", "1.2.3-1.rcr.0", RCR_PINS, "lyrical", "2026-10-05")
        parsed = bootstrap_release.parse_module_dot_bazel(fresh)
        self.assertTrue(parsed.boilerplate_is_current)
        self.assertEqual(parsed.rcr_deps, RCR_PINS)
        self.assertEqual(bootstrap_release.refresh_module_dot_bazel(fresh)[0], fresh)

    def test_legacy_module_is_rerendered_keeping_rcr_pins(self):
        new_text, parsed = bootstrap_release.refresh_module_dot_bazel(_legacy_module())
        self.assertFalse(parsed.boilerplate_is_current)
        self.assertEqual(parsed.dropped_bcr_deps, {"aspect_rules_py": "1.11.7", "rules_rust": "0.71.3"})
        self.assertEqual(parsed.stale_bcr_deps, {"bazel_skylib": "1.9.0"})
        self.assertIn("rules_cc", parsed.missing_bcr_deps)
        # The dep appended after the trailer is folded back into the RCR block.
        self.assertEqual(parsed.rcr_deps, dict(RCR_PINS, launch_ros="0.29.9-1.rcr.0"))
        self.assertEqual(
            new_text,
            bootstrap_release.render_module_dot_bazel("foo", "1.2.3-1.rcr.2", parsed.rcr_deps, "lyrical", "2026-10-05"),
        )
        self.assertNotIn("aspect_rules_py", new_text)

    def test_new_version_override(self):
        new_text, _ = bootstrap_release.refresh_module_dot_bazel(_legacy_module(), new_version="1.2.3-1.rcr.3")
        self.assertIn('version = "1.2.3-1.rcr.3"', new_text)

    def test_refuses_unrecognized_content(self):
        text = _legacy_module().replace("# RCR Dependencies\n", '# RCR Dependencies\nlocal_path_override(module_name = "x", path = "y")\n')
        with self.assertRaisesRegex(ValueError, "unrecognized"):
            bootstrap_release.refresh_module_dot_bazel(text)

    def test_refuses_hand_edited_trailer(self):
        text = _legacy_module().replace('version = "6.8.3"', 'version = "6.9.0"')
        with self.assertRaisesRegex(ValueError, "trailer"):
            bootstrap_release.refresh_module_dot_bazel(text)

    def test_known_legacy_trailer_is_rerendered(self):
        text = _legacy_module()
        for legacy in bootstrap_release.LEGACY_BOOTSTRAP_TRAILERS:
            old = text.replace(bootstrap_release.LEGACY_BOOTSTRAP_TRAILERS[0], legacy)
            parsed = bootstrap_release.parse_module_dot_bazel(old)
            self.assertFalse(parsed.trailer_matches)
            self.assertTrue(parsed.trailer_is_legacy)
            new_text, _ = bootstrap_release.refresh_module_dot_bazel(old)
            self.assertIn(bootstrap_release.BOOTSTRAP_TRAILER, new_text)
            self.assertNotIn('os = "linux",', new_text)
            self.assertNotIn("rules_qt", new_text)

    def test_refuses_custom_body(self):
        text = bootstrap_release.render_module_dot_bazel(
            "rosdistro", "lyrical.2026-10-05.rcr.0", {}, "lyrical", "2026-10-05",
            custom_body=bootstrap_release.ROSDISTRO_CUSTOM_BODY)
        with self.assertRaises(ValueError):
            bootstrap_release.refresh_module_dot_bazel(text)


def _module(name: str, version: str, rcr: dict, extra_after_rcr: str = "") -> str:
    """A MODULE.bazel shaped like the registry's, with a hand edit after the RCR block."""
    text = (
        bootstrap_release.bzlmod_lib.get_copyright_header()
        + "# ROS package information\n"
        + f'module(\n    name = "{name}",\n    version = "{version}",\n    bazel_compatibility = [">=7.2.1"],\n)\n'
        + "\n# BCR dependencies\n"
        + 'bazel_dep(name = "rules_cc", version = "0.2.26")\n'
        + "\n# RCR Dependencies\n"
        + "".join(f'bazel_dep(name = "{n}", version = "{v}")\n' for n, v in sorted(rcr.items()))
        + extra_after_rcr
        + bootstrap_release.BOOTSTRAP_TRAILER
    )
    return text


class TestEditModuleDotBazel(unittest.TestCase):
    RCR_NAMES = {"rcl", "rclcpp", "rcutils", "rosdistro", "tracetools"}

    def test_sets_version_and_repins_removes_and_adds_rcr_deps(self):
        old = _module("rclcpp", "32.0.3-1.rcr.5", {
            "rcl": "10.4.5-1.rcr.3", "rcutils": "7.1.3-1.rcr.2", "rosdistro": "lyrical.2026-10-05.rcr.13",
        })
        new = bootstrap_release.edit_module_dot_bazel(old, "32.0.7.rcr.0", {
            "rcl": "10.4.8.rcr.0", "tracetools": "8.10.3.rcr.0", "rosdistro": "lyrical.2026-12-04.rcr.0",
        }, self.RCR_NAMES)
        expected = _module("rclcpp", "32.0.7.rcr.0", {
            "rcl": "10.4.8.rcr.0", "tracetools": "8.10.3.rcr.0", "rosdistro": "lyrical.2026-12-04.rcr.0",
        })
        self.assertEqual(new, expected)

    def test_leaves_bcr_deps_extensions_and_hand_edits_alone(self):
        hand_edit = 'single_version_override(module_name = "rcl", version = "1")\n'
        old = _module("foo", "1.0.0-1.rcr.0", {"rcl": "1-1.rcr.0"}, extra_after_rcr=hand_edit)
        new = bootstrap_release.edit_module_dot_bazel(old, "1.0.1.rcr.0", {"rcl": "2.rcr.0"}, self.RCR_NAMES)
        self.assertIn('bazel_dep(name = "rules_cc", version = "0.2.26")', new)
        self.assertIn(hand_edit, new)
        self.assertIn(bootstrap_release.BOOTSTRAP_TRAILER, new)
        self.assertIn('bazel_dep(name = "rcl", version = "2.rcr.0")', new)

    def test_names_outside_rcr_names_are_never_touched(self):
        old = _module("foo", "1.0.0-1.rcr.0", {"rcl": "1-1.rcr.0"})
        new = bootstrap_release.edit_module_dot_bazel(old, "1.0.1.rcr.0", {}, self.RCR_NAMES)
        self.assertIn('bazel_dep(name = "rules_cc", version = "0.2.26")', new)
        self.assertNotIn('name = "rcl"', new)

    def test_keeps_extra_bazel_dep_attributes(self):
        old = _module("foo", "1.0.0-1.rcr.0", {}).replace(
            "# RCR Dependencies\n",
            '# RCR Dependencies\nbazel_dep(name = "rcl", version = "1-1.rcr.0", dev_dependency = True)\n')
        new = bootstrap_release.edit_module_dot_bazel(old, "1.0.1.rcr.0", {"rcl": "2.rcr.0"}, self.RCR_NAMES)
        self.assertIn('bazel_dep(name = "rcl", version = "2.rcr.0", dev_dependency = True)', new)

    def test_without_existing_rcr_deps_inserts_under_rcr_header(self):
        old = _module("foo", "1.0.0-1.rcr.0", {})
        new = bootstrap_release.edit_module_dot_bazel(old, "1.0.1.rcr.0", {"rosdistro": "r.rcr.0"}, self.RCR_NAMES)
        self.assertIn('# RCR Dependencies\nbazel_dep(name = "rosdistro", version = "r.rcr.0")\n', new)

    def test_without_rcr_header_appends_after_last_bazel_dep(self):
        old = _module("foo", "1.0.0-1.rcr.0", {}).replace("\n# RCR Dependencies\n", "\n")
        new = bootstrap_release.edit_module_dot_bazel(old, "1.0.1.rcr.0", {"rosdistro": "r.rcr.0"}, self.RCR_NAMES)
        self.assertIn(
            'bazel_dep(name = "rules_cc", version = "0.2.26")\nbazel_dep(name = "rosdistro", version = "r.rcr.0")\n', new)

    def test_rejects_text_without_module_block(self):
        with self.assertRaises(ValueError):
            bootstrap_release.edit_module_dot_bazel("bazel_dep(name = \"x\", version = \"1\")\n", "1", {}, set())


class TestReadRcrPins(unittest.TestCase):
    def test_only_returns_modules_in_the_registry(self):
        with tempfile.TemporaryDirectory() as tmp:
            modules = Path(tmp)
            (modules / "rcl").mkdir()
            module = modules / "MODULE.bazel"
            module.write_text(_module("ros", "x", {"rcl": "1.rcr.0"}))
            self.assertEqual(bootstrap_release.read_rcr_pins(module, modules), {"rcl": "1.rcr.0"})


class TestVersions(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_base_module_version(self):
        self.assertEqual(bootstrap_release.base_module_version("rclcpp", "32.0.7", "lyrical", "2026-12-04"), "32.0.7")
        self.assertEqual(
            bootstrap_release.base_module_version("desktop", "0.13.1", "lyrical", "2026-12-04"), "lyrical.2026-12-04")

    def test_next_free_version(self):
        pkg = self.tmp / "pkg"
        self.assertEqual(bootstrap_release.next_free_version(pkg, "2.4.5"), "2.4.5.rcr.0")
        for name in ("2.4.5-1.rcr.4", "1.0.0.rcr.0", "1.0.0.rcr.3"):
            (pkg / name).mkdir(parents=True)
        # The Debian-incremented scheme doesn't collide with the package.xml one.
        self.assertEqual(bootstrap_release.next_free_version(pkg, "2.4.5"), "2.4.5.rcr.0")
        self.assertEqual(bootstrap_release.next_free_version(pkg, "1.0.0"), "1.0.0.rcr.4")

    def test_previous_version_prefers_the_base_release_pin(self):
        pkg = self.tmp / "pkg"
        for name in ("0.0.0", "1.0.0-1.rcr.0", "1.0.0-1.rcr.1"):
            (pkg / name).mkdir(parents=True)
            (pkg / name / "MODULE.bazel").write_text("")
        self.assertEqual(bootstrap_release.previous_version(pkg, {"pkg": "1.0.0-1.rcr.0"}, "pkg"), "1.0.0-1.rcr.0")
        # Not in the base release: the newest real version.
        self.assertEqual(bootstrap_release.previous_version(pkg, {}, "pkg"), "1.0.0-1.rcr.1")
        self.assertIsNone(bootstrap_release.previous_version(self.tmp / "new", {}, "new"))

    def test_latest_release(self):
        for name in ("0.0.0", "lyrical.2026-10-05.rcr.2", "lyrical.2026-10-05.rcr.10", "rolling.2027-01-01.rcr.0"):
            (self.tmp / "ros" / name).mkdir(parents=True)
        self.assertEqual(bootstrap_release.latest_release(self.tmp, "lyrical"), "lyrical.2026-10-05.rcr.10")
        self.assertIsNone(bootstrap_release.latest_release(self.tmp, "kilted"))


class TestFilterDependencies(unittest.TestCase):
    def test_keeps_release_packages_and_drops_self_and_forbidden(self):
        release = {"rcl", "rclcpp", "actionlib_msgs", "rosidl_runtime_c"}
        deps = {"rcl", "rclcpp", "libfoo-dev", "actionlib_msgs"}
        self.assertEqual(bootstrap_release.filter_dependencies("rclcpp", deps, release), {"rcl"})

    def test_adds_extra_package_deps(self):
        self.assertEqual(
            bootstrap_release.filter_dependencies("rosidl_generator_c", set(), {"rosidl_runtime_c"}),
            {"rosidl_runtime_c"})


def _repo(**kwargs):
    defaults = dict(
        name="foo", release_version="1.2.3-1", release_url="https://github.com/ros2-gbp/foo-release.git",
        release_tag_template="release/lyrical/{package}/{version}", released_packages=["foo", "foo_msgs"],
        source_url="https://github.com/org/foo.git")
    defaults.update(kwargs)
    return bootstrap_release.rosdistro_lib.RepoRelease(**defaults)


def _pkg(name, version="1.2.3"):
    return bootstrap_release.ResolvedPackage(name, version, set(), "u", "i", "p", "foo", True, "source")


class TestValidateReleasedPackages(unittest.TestCase):
    def test_ok(self):
        self.assertIsNone(bootstrap_release.validate_released_packages(
            _repo(), [_pkg("foo"), _pkg("foo_msgs"), _pkg("test_foo", "9")]))

    def test_missing_and_wrong_version(self):
        problem = bootstrap_release.validate_released_packages(_repo(), [_pkg("foo", "1.2.2")])
        self.assertIn("foo_msgs", problem)
        self.assertIn("foo 1.2.2", problem)

    def test_rejects_ros1_tags(self):
        ros1 = _pkg("foo")
        ros1.dependencies = {"rospy", "std_msgs"}
        problem = bootstrap_release.validate_released_packages(_repo(), [ros1, _pkg("foo_msgs")])
        self.assertIn("ROS 1 packages: foo", problem)


class TestPlanAndWriteRelease(unittest.TestCase):
    """End to end over a tiny registry: carry forward, new package, dropped package."""

    def setUp(self):
        self.modules = Path(tempfile.mkdtemp())
        base = "lyrical.2026-10-05.rcr.2"

        def add(name, version, module_text, overlay=False, patch=False):
            d = self.modules / name / version
            d.mkdir(parents=True)
            (d / "MODULE.bazel").write_text(module_text)
            source = {"integrity": "sha256-old", "url": "https://old", "strip_prefix": "old"}
            if overlay:
                (d / "overlay").mkdir()
                (d / "overlay" / "BUILD.bazel").write_text("# build\n")
            if patch:
                (d / "patches").mkdir()
                (d / "patches" / "fix.patch").write_text("--- a\n+++ b\n")
                source["patch_strip"] = 1
            (d / "source.json").write_text(json.dumps(source))
            (self.modules / name / "metadata.json").write_text(json.dumps(
                {"homepage": "h", "maintainers": [], "versions": [version], "yanked_versions": {}}))

        add("rosdistro", "lyrical.2026-10-05.rcr.13", _module("rosdistro", "lyrical.2026-10-05.rcr.13", {}))
        add("rcl", "10.4.5-1.rcr.3", _module("rcl", "10.4.5-1.rcr.3", {"rosdistro": "lyrical.2026-10-05.rcr.13"}),
            overlay=True, patch=True)
        add("gone", "1.0.0-1.rcr.0", _module("gone", "1.0.0-1.rcr.0", {"rosdistro": "lyrical.2026-10-05.rcr.13"}))
        add("ros", base, _module("ros", base, {
            "rcl": "10.4.5-1.rcr.3", "gone": "1.0.0-1.rcr.0", "rosdistro": "lyrical.2026-10-05.rcr.13"}))
        self.base = base

    def tearDown(self):
        shutil.rmtree(self.modules)

    def _resolution(self):
        def pkg(name, version, deps):
            return bootstrap_release.ResolvedPackage(
                name, version, deps, f"https://github.com/org/{name}/archive/refs/tags/{version}.tar.gz",
                "sha256-new", f"{name}-{version}", name, True, "source")
        return bootstrap_release.SourceResolution(
            packages={
                "rcl": pkg("rcl", "10.4.8", {"test_rcl", "libyaml-dev"}),
                "test_rcl": pkg("test_rcl", "10.4.8", {"rcl"}),
            },
            notes=[], skipped=[])

    def test_plans_versions_and_writes_modules(self):
        rosdistro_source = {"integrity": "sha256-r", "url": "https://github.com/ros/rosdistro/x.tar.gz",
                            "strip_prefix": "rosdistro-lyrical-2026-12-04"}
        plans, removed = bootstrap_release.plan_release(
            self.modules, self._resolution(), self.base, "lyrical", "2026-12-04", rosdistro_source)
        self.assertEqual(removed, ["gone"])
        self.assertEqual(plans["rcl"].version, "10.4.8.rcr.0")
        self.assertEqual(plans["rcl"].previous, "10.4.5-1.rcr.3")
        self.assertEqual(plans["rcl"].rcr_deps, {"test_rcl": "10.4.8.rcr.0", "rosdistro": "lyrical.2026-12-04.rcr.0"})
        self.assertIsNone(plans["test_rcl"].previous)
        self.assertTrue(plans["test_rcl"].new_package)
        self.assertEqual(plans["ros"].version, "lyrical.2026-12-04.rcr.0")
        self.assertEqual(set(plans["ros"].rcr_deps), {"rcl", "test_rcl", "rosdistro"})

        rcr_names = {"rcl", "gone", "rosdistro", "test_rcl", "ros"}
        for plan in plans.values():
            bootstrap_release.write_package(self.modules, plan, rcr_names, "lyrical", "2026-12-04")

        rcl = self.modules / "rcl" / "10.4.8.rcr.0"
        self.assertEqual(
            (rcl / "MODULE.bazel").read_text(),
            _module("rcl", "10.4.8.rcr.0", {"test_rcl": "10.4.8.rcr.0", "rosdistro": "lyrical.2026-12-04.rcr.0"}))
        source = json.loads((rcl / "source.json").read_text())
        self.assertEqual(source["url"], "https://github.com/org/rcl/archive/refs/tags/10.4.8.tar.gz")
        self.assertEqual(source["strip_prefix"], "rcl-10.4.8")
        self.assertEqual(source["patch_strip"], 1)
        self.assertIn("fix.patch", source["patches"])
        self.assertIn("BUILD.bazel", source["overlay"])
        self.assertEqual(json.loads((self.modules / "rcl" / "metadata.json").read_text())["versions"],
                         ["10.4.5-1.rcr.3", "10.4.8.rcr.0"])

        test_rcl = self.modules / "test_rcl"
        self.assertTrue((test_rcl / "0.0.0" / "MODULE.bazel").is_file())
        self.assertFalse((test_rcl / "10.4.8.rcr.0" / "overlay").exists())
        self.assertIn('bazel_dep(name = "rcl", version = "10.4.8.rcr.0")',
                      (test_rcl / "10.4.8.rcr.0" / "MODULE.bazel").read_text())
        self.assertEqual(json.loads((test_rcl / "metadata.json").read_text())["versions"], ["0.0.0", "10.4.8.rcr.0"])

        ros = (self.modules / "ros" / "lyrical.2026-12-04.rcr.0" / "MODULE.bazel").read_text()
        self.assertNotIn('"gone"', ros)
        self.assertIn('bazel_dep(name = "test_rcl", version = "10.4.8.rcr.0")', ros)
        rosdistro = self.modules / "rosdistro" / "lyrical.2026-12-04.rcr.0"
        self.assertIn('version = "lyrical.2026-12-04.rcr.0"', (rosdistro / "MODULE.bazel").read_text())
        self.assertEqual(json.loads((rosdistro / "source.json").read_text())["strip_prefix"],
                         "rosdistro-lyrical-2026-12-04")

    def test_carries_forward_hand_added_dependencies(self):
        rosdistro_source = {"integrity": "sha256-r", "url": "https://github.com/ros/rosdistro/x.tar.gz",
                            "strip_prefix": "rosdistro-lyrical-2026-12-04"}
        resolution = self._resolution()
        resolution.packages["launch_ros"] = bootstrap_release.ResolvedPackage(
            "launch_ros", "1.0.0", set(), "u", "sha256-x", "launch_ros-1.0.0", "launch_ros", True, "source")
        previous = {
            "rcl": bootstrap_release.PreviousDependencies(
                rcr_pins={"rosdistro", "launch_ros", "gone"}, package_xml={"gone"}),
            "rosdistro": bootstrap_release.PreviousDependencies(rcr_pins={"launch_ros", "gone"}, package_xml=None),
        }
        plans, _ = bootstrap_release.plan_release(
            self.modules, resolution, self.base, "lyrical", "2026-12-04", rosdistro_source, previous)
        self.assertEqual(set(plans["rcl"].rcr_deps), {"test_rcl", "launch_ros", "rosdistro"})
        self.assertEqual(plans["rosdistro"].rcr_deps, {"launch_ros": "1.0.0.rcr.0"})


class TestRenderReport(unittest.TestCase):
    def test_lists_version_regressions(self):
        def plan(name, version, previous):
            return bootstrap_release.PackagePlan(name, version, previous, {}, {}, "u", False)
        plans = {
            "a": plan("a", "0.0.1.rcr.0", "1.0.0.rcr.4"),
            "b": plan("b", "2.0.0.rcr.0", "2.0.0-1.rcr.3"),
        }
        resolution = bootstrap_release.SourceResolution(packages={}, notes=[], skipped=[])
        report = bootstrap_release.render_report("lyrical", "2026-12-04", "base", plans, [], resolution)
        self.assertIn("- a: 1.0.0.rcr.4 -> 0.0.1.rcr.0", report)
        self.assertNotIn("- b:", report)


class TestMergeDependencies(unittest.TestCase):
    def test_new_package(self):
        self.assertEqual(bootstrap_release.merge_dependencies({"a"}, None), {"a"})

    def test_keeps_hand_added_and_drops_upstream_removals(self):
        previous = bootstrap_release.PreviousDependencies(
            rcr_pins={"a", "b", "extra", "rosdistro"}, package_xml={"a", "b"})
        self.assertEqual(
            bootstrap_release.merge_dependencies({"a", "c"}, previous), {"a", "c", "extra", "rosdistro"})

    def test_keeps_upstream_removals_the_overlay_still_uses(self):
        previous = bootstrap_release.PreviousDependencies(
            rcr_pins={"a", "b"}, package_xml={"a", "b"}, referenced={"b"})
        self.assertEqual(bootstrap_release.merge_dependencies(set(), previous), {"b"})

    def test_referenced_repos(self):
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d)
        (d / "overlay" / "sub").mkdir(parents=True)
        (d / "overlay" / "sub" / "BUILD.bazel").write_text('deps = ["@rclcpp//:rclcpp", "@pip_ros//x"]')
        (d / "patches").mkdir()
        (d / "patches" / "a.patch").write_text('+    "@tf2_ros//:tf2_ros",')
        self.assertEqual(bootstrap_release.referenced_repos(d), {"rclcpp", "pip_ros", "tf2_ros"})

    def test_unknown_previous_package_xml_drops_nothing(self):
        previous = bootstrap_release.PreviousDependencies(rcr_pins={"a", "b"}, package_xml=None)
        self.assertEqual(bootstrap_release.merge_dependencies({"c"}, previous), {"a", "b", "c"})


class TestPackageXmlDependenciesOfSource(unittest.TestCase):
    def setUp(self):
        self.cache = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.cache)

    def _source(self, files):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as tar:
            for name, text in files.items():
                data = text.encode()
                info = tarfile.TarInfo(name)
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
        url = "https://example.com/x.tar.gz"
        path = bootstrap_release.archive_cache_path(self.cache, url)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(buf.getvalue())
        return url

    def test_reads_package_xml_under_strip_prefix(self):
        url = self._source({"repo-1.0/pkg/package.xml": (
            "<package><name>pkg</name><version>1.0</version>"
            "<depend>rclcpp</depend><test_depend>ament_cmake_gtest</test_depend></package>")})
        self.assertEqual(
            bootstrap_release.package_xml_dependencies_of_source(
                {"url": url, "strip_prefix": "repo-1.0/pkg"}, self.cache),
            {"rclcpp", "ament_cmake_gtest"})

    def test_missing_package_xml(self):
        url = self._source({"repo-1.0/README": "hi"})
        self.assertIsNone(bootstrap_release.package_xml_dependencies_of_source(
            {"url": url, "strip_prefix": "repo-1.0"}, self.cache))


if __name__ == "__main__":
    unittest.main()
