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

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from tools.dev import recipes_lib as rl
from tools.dev import setup_workspace as sw

IDENTITY = {
    "GIT_AUTHOR_NAME": "Dev", "GIT_AUTHOR_EMAIL": "dev@example.org",
    "GIT_COMMITTER_NAME": "Dev", "GIT_COMMITTER_EMAIL": "dev@example.org",
    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
}


class TestRender(unittest.TestCase):

    def test_module_has_toolchains_overrides_and_local_modules(self):
        text = sw.render_module({"rclcpp": "src/rclcpp/rclcpp"}, {"rosdep-yaml": "../distros/rosdep/rosdep-yaml"},
                                {"rosdistro": "lyrical.1"}, overrides=True)
        self.assertIn('name = "rcr-dev-workspace"', text)
        self.assertIn('include("//:overrides.MODULE.bazel")', text)
        self.assertIn('bazel_dep(name = "rosdistro", version = "lyrical.1")', text)
        self.assertIn('local_path_override(module_name = "rclcpp", path = "src/rclcpp/rclcpp")', text)
        self.assertIn('local_path_override(module_name = "rosdep-yaml", path = "../distros/rosdep/rosdep-yaml")', text)
        self.assertIn('register_toolchains("@llvm//toolchain:all")', text)
        self.assertNotIn("include(", sw.render_module({}, {}, {}, overrides=False))

    def test_render_module_vendored_and_proto_toolchains(self):
        text = sw.render_module({}, {"rosdep-shim-zlib": "../distros/rosdep/shims/zlib"}, {}, overrides=True,
                                vendored=True, proto_toolchains=True)
        self.assertIn('include("//:vendored.MODULE.bazel")', text)
        self.assertIn('local_path_override(module_name = "rosdep-shim-zlib", path = "../distros/rosdep/shims/zlib")',
                      text)
        self.assertIn('register_toolchains("@rosdep-protobuf-dev//toolchains:all")', text)
        plain = sw.render_module({}, {}, {}, overrides=True)
        self.assertNotIn("vendored.MODULE.bazel", plain)
        self.assertNotIn("rosdep-protobuf-dev", plain)

    def test_bazelrc_uses_absolute_registries_and_layer_configs(self):
        text = sw.render_bazelrc("lyrical", ["ros_core", "ros_base"], "/tmp", Path("/repo"))
        self.assertIn("common:portable --@rosdep//:linkage=static", text)
        self.assertIn("--registry=file:///repo", text)
        self.assertNotIn("%workspace%/..", text)
        self.assertNotIn("--vendor_dir", text)
        self.assertIn("common:ros_base --target_pattern_file=ros-ros_base.txt", text)
        self.assertIn("common --@ament_package//bazel:install_prefix=/opt/ros/lyrical", text)
        self.assertIn("common --@rosdep//packaging:prefix=opt/ros/lyrical", text)
        self.assertNotIn("@ros_workspace//:install_prefix", text)
        rolling = sw.render_bazelrc("rolling", ["ros_core"], "/tmp", Path("/repo"),
                                    packages=["ament_package", "ros_workspace"])
        self.assertIn("common --@ament_package//bazel:install_prefix=/opt/ros/rolling", rolling)
        self.assertIn("common --@ros_workspace//:install_prefix=/opt/ros/rolling", rolling)
        self.assertIn("common --@rosdep//packaging:prefix=opt/ros/rolling", rolling)
        self.assertIn("src\n", sw.render_bazelignore())
        self.assertNotIn("--platforms=@rosdep", text)
        # Launch tests start several processes each: fewer tests at once than cores.
        self.assertIn("test --local_test_jobs=HOST_CPUS*.25", text)

    def test_bazelrc_has_a_config_per_dependency_source(self):
        text = sw.render_bazelrc("lyrical", ["ros_core"], "/tmp", Path("/repo"), ["ubuntu-resolute"])
        self.assertIn("common:ubuntu-resolute-x86_64 --platforms=@rosdep//platforms:ubuntu-resolute-x86_64", text)
        self.assertIn("common:ubuntu-resolute-aarch64 --platforms=@rosdep//platforms:ubuntu-resolute-aarch64", text)
        # The source's own protoc release is accepted.
        self.assertIn("common:ubuntu-resolute-x86_64 --@protobuf//bazel/flags:allow_nonstandard_protoc", text)

    def test_containers_run_tests_on_both_cpus(self):
        text = sw.render_dep_source_configs(["ubuntu-resolute", "rhel-10"], host="x86_64",
                                            containers=["ubuntu-resolute"])
        for cpu in ("x86_64", "aarch64"):
            self.assertIn(f"test:ubuntu-resolute-{cpu} --run_under=@rosdep//container:ubuntu-resolute", text)
            self.assertIn(f"common:ubuntu-resolute-{cpu} --extra_execution_platforms=", text)
        self.assertNotIn("test:rhel-10-x86_64 --run_under", text)

    def test_dependency_source_configs_follow_the_host_cpu(self):
        text = sw.render_dep_source_configs(["rhel-10"], host="aarch64")
        self.assertIn("common:rhel-10 --config=rhel-10-aarch64", text)
        # Only the host CPU's platform can run tests.
        self.assertIn("common:rhel-10-aarch64 --extra_execution_platforms=//platforms:linux,"
                      "@rosdep//platforms:rhel-10-aarch64", text)
        self.assertNotIn("common:rhel-10-x86_64 --extra_execution_platforms", text)

    def test_dependency_sources_come_from_lock_manifests(self):
        with tempfile.TemporaryDirectory() as d:
            platforms = Path(d) / "rosdep" / "platforms"
            platforms.mkdir(parents=True)
            (platforms / "ubuntu-resolute.yaml").write_text("")
            (platforms / "ubuntu-resolute.lock.json").write_text("{}")
            (platforms / "BUILD.bazel").write_text("")
            self.assertEqual(sw.dep_sources(Path(d)), ["ubuntu-resolute"])

    def test_closure_test_build_file(self):
        text = sw.ci.render_closure_build_file()
        self.assertTrue(text.startswith("# Copyright"))
        self.assertIn('load("@rosdep//packaging:closure.bzl", "ros_closure_test")', text)
        self.assertIn('binary = "@demo_nodes_cpp//:talker"', text)
        # The copyright header comes before the load.
        self.assertLess(text.index("# Copyright"), text.index("load("))

    def test_a_rootfs_only_manifest_is_not_a_dependency_source(self):
        with tempfile.TemporaryDirectory() as d:
            platforms = Path(d) / "rosdep" / "platforms"
            platforms.mkdir(parents=True)
            (platforms / "ubuntu-resolute.yaml").write_text("format: apt\n")
            (platforms / "ubuntu-resolute.lock.json").write_text('{"rootfs": {"amd64": {}}}')
            (platforms / "distroless-cc.yaml").write_text("dependency_source: false\n")
            (platforms / "distroless-cc.lock.json").write_text('{"rootfs": {"amd64": {}}}')
            self.assertEqual(sw.dep_sources(Path(d)), ["ubuntu-resolute"])
            # It has a root filesystem, but no --config or --run_under of its own.
            self.assertEqual(sw.container_sources(Path(d)), ["ubuntu-resolute"])


class TestPins(unittest.TestCase):

    def test_unpinned_versionless_deps_are_reported(self):
        with tempfile.TemporaryDirectory() as d:
            proxy = Path(d) / "rosdep-tinyxml2"
            proxy.mkdir()
            (proxy / "MODULE.bazel").write_text(
                'bazel_dep(name = "rules_cc", version = "0.2.26")\nbazel_dep(name = "tinyxml2")\n')
            proxies = {"rosdep-tinyxml2": proxy}
            self.assertEqual(sw.unpinned_proxy_deps(proxies, ""), {"tinyxml2": ["rosdep-tinyxml2"]})
            overrides = 'single_version_override(\n    module_name = "tinyxml2",\n    version = "10.0.0",\n)\n'
            self.assertEqual(sw.unpinned_proxy_deps(proxies, overrides), {})
            # A commented-out pin doesn't count.
            self.assertEqual(sw.unpinned_proxy_deps(proxies, "# " + overrides.replace("\n", "\n# ")),
                             {"tinyxml2": ["rosdep-tinyxml2"]})


class TestUnreferenced(unittest.TestCase):

    def test_new_upstream_files_are_reported(self):
        with tempfile.TemporaryDirectory() as d:
            pkg = Path(d)
            (pkg / "src").mkdir()
            (pkg / "src" / "a.cpp").write_text("")
            (pkg / "src" / "new.cpp").write_text("")
            (pkg / "src" / "unused.cpp").write_text("")       # upstream doesn't build it either
            (pkg / "CMakeLists.txt").write_text("add_library(x src/a.cpp src/new.cpp)\n")
            (pkg / "BUILD.bazel").write_text('cc_library(srcs = ["src/a.cpp"])\n')
            self.assertEqual(sw.unreferenced_sources(pkg), ["src/new.cpp"])
            (pkg / "BUILD.bazel").write_text('cc_library(srcs = glob(["src/*.cpp"]))\n')
            self.assertEqual(sw.unreferenced_sources(pkg), [])


class TestDependencyClosure(unittest.TestCase):

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)

    def module(self, name, deps):
        path = self.tmp / name / "MODULE.bazel"
        path.parent.mkdir()
        path.write_text(f'module(name = "{name}")\n' + "".join(
            f'bazel_dep(name = "{d}", version = "1")\n' for d in deps))
        return path

    def test_needed_and_outside(self):
        files = {
            "rclcpp": self.module("rclcpp", ["rcl", "rules_cc", "rosdep-yaml"]),
            "rcl": self.module("rcl", ["proto_ts"]),
            "extra": self.module("extra", ["unrelated"]),
        }
        ros = {"rclcpp", "rcl", "extra", "proto_ts", "unrelated"}
        self.assertEqual(sw.needed_modules({"rclcpp"}, files, ros), {"proto_ts"})
        self.assertEqual(sw.outside_workspace(files, ros),
                         {"rclcpp": ["proto_ts"], "rcl": ["proto_ts"], "extra": ["unrelated"]})

    def test_module_source_repo(self):
        version = self.tmp / "modules" / "rosidl_adapter_proto" / "1.0.0.rcr.4"
        version.mkdir(parents=True)
        sha = "e3de421144f1dd080f234a8a03a2de90bf31314f"
        (version / "source.json").write_text(json.dumps(
            {"url": f"https://github.com/eclipse-ecal/rosidl_typesupport_protobuf/archive/{sha}.tar.gz"}))
        self.assertEqual(sw.module_source_repo(self.tmp / "modules", "rosidl_adapter_proto"), (
            "rosidl_typesupport_protobuf",
            {"type": "git", "url": "https://github.com/eclipse-ecal/rosidl_typesupport_protobuf.git",
             "version": sha}))


class TestSyncRepo(unittest.TestCase):

    def setUp(self):
        self._env = dict(os.environ)
        os.environ.update(IDENTITY)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(self._env)))
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.up = self.tmp / "up"
        self.up.mkdir()
        rl.git(self.up, "init", "--quiet", "-b", "main")
        (self.up / "a.txt").write_text("one\n")
        rl.git(self.up, "add", ".")
        rl.git(self.up, "commit", "--quiet", "-m", "one")
        self.pin = rl.head(self.up)
        self.clone = self.tmp / "clone"
        rl.git(self.tmp, "clone", "--quiet", str(self.up), str(self.clone))
        self.recipe = self.tmp / "recipe"
        (self.recipe / "overlay").mkdir(parents=True)
        (self.recipe / "overlay" / "BUILD.bazel").write_text("# build\n")

    def sync(self, pin, rebase=False, force=False):
        return sw.sync_repo(self.clone, "repo", pin, self.recipe, "rcr/test", rebase, force)

    def test_apply_then_unchanged_then_protected(self):
        self.assertEqual(self.sync(self.pin).action, "applied")
        self.assertTrue((self.clone / "BUILD.bazel").exists())
        self.assertEqual(self.sync(self.pin).action, "unchanged")

        # Unsaved work is left alone ...
        (self.clone / "a.txt").write_text("edited\n")
        self.assertEqual(self.sync(self.pin).action, "skipped")
        rl.git(self.clone, "commit", "--quiet", "-am", "local fix")
        self.assertEqual(self.sync(self.pin).action, "skipped")

        # ... even when upstream moves, unless asked to rebase.
        (self.up / "b.txt").write_text("new upstream file\n")
        rl.git(self.up, "add", ".")
        rl.git(self.up, "commit", "--quiet", "-m", "two")
        new_pin = rl.head(self.up)
        report = self.sync(new_pin)
        self.assertEqual(report.action, "skipped")
        self.assertIn("--rebase", report.detail)
        self.assertEqual(self.sync(new_pin, rebase=True).action, "rebased")
        self.assertTrue((self.clone / "b.txt").exists())
        self.assertEqual((self.clone / "a.txt").read_text(), "edited\n")   # the local fix survived

        # --force resets to the recipe.
        self.assertEqual(self.sync(new_pin, force=True).action, "applied")
        self.assertEqual((self.clone / "a.txt").read_text(), "one\n")


class FlatReposTest(unittest.TestCase):
    def test_render_flat_repos(self):
        text = sw.render_flat_repos({"b": {"url": "https://x/b.git", "version": "2"},
                                     "a": {"type": "git", "url": "https://x/a.git", "version": "1"}})
        self.assertEqual(text, "repositories:\n  a:\n    type: git\n    url: https://x/a.git\n    version: 1\n"
                               "  b:\n    type: git\n    url: https://x/b.git\n    version: 2\n")
        self.assertNotIn("extends", text)


class FilterVendoredOverridesTest(unittest.TestCase):
    SAMPLE = (
        "# header\n\n"
        'single_version_override(\n    module_name = "cppzmq",\n    version = "4.10.0",\n)\n\n'
        'single_version_override(\n    module_name = "gz-math",\n    version = "9.3.0",\n)\n\n'
        'single_version_override(\n    module_name = "gz-msgs",\n    version = "12.0.2",\n)\n\n'
        'single_version_override(\n    module_name = "gz-transport",\n    version = "15.1.0",\n)\n\n'
        'single_version_override(\n    module_name = "gz-utils",\n    version = "4.0.0",\n)\n\n'
        'single_version_override(\n    module_name = "gz-tools",\n    version = "2.0.3",\n)\n\n'
        'single_version_override(\n    module_name = "gz-sim",\n    version = "10.5.0",\n)\n\n'
        'single_version_override(\n    module_name = "sdformat",\n    version = "16.1.0",\n)\n'
    )

    def test_keeps_all_with_gz_vendor(self):
        out = sw.filter_vendored_overrides(self.SAMPLE, {"gz_sim_vendor": "src/gz_sim_vendor"})
        self.assertEqual(out, self.SAMPLE)

    def test_keeps_ros_gz_subset_without_gz_vendor(self):
        out = sw.filter_vendored_overrides(self.SAMPLE, {"ros_gz_bridge": "src/ros_gz/ros_gz_bridge"})
        for kept in ("cppzmq", "gz-math", "gz-msgs", "gz-transport", "gz-utils"):
            self.assertIn(f'module_name = "{kept}"', out)
        for dropped in ("gz-tools", "gz-sim", "sdformat"):
            self.assertNotIn(f'module_name = "{dropped}"', out)

    def test_drops_all_gz_without_gz_packages(self):
        out = sw.filter_vendored_overrides(self.SAMPLE, {"rclcpp": "src/rclcpp/rclcpp"})
        self.assertIn('module_name = "cppzmq"', out)
        for dropped in ("gz-math", "gz-msgs", "gz-transport", "gz-utils", "gz-tools", "gz-sim", "sdformat"):
            self.assertNotIn(f'module_name = "{dropped}"', out)


class ApplyReleasePinsTest(unittest.TestCase):
    def test_variant_layer_overrides_and_reports_fallbacks(self):
        layer = {
            "rcutils": {"type": "git", "url": "https://github.com/ros2/rcutils.git", "version": "dev-sha"},
            "dev_only": {"type": "git", "url": "https://github.com/ros2/dev_only.git", "version": "dev-only-sha"},
        }
        release = {
            "rcutils": {"type": "git", "url": "https://github.com/ros2/rcutils.git", "version": "rel-sha"},
            "extra_pkg": {"type": "git", "url": "https://github.com/ros2/extra.git", "version": "extra-sha"},
        }
        pinned, fallbacks = sw.apply_release_pins(layer, release, all_layer=False)
        self.assertEqual(set(pinned), {"rcutils", "dev_only"})
        self.assertEqual(pinned["rcutils"]["version"], "rel-sha")
        self.assertEqual(pinned["dev_only"]["version"], "dev-only-sha")
        self.assertEqual(fallbacks, ["dev_only"])

    def test_all_layer_uses_release_repos(self):
        layer = {"rcutils": {"type": "git", "url": "https://github.com/ros2/rcutils.git", "version": "dev-sha"}}
        release = {
            "rcutils": {"type": "git", "url": "https://github.com/ros2/rcutils.git", "version": "rel-sha"},
            "extra_pkg": {"type": "git", "url": "https://github.com/ros2/extra.git", "version": "extra-sha"},
        }
        pinned, fallbacks = sw.apply_release_pins(layer, release, all_layer=True)
        self.assertEqual(set(pinned), {"rcutils", "extra_pkg"})
        self.assertEqual(fallbacks, [])


if __name__ == "__main__":
    unittest.main()
