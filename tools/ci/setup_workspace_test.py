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
import shlex
import shutil
import tempfile
import unittest
from pathlib import Path

from tools.ci import setup_workspace


class TestRenderBazelrc(unittest.TestCase):

    def test_cache_write_off_by_default(self):
        content = setup_workspace.render_bazelrc("lyrical", "", "/tmp")
        self.assertNotIn("--remote_upload_local_results=true", content)
        self.assertNotIn("--google_default_credentials", content)
        # The safe, credential-free performance flags are always present.
        self.assertIn("common:ci --http_timeout_scaling=3.0", content)
        self.assertIn("common:ci --repo_contents_cache=/tmp/repo_contents_cache", content)
        self.assertIn("common --remote_cache_compression=true", content)
        self.assertNotIn("remote_cache_compression=false", content)

    def test_cache_write_enabled_opt_in(self):
        content = setup_workspace.render_bazelrc("lyrical", "", "/tmp", remote_cache_write=True)
        self.assertIn("common:ci --remote_upload_local_results=true", content)
        self.assertIn("common:ci --google_default_credentials", content)

    def test_cxx23_and_per_file_exceptions(self):
        content = setup_workspace.render_bazelrc("lyrical", "", "/tmp")
        self.assertIn("build --cxxopt=-std=c++23", content)
        self.assertIn("build --host_cxxopt=-std=c++23", content)
        self.assertIn("WARNING: PER-FILE C++ STANDARD EXCEPTIONS", content)
        self.assertIn("build --per_file_copt=external/.*fastdds.*@-std=c++17", content)
        self.assertIn("build --per_file_copt=external/.*popf.*@-std=c++17", content)

    def test_macos_test_sandbox_options(self):
        content = setup_workspace.render_bazelrc("lyrical", "", "/tmp")
        self.assertIn("test --sandbox_default_allow_network=false", content)
        self.assertNotIn("test:macos --local_test_jobs", content)
        self.assertNotIn("test:macos --strategy=TestRunner", content)
        self.assertIn("test:linux --test_env=ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST\n", content)
        self.assertIn("test:macos --test_env=ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST\n", content)
        self.assertIn("test:windows --test_env=ROS_AUTOMATIC_DISCOVERY_RANGE=SUBNET\n", content)
        self.assertNotIn("CYCLONEDDS_URI", content)

    def test_bazelrc_lines_tokenize_to_flags_only(self):
        # .bazelrc lines are shell-tokenized by Bazel; a token after the
        # command[:config] that is neither a flag nor the space-separated value
        # of the preceding flag (e.g. "-c opt") is treated as a target pattern.
        content = setup_workspace.render_bazelrc("lyrical", "", "/tmp")
        # Bazel joins backslash-continued lines before tokenizing.
        content = content.replace("\\\n", " ")
        for line in content.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            tokens = shlex.split(line)
            for prev, token in zip(tokens[1:], tokens[2:]):
                if token.startswith("-"):
                    continue
                self.assertTrue(
                    prev.startswith("-") and "=" not in prev,
                    f"stray non-flag token {token!r} in .bazelrc line: {line}",
                )
            if len(tokens) > 1:
                self.assertTrue(tokens[1].startswith("-"), line)

    def test_runfile_links_disabled_everywhere(self):
        content = setup_workspace.render_bazelrc("lyrical", "", "/tmp")
        self.assertIn("common --nobuild_runfile_links\n", content)
        self.assertNotIn("common:ci --nobuild_runfile_links", content)

    def test_action_env_pinned_across_bazel_versions(self):
        content = setup_workspace.render_bazelrc("lyrical", "", "/tmp")
        self.assertIn("common --action_env=LC_CTYPE=C.UTF-8", content)
        self.assertIn("common --host_action_env=LC_CTYPE=C.UTF-8", content)
        for os_name in ("linux", "macos"):
            self.assertIn(
                f"common:{os_name} --action_env=PATH=/bin:/usr/bin:/usr/local/bin", content
            )
            self.assertIn(
                f"common:{os_name} --host_action_env=PATH=/bin:/usr/bin:/usr/local/bin", content
            )

    def test_ci_memory_options(self):
        content = setup_workspace.render_bazelrc("lyrical", "", "/tmp")
        self.assertNotIn("MaxRAMPercentage", content)
        self.assertNotIn("build:ci --jobs=", content)
        self.assertIn("build:ci --local_resources=memory=HOST_RAM*.5\n", content)
        self.assertIn("build:ci --local_resources=cpu=HOST_CPUS\n", content)
        self.assertNotIn("build:ci --discard_analysis_cache", content)
        self.assertIn("build --remote_download_outputs=toplevel\n", content)
        self.assertIn("build:ci --remote_download_outputs=minimal\n", content)
        self.assertNotIn("--remote_download_outputs=all", content)

    def test_tests_run_concurrently_in_sandbox_with_isolated_domains(self):
        content = setup_workspace.render_bazelrc("lyrical", "", "/tmp")
        self.assertIn("test:linux --run_under=@rosdistro//python:run_test_isolated\n", content)
        self.assertIn("test:macos --run_under=@rosdistro//python:run_test_isolated\n", content)
        self.assertNotIn("test --run_under=", content)
        self.assertNotIn("test:windows --run_under", content)

    def test_windows_run_under_is_absolute_quoted_command(self):
        line = setup_workspace.windows_run_under(
            "C:\\py\\python.exe", "C:\\repo\\modules\\rosdistro\\v\\overlay\\python\\run_test_isolated.py"
        )
        self.assertEqual(
            line,
            "test:windows \"--run_under='C:/py/python.exe' -E "
            "'C:/repo/modules/rosdistro/v/overlay/python/run_test_isolated.py'\"",
        )
        content = setup_workspace.render_bazelrc("lyrical", "", "/tmp", windows_run_under=line)
        self.assertIn(line + "\n", content)
        self.assertNotIn("--local_test_jobs", content)
        self.assertNotIn("--test_strategy=exclusive", content)
        self.assertNotIn("--strategy=TestRunner=standalone", content)

    def test_ament_package_check_off_by_default(self):
        content = setup_workspace.render_bazelrc("lyrical", "", "/tmp")
        self.assertNotIn("ament_package_check_aspect", content)

    def test_ament_package_check_rendered_into_build_options(self):
        content = setup_workspace.render_bazelrc(
            "lyrical", "", "/tmp", ament_package_check=setup_workspace.AMENT_PACKAGE_CHECK_FLAGS
        )
        self.assertIn(
            "build --aspects=@rosdistro//ament:ament_package_check.bzl%ament_package_check_aspect\n",
            content,
        )

    def test_ament_package_check_flags_follow_rosdistro_overlay(self):
        with tempfile.TemporaryDirectory() as tmp:
            overlay = Path(tmp)
            # A rosdistro version that predates the aspect gets no flag, so
            # workspaces for older releases still analyze.
            self.assertEqual(setup_workspace.ament_package_check_flags(overlay), "")
            (overlay / "ament").mkdir()
            (overlay / "ament" / "ament_package_check.bzl").write_text("")
            self.assertEqual(
                setup_workspace.ament_package_check_flags(overlay),
                setup_workspace.AMENT_PACKAGE_CHECK_FLAGS,
            )

    def test_portable_and_sanitizer_configs(self):
        content = setup_workspace.render_bazelrc("lyrical", "", "/tmp")
        self.assertIn("build:portable --@rosdistro//:rmw=rmw_cyclonedds_cpp", content)
        self.assertIn("build:portable --config=static", content)
        self.assertIn("build:static --dynamic_mode=off", content)
        self.assertNotIn("dllimport=", content)
        self.assertIn("build:portable --per_file_copt=\\.pb\\.cc$@-O3", content)
        for san in ("asan", "msan", "tsan", "ubsan", "rtsan"):
            self.assertIn(f"common:{san} --@llvm//config:{san}", content)
            self.assertIn(f"test:{san} --test_tag_filters=-no{san}", content)
        self.assertIn("common:fuzztest --config=asan", content)


class TestDownloaderConfig(unittest.TestCase):

    def test_bazelrc_points_at_generated_config(self):
        content = setup_workspace.render_bazelrc("lyrical", "", "/tmp")
        self.assertIn("common --downloader_config=downloader.cfg\n", content)

    def test_mirror_first_then_origin(self):
        lines = setup_workspace.render_downloader_config().splitlines()
        mirror = (
            r"rewrite ^www\.alsa-project\.org/(.*)$ "
            "storage.googleapis.com/intrinsic-opensource-buildcache/mirror/"
            "www.alsa-project.org/$1"
        )
        origin = r"rewrite ^www\.alsa-project\.org/(.*)$ www.alsa-project.org/$1"
        # Bazel tries the rewritten URLs in file order, and drops the original
        # URL once any rewrite matches -- so the identity rule must be there,
        # and must come second.
        self.assertEqual(lines.index(origin), lines.index(mirror) + 1)

    def test_every_host_has_both_rules_and_nothing_else_is_rewritten(self):
        rules = [
            line for line in setup_workspace.render_downloader_config().splitlines()
            if line and not line.startswith("#")
        ]
        self.assertEqual(len(rules), 2 * len(setup_workspace.SOURCE_MIRROR_ALL_HOSTS))
        self.assertTrue(all(rule.startswith("rewrite ") for rule in rules))
        # Registries (and the mirror's own host) must never be routed through
        # the mirror.
        for host in ("bcr.bazel.build", "bazel.ros.org", "storage.googleapis.com"):
            self.assertNotIn(host, setup_workspace.SOURCE_MIRROR_ALL_HOSTS)

    def test_github_is_origin_first_then_mirror_in_its_own_block(self):
        lines = setup_workspace.render_downloader_config().splitlines()
        mirror = (
            r"rewrite ^github\.com/(.*)$ "
            "storage.googleapis.com/intrinsic-opensource-buildcache/mirror/github.com/$1"
        )
        origin = r"rewrite ^github\.com/(.*)$ github.com/$1"
        # The opposite order to every other host: GitHub itself is tried
        # first, the mirror only if that fails.
        self.assertEqual(lines.index(mirror), lines.index(origin) + 1)
        # Its own block, after all the mirror-first hosts, separated by a
        # blank line and introduced by the note explaining the difference.
        blank = lines.index("")
        self.assertEqual(lines.count(""), 1)
        self.assertTrue(all(line.startswith("rewrite ") for line in lines[blank + 1:] if
                            not line.startswith("#")))
        self.assertEqual(lines[blank + 1], "# GitHub is the other way around: origin first, "
                                           "mirror only as a fallback.")
        self.assertEqual(lines[-2:], [origin, mirror])
        self.assertNotIn("github.com", "\n".join(lines[:blank]))
        self.assertNotIn("github.com", setup_workspace.SOURCE_MIRROR_HOSTS)
        # Anchored: other GitHub-owned hosts (raw file and release asset
        # servers, the API) keep going straight to the origin.
        self.assertNotIn("githubusercontent", "\n".join(lines))

    def test_hosts_are_sorted_and_unique(self):
        hosts = list(setup_workspace.SOURCE_MIRROR_HOSTS)
        self.assertEqual(hosts, sorted(set(hosts)))
        all_hosts = setup_workspace.SOURCE_MIRROR_ALL_HOSTS
        self.assertEqual(len(all_hosts), len(set(all_hosts)))


class TestPlatforms(unittest.TestCase):

    def test_platforms_build_pins_glibc_2_34(self):
        content = setup_workspace.render_platforms_build_file()
        self.assertTrue(content.startswith("# Copyright"))
        self.assertIn('name = "linux",', content)
        self.assertIn('"@llvm//constraints/libc:gnu.2.34",', content)
        self.assertIn('parents = ["@platforms//host"],', content)

    def test_bazelrc_selects_platform_on_linux(self):
        content = setup_workspace.render_bazelrc("lyrical", "", "/tmp")
        self.assertIn(
            f"build:linux --platforms=//{setup_workspace.WORKSPACE_PLATFORMS_DIR}:linux",
            content,
        )
        self.assertIn("common --enable_platform_specific_config", content)


class TestRenderBazelignore(unittest.TestCase):

    def test_ignores_internal_tooling_and_runtime_dirs(self):
        content = setup_workspace.render_bazelignore()
        lines = content.splitlines()
        self.assertEqual(
            lines,
            [
                ".package_manifest",
                ".pristine_upstream",
                ".rebase_conflicts",
                ".ros",
                ".vendor_manifest",
                ".vendor_snapshot",
            ],
        )
        self.assertTrue(content.endswith("\n"))


class TestRenderUnderlayBuildFile(unittest.TestCase):

    def test_one_underlay_per_variant(self):
        content = setup_workspace.render_underlay_build_file(["core", "desktop_full"])
        self.assertIn('load("@rosdistro//ament:defs.bzl", "ament_underlay")', content)
        self.assertIn('name = "core",', content)
        self.assertIn('deps = ["@ros_core//:ament_package"],', content)
        self.assertIn('name = "desktop_full",', content)
        self.assertIn('deps = ["@desktop_full//:ament_package"],', content)
        self.assertEqual(content.count("ament_underlay("), 2)

    def test_no_variants_only_loads(self):
        content = setup_workspace.render_underlay_build_file([])
        self.assertNotIn("ament_underlay(", content)

    def test_all_variant_renders_as_ros_underlay(self):
        content = setup_workspace.render_underlay_build_file(["all", "core"])
        self.assertNotIn('name = "all",', content)
        self.assertIn('name = "ros",', content)
        self.assertIn('deps = ["@ros//:ament_package"],', content)
        self.assertIn('name = "core",', content)
        self.assertEqual(content.count("ament_underlay("), 2)


class TestQtDeps(unittest.TestCase):

    def test_render_qt_deps_pins_every_module(self):
        content = setup_workspace.render_qt_deps()
        for name in setup_workspace.QT_MODULES:
            self.assertIn(
                f'bazel_dep(name = "{name}", version = "{setup_workspace.QT_VERSION}")',
                content,
            )
        self.assertNotIn("rules_qt", content)


class TestCuda(unittest.TestCase):

    def test_render_cuda_toolkit_configures_redist_in_root(self):
        content = setup_workspace.render_cuda_toolkit()
        self.assertIn('use_extension("@rules_cuda//cuda:extensions.bzl", "toolchain")', content)
        self.assertIn(f'version = "{setup_workspace.CUDA_REDIST_VERSION}"', content)
        self.assertIn('cuda.toolkit(name = "cuda")', content)
        self.assertIn('use_repo(cuda, "cuda")', content)
        for component in setup_workspace.CUDA_REDIST_COMPONENTS:
            self.assertIn(f'"{component}",', content)

    def test_cuda_is_opt_in(self):
        content = setup_workspace.render_bazelrc("lyrical", "", "/tmp")
        self.assertIn("build --@rules_cuda//cuda:enable=False", content)
        self.assertIn("build:cuda --@rules_cuda//cuda:enable=True", content)
        self.assertIn("build:cuda --@rules_cuda//cuda:archs=sm_90", content)
        self.assertIn("build:cuda --@rules_cuda//cuda:copts=--cuda-include-ptx=sm_90", content)
        self.assertIn("build --@rules_cuda//cuda:compiler=clang", content)


class TestCalculatePackagesForVariant(unittest.TestCase):

    def setUp(self):
        self.module_dir = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.module_dir)

    def write_module_bazel(self, name: str, version: str, deps=None):
        pkg_dir = self.module_dir / name / version
        pkg_dir.mkdir(parents=True)
        content = f'module(name = "{name}", version = "{version}")\n'
        for dep_name, dep_version in (deps or []):
            content += f'bazel_dep(name = "{dep_name}", version = "{dep_version}")\n'
        (pkg_dir / "MODULE.bazel").write_text(content)

    def test_collects_transitive_dependencies(self):
        self.write_module_bazel("pkg_a", "1.0.0", deps=[("pkg_b", "2.0.0")])
        self.write_module_bazel("pkg_b", "2.0.0", deps=[("pkg_c", "3.0.0")])
        self.write_module_bazel("pkg_c", "3.0.0")
        result = setup_workspace.calculate_packages_for_variant(
            self.module_dir, "pkg_a", "1.0.0")
        self.assertEqual(result, ["pkg_a", "pkg_b", "pkg_c"])

    def test_diamond_dependency_is_only_visited_once(self):
        self.write_module_bazel(
            "pkg_a", "1.0.0", deps=[("pkg_b", "1.0.0"), ("pkg_c", "1.0.0")])
        self.write_module_bazel("pkg_b", "1.0.0", deps=[("pkg_d", "1.0.0")])
        self.write_module_bazel("pkg_c", "1.0.0", deps=[("pkg_d", "1.0.0")])
        self.write_module_bazel("pkg_d", "1.0.0")
        result = setup_workspace.calculate_packages_for_variant(
            self.module_dir, "pkg_a", "1.0.0")
        self.assertEqual(result, ["pkg_a", "pkg_b", "pkg_c", "pkg_d"])

    def test_rosdistro_is_always_discarded(self):
        self.write_module_bazel(
            "pkg_a", "1.0.0", deps=[("rosdistro", "lyrical.2026-06-08")])
        result = setup_workspace.calculate_packages_for_variant(
            self.module_dir, "pkg_a", "1.0.0")
        self.assertEqual(result, ["pkg_a"])

    def test_ros_is_always_discarded(self):
        self.write_module_bazel(
            "ros",
            "lyrical.2026-06-08",
            deps=[("pkg_a", "1.0.0"), ("rosdistro", "lyrical.2026-06-08")],
        )
        self.write_module_bazel("pkg_a", "1.0.0")
        result = setup_workspace.calculate_packages_for_variant(
            self.module_dir, "ros", "lyrical.2026-06-08")
        self.assertEqual(result, ["pkg_a"])

    def test_dependency_with_missing_module_file_is_not_traversed_further(self):
        self.write_module_bazel(
            "pkg_a", "1.0.0", deps=[("pkg_missing", "9.9.9")])
        result = setup_workspace.calculate_packages_for_variant(
            self.module_dir, "pkg_a", "1.0.0")
        # pkg_missing has no MODULE.bazel on disk, so it's never queued and
        # never shows up as a collected package.
        self.assertEqual(result, ["pkg_a"])

    def test_start_module_with_missing_file_returns_only_itself(self):
        result = setup_workspace.calculate_packages_for_variant(
            self.module_dir, "pkg_a", "1.0.0")
        self.assertEqual(result, ["pkg_a"])

    def test_uses_overridden_versions_during_traversal(self):
        # pkg_a@1.0.0 depends on pkg_b@1.0.0 (which had a dep on pkg_old),
        # but pkg_b is overridden to 1.0.1 (which dropped pkg_old and added pkg_new).
        self.write_module_bazel("pkg_a", "1.0.0", deps=[("pkg_b", "1.0.0")])
        self.write_module_bazel("pkg_b", "1.0.0", deps=[("pkg_old", "1.0.0")])
        self.write_module_bazel("pkg_b", "1.0.1", deps=[("pkg_new", "1.0.0")])
        self.write_module_bazel("pkg_old", "1.0.0")
        self.write_module_bazel("pkg_new", "1.0.0")
        result = setup_workspace.calculate_packages_for_variant(
            self.module_dir, "pkg_a", "1.0.0", overrides={"pkg_b": "1.0.1"}
        )
        self.assertEqual(result, ["pkg_a", "pkg_b", "pkg_new"])

    def test_allowed_packages_skips_removed_dependencies(self):
        self.write_module_bazel(
            "pkg_a", "1.0.0", deps=[("pkg_b", "1.0.0"), ("pkg_removed", "1.0.0")]
        )
        self.write_module_bazel("pkg_b", "1.0.0")
        self.write_module_bazel("pkg_removed", "1.0.0")
        result = setup_workspace.calculate_packages_for_variant(
            self.module_dir, "pkg_a", "1.0.0", allowed_packages={"pkg_a", "pkg_b"}
        )
        self.assertEqual(result, ["pkg_a", "pkg_b"])


class TestPortedPackages(unittest.TestCase):

    def setUp(self):
        self.module_dir = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.module_dir)

    def write_source_json(self, name: str, version: str, source: dict):
        pkg_dir = self.module_dir / name / version
        pkg_dir.mkdir(parents=True)
        (pkg_dir / "source.json").write_text(json.dumps(source))

    def test_module_only_versions_are_left_out(self):
        self.write_source_json("ported", "1.0.0", {"url": "u", "overlay": {"BUILD.bazel": "sha256-x"}})
        self.write_source_json("patched", "1.0.0", {"url": "u", "patches": {"fix.patch": "sha256-x"}})
        self.write_source_json("unported", "2.0.0.rcr.0", {"url": "u"})
        versions = {"ported": "1.0.0", "patched": "1.0.0", "unported": "2.0.0.rcr.0"}
        self.assertEqual(
            setup_workspace.ported_packages(self.module_dir, ["patched", "ported", "unported"], versions),
            ["patched", "ported"])

    def test_versions_without_source_json_or_pin_are_kept(self):
        (self.module_dir / "legacy" / "1.0.0").mkdir(parents=True)
        self.assertTrue(setup_workspace.is_ported(self.module_dir, "legacy", "1.0.0"))
        self.assertEqual(setup_workspace.ported_packages(self.module_dir, ["unpinned"], {}), ["unpinned"])


if __name__ == "__main__":
    unittest.main()

