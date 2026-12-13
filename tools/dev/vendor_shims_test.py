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

from tools.dev import vendor_shims as vs

MODULE = '''module(name = "gz-common", version = "7.4.0")

bazel_dep(name = "rules_cc", version = "0.2.14")
bazel_dep(name = "tinyxml2", version = "10.0.0")
bazel_dep(name = "protobuf", version = "30.1", repo_name = "com_google_protobuf")
bazel_dep(name = "zlib", version = "1.3.1", repo_name = "z")
bazel_dep(name = "gz-utils", version = "4.0.0")
bazel_dep(name = "cdt", version = "1.4.0")
'''


def proxy(root: Path, name: str, build: str, split: bool = False) -> None:
    d = root / name / ("bcr" if split else "")
    d.mkdir(parents=True)
    (d / "BUILD.bazel").write_text(build)


class VendorShimsTest(unittest.TestCase):
    def test_parse_label(self):
        self.assertEqual(vs.parse_label("@tinyxml2"), ("tinyxml2", "", "tinyxml2"))
        self.assertEqual(vs.parse_label("@zlib//:z"), ("zlib", "", "z"))
        self.assertEqual(vs.parse_label("@a//b/c"), ("a", "b/c", "c"))
        self.assertEqual(vs.parse_label("@a//b/c:d"), ("a", "b/c", "d"))

    def test_wrapped_labels_prefers_the_library_facade(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proxy(root, "rosdep-assimp",
                  'alias(\n    name = "assimp",\n    actual = "@assimp",\n)\n'
                  'alias(\n    name = "assimp_library",\n    actual = "@assimp",\n)\n')
            proxy(root, "rosdep-zlib",
                  'alias(\n    name = "zlib",\n    actual = "@zlib//:zlib_shared",\n)\n'
                  'alias(\n    name = "zlib_library",\n    actual = "@zlib//:z",\n)\n', split=True)
            wrapped = vs.wrapped_labels(root)
        self.assertEqual(wrapped["assimp"], {("", "assimp"): ("rosdep-assimp", "assimp_library")})
        self.assertEqual(wrapped["zlib"][("", "z")], ("rosdep-zlib", "zlib_library"))
        self.assertEqual(wrapped["zlib"][("", "zlib_shared")], ("rosdep-zlib", "zlib"))

    def test_shim_labels_adds_the_default_target_and_extras(self):
        wrapped = {("", "z"): ("rosdep-zlib", "zlib_library"), ("", "zlib_shared"): ("rosdep-zlib", "zlib")}
        labels = vs.shim_labels("zlib", wrapped, {})
        self.assertEqual(labels[("", "zlib")], "@rosdep-zlib//:zlib_library")
        labels = vs.shim_labels("eigen", {}, {"": "@rosdep-eigen//:eigen", "unsupported:tensor": "@rosdep-eigen//:eigen"})
        self.assertEqual(labels, {("", "eigen"): "@rosdep-eigen//:eigen",
                                  ("unsupported", "tensor"): "@rosdep-eigen//:eigen"})

    def test_rewrite_module(self):
        new = vs.rewrite_module(MODULE, {"tinyxml2", "protobuf", "zlib"}, {"protobuf"})
        self.assertIn('bazel_dep(name = "rosdep-shim-tinyxml2", repo_name = "tinyxml2")', new)
        self.assertIn('bazel_dep(name = "rosdep-shim-zlib", repo_name = "z")', new)
        self.assertIn('bazel_dep(name = "protobuf", version = "30.1", repo_name = "com_google_protobuf")', new)
        self.assertIn('bazel_dep(name = "cdt", version = "1.4.0")', new)
        patch = vs.render_patch(MODULE, new)
        self.assertTrue(patch.startswith("--- a/MODULE.bazel\n+++ b/MODULE.bazel\n"))
        self.assertEqual(vs.render_patch(MODULE, MODULE), "")

    def test_generate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rosdep = root / "distros" / "rosdep"
            proxy(rosdep, "rosdep-tinyxml2",
                  'alias(\n    name = "tinyxml2_library",\n    actual = "@tinyxml2//:tinyxml2",\n)\n', split=True)
            proxy(rosdep, "rosdep-protobuf",
                  'alias(\n    name = "protobuf_library",\n    actual = "@protobuf//:protobuf",\n)\n')
            staged = root / "bcr_staging" / "modules" / "gz-common" / "7.4.0"
            staged.mkdir(parents=True)
            (staged / "MODULE.bazel").write_text(MODULE)
            config = {"modules": {"gz-common": "7.4.0", "gz-utils": "4.0.0"}, "keep": ["protobuf"]}
            shims, patches, overrides, left = vs.generate(
                config, rosdep, root, lambda url: 'module(name = "gz-utils")\n')
        self.assertEqual(sorted(shims), ["tinyxml2"])
        self.assertIn('name = "rosdep-shim-tinyxml2"', shims["tinyxml2"]["MODULE.bazel"])
        self.assertIn('actual = "@rosdep-tinyxml2//:tinyxml2_library"', shims["tinyxml2"]["BUILD.bazel"])
        self.assertEqual(sorted(patches), ["gz-common"])
        self.assertEqual(left["gz-common"], ["cdt", "rules_cc", "zlib"])
        self.assertIn('patches = ["//vendored:gz-common.patch"]', overrides)
        self.assertIn('module_name = "gz-utils",\n    version = "4.0.0",', overrides)

    def test_shared_counterpart_becomes_a_facade(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proxy(root, "rosdep-tinyxml2",
                  'cc_shared_library(\n    name = "tinyxml2",\n)\n'
                  'alias(\n    name = "tinyxml2_library",\n    actual = "@tinyxml2",\n)\n', split=True)
            proxy(root, "rosdep-zlib",
                  'alias(\n    name = "zlib",\n    actual = "@zlib//:zlib_shared",\n)\n'
                  'alias(\n    name = "zlib_library",\n    actual = "@zlib//:z",\n)\n')
            proxy(root, "rosdep-eigen", 'alias(\n    name = "eigen",\n    actual = "@eigen",\n)\n')
            shared = vs.shared_targets(root)
        self.assertEqual(vs.shared_counterpart("@rosdep-tinyxml2//:tinyxml2_library", shared), "@rosdep-tinyxml2//:tinyxml2")
        self.assertEqual(vs.shared_counterpart("@rosdep-zlib//:zlib_library", shared), "@rosdep-zlib//:zlib")
        self.assertIsNone(vs.shared_counterpart("@rosdep-zlib//:zlib", shared))
        self.assertIsNone(vs.shared_counterpart("@rosdep-eigen//:eigen", shared))
        files = vs.render_shim("tinyxml2", {("", "tinyxml2"): "@rosdep-tinyxml2//:tinyxml2_library"}, shared)
        self.assertIn('load("@rosdep//cc:defs.bzl", "cc_dynamic_facade")', files["BUILD.bazel"])
        self.assertIn('    library = "@rosdep-tinyxml2//:tinyxml2_library",\n    shared = "@rosdep-tinyxml2//:tinyxml2",',
                      files["BUILD.bazel"])
        files = vs.render_shim("eigen", {("", "eigen"): "@rosdep-eigen//:eigen"}, shared)
        self.assertNotIn("cc_dynamic_facade", files["BUILD.bazel"])

    def test_explicit_shared_library_and_non_proxy_targets(self):
        labels = {("", "json_util"): "@rosdep-protobuf//:json_util_library", ("", "protoc"): "@protobuf//:protoc"}
        files = vs.render_shim("protobuf", labels, {},
                               {"@rosdep-protobuf//:json_util_library": "@rosdep-protobuf-dev//:protobuf"})
        self.assertIn('    shared = "@rosdep-protobuf-dev//:protobuf",', files["BUILD.bazel"])
        self.assertIn('alias(\n    name = "protoc",\n    actual = "@protobuf//:protoc",', files["BUILD.bazel"])
        self.assertIn('bazel_dep(name = "protobuf")\n', files["MODULE.bazel"])
        self.assertIn('bazel_dep(name = "rosdep-protobuf-dev", version = "0.0.0")', files["MODULE.bazel"])

    def test_already_pinned(self):
        overrides = {"distros/lyrical/overrides.MODULE.bazel":
                     'single_version_override(\n    module_name = "freetype",\n    version = "2",\n)\n'
                     'single_version_override(\n    module_name = "zlib",\n    version = "1",\n)\n'}
        self.assertEqual(vs.already_pinned(["freetype", "gz-math"], overrides),
                         {"freetype": ["distros/lyrical/overrides.MODULE.bazel"]})

    def test_keep_in_one_module(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rosdep = root / "distros" / "rosdep"
            proxy(rosdep, "rosdep-tinyxml2",
                  'alias(\n    name = "tinyxml2_library",\n    actual = "@tinyxml2//:tinyxml2",\n)\n')
            config = {"modules": {"a": "1", "b": "1"}, "keep_in": {"a": ["tinyxml2"]}}
            module = 'module(name = "m")\n\nbazel_dep(name = "tinyxml2", version = "10.0.0")\n'
            shims, patches, _, left = vs.generate(config, rosdep, root, lambda url: module)
        self.assertEqual(sorted(patches), ["b"])
        self.assertEqual(left["a"], ["tinyxml2"])
        self.assertEqual(sorted(shims), ["tinyxml2"])

    def test_render_overrides_with_extra_patches(self):
        text = vs.render_overrides({"a": "1", "b": "2", "c": "3"}, ["a"], {"a": ["a.fix.patch"], "b": ["b.fix.patch"]})
        self.assertIn('    patches = [\n        "//vendored:a.patch",\n        "//vendored:a.fix.patch",\n    ],', text)
        self.assertIn('    patches = ["//vendored:b.fix.patch"],', text)
        self.assertIn('    module_name = "c",\n    version = "3",', text)


if __name__ == "__main__":
    unittest.main()
