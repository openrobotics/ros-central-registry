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
from pathlib import Path
import subprocess
import tempfile
import unittest

from tools.dev import recipes_lib as rl
from tools.dev import serialize_registry as sr

IDENTITY = {
    "GIT_AUTHOR_NAME": "Dev",
    "GIT_AUTHOR_EMAIL": "dev@example.org",
    "GIT_COMMITTER_NAME": "Dev",
    "GIT_COMMITTER_EMAIL": "dev@example.org",
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
}


def _git(repo: Path, *args: str) -> str:
    r = subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
        env=dict(os.environ, **IDENTITY),
    )
    return r.stdout.strip()


class TestHelpers(unittest.TestCase):

    def test_parse_single_version_overrides(self):
        text = (
            'single_version_override(\n    module_name = "eigen",\n    version = "5.0.1.bcr.1",\n)\n'
            'single_version_override(module_name = "zlib", version = "1.3.1.bcr.5")\n'
        )
        self.assertEqual(
            sr.parse_single_version_overrides(text),
            {"eigen": "5.0.1.bcr.1", "zlib": "1.3.1.bcr.5"},
        )

    def test_rewrite_module_dot_bazel_sets_and_inserts_versions(self):
        text = (
            'module(\n    name = "rcutils",\n    version = "0.0.0",\n)\n\n'
            'bazel_dep(name = "rosdep", version = "0.0.0")\n'
            'bazel_dep(name = "eigen")\n'
            'bazel_dep(\n    name = "zlib",\n)\n'
            'bazel_dep(name = "rules_cc", version = "0.2.26")\n'
        )
        out = sr.rewrite_module_dot_bazel(
            text,
            "7.1.3.rcr.0",
            {"rosdep": "0.0.0.rcr.0", "eigen": "5.0.1.bcr.1", "zlib": "1.3.1.bcr.5"},
        )
        self.assertIn('version = "7.1.3.rcr.0"', out)
        self.assertIn('bazel_dep(name = "rosdep", version = "0.0.0.rcr.0")', out)
        self.assertIn('bazel_dep(name = "eigen", version = "5.0.1.bcr.1")', out)
        self.assertIn('    name = "zlib",\n    version = "1.3.1.bcr.5",', out)
        self.assertIn('bazel_dep(name = "rules_cc", version = "0.2.26")', out)

    def test_archive_url_and_prefix(self):
        sha = "a" * 40
        url, prefix = sr.archive_url_and_prefix("https://github.com/ros2/rcutils.git", sha)
        self.assertEqual(url, f"https://github.com/ros2/rcutils/archive/{sha}.tar.gz")
        self.assertEqual(prefix, f"rcutils-{sha}")

        gl_url, gl_prefix = sr.archive_url_and_prefix(
            "https://gitlab.com/autowarefoundation/autoware.auto/acado_vendor.git", sha
        )
        self.assertEqual(
            gl_url,
            f"https://gitlab.com/autowarefoundation/autoware.auto/acado_vendor/-/archive/{sha}/acado_vendor-{sha}.tar.gz",
        )
        self.assertEqual(gl_prefix, f"acado_vendor-{sha}")

    def test_strip_patch_subpath(self):
        diff = (
            "diff --git a/rclcpp/src/foo.cpp b/rclcpp/src/foo.cpp\n"
            "--- a/rclcpp/src/foo.cpp\n"
            "+++ b/rclcpp/src/foo.cpp\n"
            "@@ -1 +1 @@\n-old\n+new\n"
        )
        stripped = sr.strip_patch_subpath(diff, "rclcpp")
        self.assertIn("diff --git a/src/foo.cpp b/src/foo.cpp\n", stripped)
        self.assertIn("--- a/src/foo.cpp\n", stripped)
        self.assertIn("+++ b/src/foo.cpp\n", stripped)


class TestSerializeWorkspace(unittest.TestCase):

    def test_serialize_local_archives_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ws = root / "workspace"
            out = root / "registry"
            rosdep_mod = root / "distros" / "rosdep" / "rosdep-eigen"
            rosdep_mod.mkdir(parents=True)
            (rosdep_mod / "MODULE.bazel").write_text(
                'module(name = "rosdep-eigen", version = "0.0.0")\n'
                'bazel_dep(name = "eigen")\n'
            )
            (rosdep_mod / "BUILD.bazel").write_text('package(default_visibility = ["//visibility:public"])\n')

            # Create a fake multi-package git repo with an upstream commit + overlay + patch.
            repo = ws / "src" / "demo_repo"
            pkg = repo / "demo_pkg"
            pkg.mkdir(parents=True)
            _git(repo, "init")
            _git(repo, "remote", "add", "origin", "https://github.com/ros2/demo_repo.git")
            (pkg / "package.xml").write_text("<package><name>demo_pkg</name><version>1.2.3</version></package>\n")
            (pkg / "hello.cc").write_text("int f() { return 1; }\n")
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "upstream")
            pin = _git(repo, "rev-parse", "HEAD")

            # Add overlay (MODULE.bazel + BUILD.bazel) and modify hello.cc.
            (pkg / "MODULE.bazel").write_text(
                'module(name = "demo_pkg", version = "0.0.0")\n'
                'bazel_dep(name = "rosdep-eigen", version = "0.0.0")\n'
            )
            (pkg / "BUILD.bazel").write_text('cc_library(name = "demo", srcs = ["hello.cc"])\n')
            (pkg / "hello.cc").write_text("int f() { return 2; }\n")
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "rcr overlay + patch")
            rl.write_state(repo, pin, root / "no_recipe")

            # Workspace root files.
            (ws / "overrides.MODULE.bazel").write_text(
                'single_version_override(module_name = "eigen", version = "5.0.1.bcr.1")\n'
            )
            (ws / "MODULE.bazel").write_text(
                'module(name = "rcr-dev-workspace")\n'
                'local_path_override(module_name = "demo_pkg", path = "src/demo_repo/demo_pkg")\n'
                'local_path_override(module_name = "rosdep-eigen", path = "../distros/rosdep/rosdep-eigen")\n'
            )

            written = sr.serialize_workspace(
                workspace=ws,
                output_dir=out,
                repo_root=root,
                distro="lyrical",
                release="2026-10-05",
                local_archives=True,
            )

            self.assertEqual(written["demo_pkg"], "1.2.3.rcr.0")
            self.assertEqual(written["rosdep-eigen"], "0.0.0.20261005.rcr.0")
            self.assertEqual(written["ros"], "lyrical.2026-10-05.rcr.0")
            self.assertTrue((out / "bazel_registry.json").exists())

            # Check demo_pkg serialized module.
            pkg_ver_dir = out / "modules" / "demo_pkg" / "1.2.3.rcr.0"
            src_json = json.loads((pkg_ver_dir / "source.json").read_text())
            self.assertEqual(src_json["strip_prefix"], f"demo_repo-{pin}/demo_pkg")
            self.assertTrue(src_json["url"].startswith("file://"))
            self.assertEqual(list(src_json["overlay"].keys()), ["BUILD.bazel"])
            self.assertEqual(src_json["patch_strip"], 1)
            self.assertIn("0001-rcr.patch", src_json["patches"])
            patch_content = (pkg_ver_dir / "patches" / "0001-rcr.patch").read_text()
            self.assertIn("--- a/hello.cc", patch_content)
            self.assertIn("+++ b/hello.cc", patch_content)

            # Check rewritten MODULE.bazel files have exact versions.
            pkg_mod = (pkg_ver_dir / "MODULE.bazel").read_text()
            self.assertIn('version = "1.2.3.rcr.0"', pkg_mod)
            self.assertIn('bazel_dep(name = "rosdep-eigen", version = "0.0.0.20261005.rcr.0")', pkg_mod)

            rosdep_mod_out = (out / "modules" / "rosdep-eigen" / "0.0.0.20261005.rcr.0" / "MODULE.bazel").read_text()
            self.assertIn('bazel_dep(name = "eigen", version = "5.0.1.bcr.1")', rosdep_mod_out)

            # Check metadata.json.
            meta = json.loads((out / "modules" / "demo_pkg" / "metadata.json").read_text())
            self.assertEqual(meta["versions"], ["1.2.3.rcr.0"])


if __name__ == "__main__":
    unittest.main()
