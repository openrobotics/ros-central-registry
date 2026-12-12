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

import tempfile
import unittest
from pathlib import Path

from tools.dev import generate_rosdep as g

BUILD = '''# Copyright 2026 Open Source Robotics Foundation, Inc.
#
# Licensed under the Apache License, Version 2.0 (the "License");

load("@rules_cc//cc:defs.bzl", "cc_library", "cc_shared_library")
load("//python:defs.bzl", "wheel_binary")

package(default_visibility = ["//visibility:public"])

# tinyxml2

alias(
    name = "tinyxml2_library",
    actual = "@tinyxml2",
)

cc_shared_library(
    name = "tinyxml2",
    exports_filter = [":tinyxml2_library"],
    deps = [":tinyxml2_library"],
)

# fastdds

alias(
    name = "fastdds_library",
    actual = "@fastdds//:fastdds",
)

cc_shared_library(
    name = "fastdds",
    dynamic_deps = [
        ":sqlite3",
        ":tinyxml2",
    ],
    exports_filter = [":fastdds_library"],
    deps = [":fastdds_library"],
)

cc_shared_library(
    name = "sqlite3",
    deps = ["@sqlite3"],
)

cc_library(
    name = "googletest",
    srcs = ["gtest_main.cpp"],
    target_compatible_with = select({
        "//:dynamic_mode_off": ["@platforms//:incompatible"],
        "//conditions:default": [],
    }),
    deps = ["@googletest//:gtest"],
)

wheel_binary(
    name = "clang-format",
    pkg = "@pip_ros//clang_format",
)
'''

BAZEL_DEPS = {"tinyxml2": "10.0.0", "fastdds": "3.4.2", "sqlite3": "3.51.2", "googletest": "1.18.0",
              "rules_cc": "0.2.26", "platforms": "1.1.0"}


class TestParse(unittest.TestCase):

    def test_targets_refs_and_repos(self):
        parsed = g.parse_build(BUILD)
        self.assertEqual(sorted(parsed.targets), [
            "clang-format", "fastdds", "fastdds_library", "googletest", "sqlite3", "tinyxml2",
            "tinyxml2_library"])
        fastdds = parsed.targets["fastdds"]
        self.assertEqual(fastdds.local_refs, {"sqlite3", "tinyxml2", "fastdds_library"})
        self.assertEqual(parsed.targets["tinyxml2_library"].repos, {"tinyxml2"})   # bare "@repo"
        self.assertEqual(parsed.targets["googletest"].repos, {"googletest", "platforms"})
        self.assertEqual(parsed.targets["googletest"].rosdistro_refs, {"//:dynamic_mode_off"})
        self.assertEqual(parsed.targets["fastdds"].group, "fastdds")
        self.assertEqual(parsed.loads["wheel_binary"], "//python:defs.bzl")

    def test_bazel_deps_and_stem(self):
        self.assertEqual(g.parse_bazel_deps('bazel_dep(name = "a", version = "1")\nbazel_dep(name = "b", version = "2")'),
                         {"a": "1", "b": "2"})
        self.assertEqual(g.stem("console_bridge_library"), "console_bridge")
        self.assertEqual(g.stem("lttng_ust_shared"), "lttng_ust")
        self.assertEqual(g.proxy_name("Python3-NumPy"), "rosdep-python3-numpy")


class TestOwnership(unittest.TestCase):

    def test_owners_reject_double_claims(self):
        with self.assertRaises(ValueError):
            g.owners({"a": ["x"], "b": ["x"]})

    def test_claim_closure(self):
        parsed = g.parse_build(BUILD)
        owner, conflicts = g.claim_closure({"fastdds": "fastdds", "tinyxml2": "tinyxml2"}, parsed.targets)
        self.assertEqual(owner["fastdds_library"], "fastdds")
        self.assertEqual(owner["sqlite3"], "fastdds")            # only fastdds needs it
        self.assertEqual(owner["tinyxml2_library"], "tinyxml2")
        self.assertEqual(conflicts, {})

    def test_propose_prefers_specific_keys(self):
        parsed = g.parse_build(BUILD)
        usage = {"rmw_fastrtps": {"fastdds"}, "fastrtps_cmake": {"fastdds_library"},
                 "a": {"googletest"}, "b": {"googletest"}}
        declared = {"rmw_fastrtps": {"fastdds", "cmake"}, "fastrtps_cmake": {"fastdds", "cmake"},
                    "a": {"cmake", "gtest"}, "b": {"cmake", "gtest"}, "c": {"cmake"}, "d": {"cmake"}}
        proposals = g.propose_owners(usage, declared, parsed.targets, {})
        self.assertEqual(proposals["fastdds"][0], "fastdds")
        self.assertEqual(proposals["fastdds_library"][0], "fastdds")
        self.assertEqual(proposals["googletest"][0], "gtest")    # not the generic `cmake`

    def test_keys_round_trip(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "keys.yaml"
            path.write_text(g.render_keys({"b": ["y", "x"], "a": ["z"], "empty": []}, {"x": "because"}))
            self.assertEqual(g.load_keys(path), {"a": ["z"], "b": ["x", "y"]})
            self.assertIn("  - x  # proposed: because", path.read_text())


class TestBuildProxy(unittest.TestCase):

    def setUp(self):
        self.parsed = g.parse_build(BUILD)
        owner = {"fastdds": "fastdds", "fastdds_library": "fastdds", "sqlite3": "sqlite3",
                 "tinyxml2": "tinyxml2", "tinyxml2_library": "tinyxml2", "googletest": "gtest",
                 "clang-format": "clang-format"}
        self.owner = owner

    def proxy(self, key):
        return g.build_proxy(key, self.parsed, self.owner, BAZEL_DEPS, {"gtest_main.cpp"}, "lyrical.1")

    def test_cross_key_references_use_the_other_proxy(self):
        p = self.proxy("fastdds")
        self.assertIn('"@rosdep-sqlite3//:sqlite3"', p.build)
        self.assertIn('"@rosdep-tinyxml2//:tinyxml2"', p.build)
        self.assertIn('":fastdds_library"', p.build)
        self.assertIn('bazel_dep(name = "fastdds")', p.module)
        self.assertEqual(p.pins, {"fastdds": "3.4.2", "rules_cc": "0.2.26"})
        self.assertIn('bazel_dep(name = "rosdep-sqlite3", version = "0.0.0")', p.module)
        self.assertIn('bazel_dep(name = "rules_cc")', p.module)
        self.assertIn('name = "rosdep-fastdds"', p.module)
        self.assertEqual(p.bridged, [])

    def test_files_and_rosdistro_labels(self):
        p = self.proxy("gtest")
        self.assertEqual(p.files, ["gtest_main.cpp"])
        # rosdistro's dynamic_mode_off becomes the rosdep module's linkage setting.
        self.assertIn('"@rosdep//:static_linkage"', p.build)
        self.assertNotIn("dynamic_mode", p.build)
        self.assertIn('bazel_dep(name = "rosdep", version = "0.0.0")', p.module)
        self.assertNotIn("rosdistro", p.module)
        self.assertIn('bazel_dep(name = "platforms")', p.module)

    def test_self_contained_targets_are_copied(self):
        parsed = g.parse_build(BUILD + '\ncc_library(\n    name = "empty",\n)\n')
        p = g.build_proxy("tinyxml2", parsed, self.owner, BAZEL_DEPS, set(), "", {"empty": {"tinyxml2", "x"}})
        self.assertIn('name = "empty"', p.build)

    def test_extension_repositories_are_replaced(self):
        p = self.proxy("clang-format")
        self.assertEqual(p.bridged, [])
        self.assertIn('actual = "@llvm//tools:clang-format"', p.build)
        self.assertIn('bazel_dep(name = "llvm")', p.module)
        self.assertNotIn("rosdistro", p.module)

    def test_local_bzl_files_are_copied(self):
        build = BUILD.replace('load("//python:defs.bzl", "wheel_binary")',
                              'load("//python:defs.bzl", "wheel_binary")\nload("//cc:helper.bzl", "helper_rule")')
        parsed = g.parse_build(build + '\nhelper_rule(\n    name = "helped",\n)\n')
        p = g.build_proxy("gtest", parsed, {**self.owner, "helped": "gtest"}, BAZEL_DEPS,
                          {"gtest_main.cpp", "helper.bzl"}, "lyrical.1")
        self.assertIn('load(":helper.bzl", "helper_rule")', p.build)
        self.assertIn("helper.bzl", p.files)
        self.assertNotIn("helper.bzl", p.module)

    def test_rosdep_owned_symbols_load_from_rosdep(self):
        build = BUILD.replace('load(\"//python:defs.bzl\", \"wheel_binary\")',
                              'load(\"//python:defs.bzl\", \"wheel_binary\")\nload(\"//cc:defs.bzl\", \"cc_public_headers\")')
        parsed = g.parse_build(build + '\ncc_public_headers(\n    name = \"hdrs\",\n    deps = [\"@tinyxml2\"],\n)\n')
        p = g.build_proxy("tinyxml2", parsed, {**self.owner, "hdrs": "tinyxml2"}, BAZEL_DEPS,
                          {"gtest_main.cpp", "defs.bzl"}, "lyrical.1")
        self.assertIn('load("@rosdep//cc:defs.bzl", "cc_public_headers")', p.build)
        self.assertNotIn("defs.bzl", p.files)
        self.assertIn('bazel_dep(name = "rosdep", version = "0.0.0")', p.module)

    def test_unknown_extension_repositories_are_bridged(self):
        parsed = g.parse_build(BUILD + '\nwheel_binary(\n    name = "mystery",\n    pkg = "@pip_ros//mystery",\n)\n')
        p = g.build_proxy("clang-format", parsed, {**self.owner, "mystery": "clang-format"}, BAZEL_DEPS, set(), "lyrical.1")
        self.assertEqual(p.bridged, ["mystery"])
        self.assertIn('name = "rosdistro"', p.module)

    def test_write_is_idempotent(self):
        with tempfile.TemporaryDirectory() as d:
            cc = Path(d) / "cc"
            cc.mkdir()
            (cc / "gtest_main.cpp").write_text("int main() {}\n")
            out = Path(d) / "out"
            p = self.proxy("gtest")
            self.assertTrue(g.write_proxy(p, out, cc))
            self.assertFalse(g.write_proxy(p, out, cc))
            self.assertTrue((out / "rosdep-gtest" / "gtest_main.cpp").exists())

    def test_libraries_are_versionless_and_pinned(self):
        p = self.proxy("gtest")
        self.assertIn('bazel_dep(name = "googletest")', p.module)
        self.assertNotIn('name = "googletest", version', p.module)
        self.assertIn("googletest", p.pins)
        self.assertTrue(g.is_pinned_dep("tinyxml2"))
        self.assertTrue(g.is_pinned_dep("rules_cc"))
        self.assertFalse(g.is_pinned_dep("rosdep-zlib"))

    def test_update_pins_keeps_existing_versions(self):
        text = '# single_version_override(module_name = "x", version = "9")\n'
        text, added = g.update_pins(text, {"tinyxml2": "10.0.0", "spdlog": "1.17.0"})
        self.assertEqual(added, ["spdlog", "tinyxml2"])
        self.assertEqual(g.parse_pins(text), {"spdlog": "1.17.0", "tinyxml2": "10.0.0"})
        text = text.replace('version = "10.0.0"', 'version = "11.0.0"')  # a distribution moves it
        text, added = g.update_pins(text, {"tinyxml2": "10.0.0", "zlib": "1.3.2"})
        self.assertEqual(added, ["zlib"])
        self.assertEqual(g.parse_pins(text)["tinyxml2"], "11.0.0")
        self.assertEqual(text.count(g.PINS_BEGIN), 1)

    def test_split_proxies_are_detected(self):
        with tempfile.TemporaryDirectory() as d:
            proxy = Path(d) / "rosdep-tinyxml2"
            proxy.mkdir()
            self.assertFalse(g.has_system_sources(proxy))
            (proxy / "bcr").mkdir()
            (proxy / "bcr" / "BUILD.bazel").write_text("")
            self.assertTrue(g.has_system_sources(proxy))


class NameMatchedKeyTest(unittest.TestCase):
    KNOWN = {"boost", "libboost-filesystem-dev", "libboost-thread", "pugixml-dev", "range-v3",
             "libserial-dev", "sdl2", "pybind11-json-dev", "eigen"}

    def test_boost_follows_rosdep_split(self):
        self.assertEqual(g.name_matched_key("boost.filesystem", self.KNOWN), "libboost-filesystem-dev")
        self.assertEqual(g.name_matched_key("boost.thread", self.KNOWN), "libboost-thread")
        self.assertEqual(g.name_matched_key("boost.bind", self.KNOWN), "boost")

    def test_name_variants(self):
        self.assertEqual(g.name_matched_key("pugixml", self.KNOWN), "pugixml-dev")
        self.assertEqual(g.name_matched_key("range-v3", self.KNOWN), "range-v3")
        self.assertEqual(g.name_matched_key("libserial", self.KNOWN), "libserial-dev")
        self.assertEqual(g.name_matched_key("sdl2", self.KNOWN), "sdl2")
        self.assertEqual(g.name_matched_key("pybind11_json", self.KNOWN), "pybind11-json-dev")
        self.assertIsNone(g.name_matched_key("torch", self.KNOWN))


if __name__ == "__main__":
    unittest.main()
