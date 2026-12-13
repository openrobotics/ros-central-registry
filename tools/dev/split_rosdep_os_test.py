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
import tempfile
import unittest
from pathlib import Path

from tools.dev import split_rosdep_os as sro


class SplitRosdepOsTest(unittest.TestCase):
    def test_dependency_closure_intersects_arches(self):
        lock = {
            "packages": {
                "amd64": {
                    "python3-foo": {"depends": ["python3-bar", "libquadmath0"]},
                    "python3-bar": {"depends": ["libfoo1"]},
                    "libfoo1": {"depends": []},
                    "libquadmath0": {"depends": []},
                },
                "arm64": {
                    "python3-foo": {"depends": ["python3-bar"]},
                    "python3-bar": {"depends": ["libfoo1"]},
                    "libfoo1": {"depends": []},
                },
            }
        }
        self.assertEqual(
            sro.dependency_closure(lock, ["python3-foo"]),
            ["libfoo1", "python3-bar", "python3-foo"],
        )

    def test_cc_proxy_leaves_the_c_library_headers_to_the_toolchain(self):
        lock = {
            "packages": {
                "amd64": {
                    "libfoo-dev": {"depends": ["libfoo1", "libbar-dev", "libc6-dev"]},
                    "libbar-dev": {"depends": []},
                    "libfoo1": {"depends": ["libc6"]},
                    "libc6-dev": {"depends": []},
                    "libc6": {"depends": []},
                },
            }
        }
        text = sro.render_cc_source_build(
            "ubuntu-resolute", {"foo": {"libraries": ["foo"]}}, {"dev": ["libfoo-dev"]}, lock)
        self.assertIn('"@rosdep_ubuntu_resolute//libfoo-dev:hdrs"', text)
        self.assertIn('"@rosdep_ubuntu_resolute//libbar-dev:hdrs"', text)
        self.assertNotIn("libc6-dev", text)

    def test_python_proxy_selects_architecture_only_libraries(self):
        lock = {
            "packages": {
                "x86_64": {
                    "python3-foo": {"depends": ["libgfortran"]},
                    "libgfortran": {"depends": ["libquadmath"]},
                    "libquadmath": {"depends": []},
                },
                "aarch64": {
                    "python3-foo": {"depends": ["libgfortran"]},
                    "libgfortran": {"depends": []},
                },
            }
        }
        text = sro.render_python_source_build("fedora-44", ["foo"], {"packages": ["python3-foo"]}, lock)
        self.assertIn('"@rosdep_fedora_44//libgfortran:libs",\n    ] + select({', text)
        self.assertIn('"@platforms//cpu:x86_64": [\n            "@rosdep_fedora_44//libquadmath:libs",', text)

    def test_compatibility_openssl_is_not_base_system(self):
        self.assertTrue(sro._is_base_system("openssl-libs"))
        self.assertFalse(sro._is_base_system("openssl3-libs"))

    def test_sync_platform_yaml_preserves_comments(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "ubuntu-resolute.yaml"
            p.write_text(
                "# header comment\n"
                "python: \"3.14\"\n"
                "packages:\n"
                "  - python3\n"
            )
            added_pkgs, added_pip = sro.sync_platform_yaml(
                p, ["libyaml-dev", "python3"], ["orjson"]
            )
            self.assertEqual((added_pkgs, added_pip), (1, 1))
            text = p.read_text()
            self.assertIn("# header comment", text)
            self.assertIn("  - libyaml-dev\n", text)
            self.assertIn("pip_packages:\n  - orjson\n", text)

    def test_write_proxies_python_and_cc(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rosdep_dir = root / "rosdep"
            platforms_dir = root / "platforms"
            platforms_dir.mkdir(parents=True)

            lock_data = {
                "packages": {
                    "amd64": {
                        "python3-pytest": {"depends": ["python3-pluggy"]},
                        "python3-pluggy": {"depends": []},
                        "libyaml-dev": {"depends": ["libyaml-0-2"]},
                        "libyaml-0-2": {"depends": []},
                    },
                    "arm64": {
                        "python3-pytest": {"depends": ["python3-pluggy"]},
                        "python3-pluggy": {"depends": []},
                        "libyaml-dev": {"depends": ["libyaml-0-2"]},
                        "libyaml-0-2": {"depends": []},
                    },
                }
            }
            for s in sro.SOURCES:
                (platforms_dir / f"{s}.lock.json").write_text(json.dumps(lock_data))

            py_dir = rosdep_dir / "rosdep-python3-pytest"
            py_dir.mkdir(parents=True)
            (py_dir / "BUILD.bazel").write_text('alias(name = "pytest", actual = "@rosdep_pip//pytest")\n')
            (py_dir / "MODULE.bazel").write_text(
                'module(name = "rosdep-python3-pytest", version = "0.0.0")\n'
                'bazel_dep(name = "rules_python")\n'
            )

            cc_dir = rosdep_dir / "rosdep-yaml"
            cc_dir.mkdir(parents=True)
            (cc_dir / "BUILD.bazel").write_text('alias(name = "libyaml", actual = "@libyaml")\n')
            (cc_dir / "MODULE.bazel").write_text(
                'module(name = "rosdep-yaml", version = "0.0.0")\n'
                'bazel_dep(name = "libyaml")\n'
            )

            spec = {
                "python3-pytest": {
                    "kind": "python",
                    "targets": ["pytest"],
                    "sources": {
                        s: {"packages": ["python3-pytest"]} if s != "rhel-10" else {"pip": "pytest"}
                        for s in sro.SOURCES
                    },
                },
                "yaml": {
                    "kind": "cc",
                    "targets": {
                        "libyaml": {"libraries": ["yaml"]},
                        "libyaml_library": {"alias_to": "libyaml"},
                    },
                    "sources": {
                        s: {"dev": ["libyaml-dev"], "runtime": ["libyaml-0-2"]}
                        for s in sro.SOURCES
                    },
                },
            }
            written = sro.write_proxies(spec, rosdep_dir=rosdep_dir, platforms_dir=platforms_dir)
            self.assertEqual(written, ["python3-pytest", "yaml"])
            self.assertTrue((py_dir / "bcr" / "BUILD.bazel").exists())
            self.assertIn("rosdep_system_py_library", (py_dir / "ubuntu-resolute" / "BUILD.bazel").read_text())
            self.assertIn("@rosdep_ubuntu_resolute//python3-pluggy:files", (py_dir / "ubuntu-resolute" / "BUILD.bazel").read_text())
            self.assertIn("@rosdep_pip_rhel_10//pytest", (py_dir / "rhel-10" / "BUILD.bazel").read_text())
            self.assertIn("rosdep_system_library", (cc_dir / "ubuntu-resolute" / "BUILD.bazel").read_text())
            self.assertIn('libraries = [\n        "yaml",\n    ]', (cc_dir / "ubuntu-resolute" / "BUILD.bazel").read_text())

    def test_render_proto_toolchains(self):
        text = sro.render_proto_toolchains(["ubuntu-resolute", "fedora-45"])
        self.assertIn('name = "protoc_ubuntu_resolute"', text)
        self.assertIn('proto_compiler = "@rosdep_fedora_45//:protoc"', text)
        self.assertIn('target_compatible_with = ["@rosdep//:fedora-45"]', text)
        # C++ and Python, for each source.
        self.assertEqual(text.count("proto_lang_toolchain("), 4)
        self.assertIn('name = "py_fedora_45"', text)
        self.assertIn('runtime = "@rosdep-python3-protobuf//:protobuf_python"', text)


if __name__ == "__main__":
    unittest.main()
