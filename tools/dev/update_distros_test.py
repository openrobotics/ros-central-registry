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

import subprocess
import tempfile
import unittest
from pathlib import Path

import yaml

from tools.dev import update_distros as g

SHA_A = "a" * 40
SHA_B = "b" * 40
SHA_C = "c" * 40

DISTRIBUTION = {
    "repositories": {
        "rclcpp": {
            "source": {"type": "git", "url": "https://github.com/ros2/rclcpp.git",
                       "version": "rolling", "test_pull_requests": True},
            "release": {"url": "https://github.com/ros2-gbp/rclcpp-release.git"},
        },
        "system_tests": {
            "source": {"type": "git", "url": "https://github.com/ros2/system_tests.git", "version": "rolling"},
        },
        "soar_ros": {
            "doc": {"type": "git", "url": "https://github.com/x/soar_ros.git", "version": "main"},
        },
        "libg2o": {
            "release": {"url": "https://github.com/ros2-gbp/libg2o-release.git", "version": "1-1"},
        },
        "empty": None,
    },
}


def _src(name, url="https://h/x.git", ref="main", origin="source"):
    return g.RepoSource(name=name, type="git", url=url, ref=ref, origin=origin)


class TestSelectSources(unittest.TestCase):

    def test_source_doc_and_skipped(self):
        sources, skipped = g.select_sources(DISTRIBUTION)
        self.assertEqual(set(sources), {"rclcpp", "system_tests", "soar_ros"})
        self.assertEqual(sources["rclcpp"].ref, "rolling")
        self.assertEqual(sources["rclcpp"].origin, "source")
        self.assertEqual(sources["soar_ros"].origin, "doc")
        self.assertIn("release-only", skipped["libg2o"])
        self.assertIn("empty", skipped)


class TestParseLsRemote(unittest.TestCase):

    def test_branch_wins_over_tag(self):
        out = f"{SHA_A}\trefs/heads/main\n{SHA_B}\trefs/tags/main\n"
        self.assertEqual(g.parse_ls_remote(out, "main"), SHA_A)

    def test_annotated_tag_is_peeled(self):
        out = f"{SHA_B}\trefs/tags/1.0\n{SHA_C}\trefs/tags/1.0^{{}}\n"
        self.assertEqual(g.parse_ls_remote(out, "1.0"), SHA_C)

    def test_missing(self):
        self.assertIsNone(g.parse_ls_remote("", "main"))


class TestResolveRef(unittest.TestCase):

    def test_full_sha_passes_through_without_network(self):
        def _boom(url, ref):
            raise AssertionError("should not be called")
        self.assertEqual(g.resolve_ref("u", SHA_A, _boom), SHA_A)

    def test_unknown_ref_raises(self):
        with self.assertRaises(LookupError):
            g.resolve_ref("u", "gone", lambda url, ref: "")


class TestPinSources(unittest.TestCase):

    def test_resolves_and_falls_back_to_previous_pin(self):
        sources = {
            "ok": _src("ok", url="https://h/ok.git"),
            "flaky": _src("flaky", url="https://h/flaky.git"),
            "moved": _src("moved", url="https://h/new.git"),
            "gone": _src("gone", url="https://h/gone.git"),
        }
        previous = {
            "flaky": {"url": "https://h/flaky.git", "version": SHA_B},
            "moved": {"url": "https://h/old.git", "version": SHA_B},  # different URL: not reused
        }

        def _ls(url, ref):
            if url == "https://h/ok.git":
                return f"{SHA_A}\trefs/heads/main\n"
            raise subprocess.CalledProcessError(128, ["git"], stderr="fatal: nope")

        pinned, failed = g.pin_sources(sources, previous, ls_remote=_ls, jobs=2)
        self.assertEqual(pinned["ok"].sha, SHA_A)
        self.assertFalse(pinned["ok"].stale)
        self.assertEqual(pinned["flaky"].sha, SHA_B)
        self.assertTrue(pinned["flaky"].stale)
        self.assertEqual(set(failed), {"moved", "gone"})

    def test_only_repins_selected_repositories(self):
        sources = {
            "keep": _src("keep", url="https://h/keep.git"),
            "bump": _src("bump", url="https://h/bump.git"),
            "new": _src("new", url="https://h/new.git"),
        }
        previous = {
            "keep": {"url": "https://h/keep.git", "version": SHA_B},
            "bump": {"url": "https://h/bump.git", "version": SHA_B},
        }
        calls = []

        def _ls(url, ref):
            calls.append(url)
            return f"{SHA_A}\trefs/heads/main\n"

        pinned, failed = g.pin_sources(sources, previous, ls_remote=_ls, jobs=2, only={"bump"})
        self.assertEqual(failed, {})
        self.assertEqual(pinned["keep"].sha, SHA_B)      # untouched, not resolved again
        self.assertFalse(pinned["keep"].stale)
        self.assertEqual(pinned["bump"].sha, SHA_A)
        self.assertEqual(pinned["new"].sha, SHA_A)       # no previous pin: resolved anyway
        self.assertEqual(sorted(calls), ["https://h/bump.git", "https://h/new.git"])


class TestRenderAndWrite(unittest.TestCase):

    def _render(self, rosdistro_sha=SHA_C, sha=SHA_A, parents=("desktop_full",)):
        pinned = {
            "zeta": g.PinnedRepo(_src("zeta", url="https://h/zeta.git", ref="rolling"), sha),
            "alpha": g.PinnedRepo(_src("alpha", url="https://h/alpha.git", origin="doc"), SHA_B, stale=True),
        }
        return g.render_layer("rolling", "rosdistro", list(parents), rosdistro_sha,
                              f"https://github.com/ros2/variants/tree/{rosdistro_sha}",
                              pinned, {"libg2o": "release-only (u)"})

    def test_is_valid_sorted_vcs2l_yaml(self):
        text = self._render()
        data = yaml.safe_load(text)
        repos = data["repositories"]
        self.assertEqual(data["extends"], "desktop_full.repos")
        self.assertEqual(list(repos), ["alpha", "zeta"])
        self.assertEqual(repos["zeta"], {"type": "git", "url": "https://h/zeta.git", "version": SHA_A})
        self.assertIn("# rolling", text)
        self.assertIn("(from doc entry)", text)
        self.assertIn("stale", text)
        self.assertIn("# Not included (no development branch to pin):", text)
        self.assertIn("#   libg2o: release-only (u)", text)
        self.assertNotIn("libg2o", repos)

    def test_extends_forms(self):
        self.assertNotIn("extends", yaml.safe_load(self._render(parents=())))
        self.assertEqual(yaml.safe_load(self._render(parents=("a", "b")))["extends"],
                         ["a.repos", "b.repos"])

    def test_empty_layer_is_still_valid(self):
        text = g.render_layer("rolling", "desktop_full", ["desktop"], SHA_C, "u", {}, {})
        self.assertEqual(yaml.safe_load(text)["repositories"], {})

    def test_header_only_change_is_not_written(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "rolling" / "rosdistro.repos"
            self.assertTrue(g.write_if_changed(path, self._render()))
            self.assertFalse(g.write_if_changed(path, self._render(rosdistro_sha=SHA_B)))
            self.assertTrue(g.write_if_changed(path, self._render(sha=SHA_B)))
            self.assertEqual(g.load_previous(path)["zeta"]["version"], SHA_B)

    def test_previous_pins_come_from_every_layer(self):
        with tempfile.TemporaryDirectory() as d:
            distro_dir = Path(d)
            (distro_dir / "ros_core.repos").write_text(
                f"repositories:\n  rcl:\n    type: git\n    url: u1\n    version: {SHA_A}\n")
            (distro_dir / "rosdistro.repos").write_text(
                f"extends: ros_core.repos\nrepositories:\n  zeta:\n    type: git\n"
                f"    url: u2\n    version: {SHA_B}\n")
            previous = g.load_previous_pins(distro_dir)
            self.assertEqual(previous["rcl"]["version"], SHA_A)
            self.assertEqual(previous["zeta"]["version"], SHA_B)


# A miniature distribution: each "repository" releases the packages listed,
# and DEPS gives each released package's package.xml dependencies.
VARIANT_REPOS = {
    "variants": ["ros_core", "ros_base", "desktop", "perception", "simulation", "desktop_full"],
    "rclcpp": ["rclcpp", "rclcpp_action"],
    "rcl": ["rcl"],
    "geometry2": ["tf2", "tf2_ros"],
    "rviz": ["rviz2"],
    "vision_opencv": ["cv_bridge"],
    "ros_gz": ["ros_gz_sim"],
    "unpinned": ["unpinned_pkg"],
}
VARIANT_ROOTS = {
    "ros_core": {"rclcpp", "ament_cmake"},      # ament_cmake: not released here (system dep)
    "ros_base": {"ros_core", "tf2_ros"},
    "desktop": {"ros_base", "rviz2"},
    "perception": {"ros_base", "cv_bridge"},
    "simulation": {"ros_base", "ros_gz_sim", "unpinned_pkg"},
    "desktop_full": {"desktop", "perception", "simulation", "ros_base"},
}
DEPS = {
    "rclcpp": {"rcl"},
    "rclcpp_action": {"rclcpp"},
    "rcl": {"libyaml"},                          # system dep: ignored
    "tf2": {"rclcpp"},
    "tf2_ros": {"tf2", "rclcpp_action"},
    "rviz2": {"tf2_ros"},
    "cv_bridge": {"rclcpp", "rcl"},              # both already in ros_core
    "ros_gz_sim": {"rclcpp"},
    "unpinned_pkg": set(),
}


def _variant_distribution():
    return {"repositories": {
        repo: {"release": {
            "url": f"https://github.com/ros2-gbp/{repo}-release.git",
            "version": "1.0.0-1",
            "tags": {"release": "release/rolling/{package}/{version}"},
            "packages": packages,
        }}
        for repo, packages in VARIANT_REPOS.items()
    }}


def _variant_fetch(calls):
    def fetch(url):
        calls.append(url)
        if "/ros2/variants/" in url:
            return VARIANT_ROOTS[url.split("/")[-2]]
        package = url.split("/")[-3]                # .../release/rolling/<pkg>/<version>/package.xml
        return DEPS[package]
    return fetch


def _vcs2l_import(path: Path) -> dict:
    """
    What `vcs import --input <path>` would check out: vcs2l's extends
    semantics (parents first, in order, relative to the file; the file's own
    entries win), re-implemented so the test needs no vcs2l install.
    """
    data = yaml.safe_load(path.read_text())
    parents = data.get("extends") or []
    repos = {}
    for parent in [parents] if isinstance(parents, str) else parents:
        repos.update(_vcs2l_import(path.parent / parent))
    repos.update(data.get("repositories") or {})
    return repos


class TestReleasedPackages(unittest.TestCase):

    def test_maps_packages_to_repos_and_release_tags(self):
        repo_of, urls = g.released_packages(_variant_distribution())
        self.assertEqual(repo_of["tf2_ros"], "geometry2")
        self.assertEqual(
            urls["tf2_ros"],
            "https://raw.githubusercontent.com/ros2-gbp/geometry2-release/"
            "release/rolling/tf2_ros/1.0.0-1/package.xml")

    def test_single_package_repo_without_packages_list(self):
        dist = {"repositories": {"angles": {"release": {
            "url": "https://github.com/ros2-gbp/angles-release.git", "version": "2.0.0-1",
            "tags": {"release": "release/rolling/{package}/{version}"}}}}}
        repo_of, urls = g.released_packages(dist)
        self.assertEqual(repo_of, {"angles": "angles"})
        self.assertIn("/release/rolling/angles/2.0.0-1/package.xml", urls["angles"])


class TestDependencyClosures(unittest.TestCase):

    def test_transitive_ignores_system_deps_and_fetches_each_package_once(self):
        calls = []
        known = set(DEPS) | set(VARIANT_ROOTS)

        def deps_of(package):
            calls.append(package)
            return DEPS[package]

        closures = g.dependency_closures(VARIANT_ROOTS, known, deps_of, jobs=4)
        self.assertEqual(closures["ros_core"], {"ros_core", "rclcpp", "rcl"})
        self.assertEqual(closures["ros_base"],
                         {"ros_base", "ros_core", "rclcpp", "rcl", "tf2", "tf2_ros", "rclcpp_action"})
        self.assertNotIn("libyaml", set().union(*closures.values()))
        self.assertEqual(sorted(calls), sorted(set(calls)))
        # Variants are never looked up with deps_of: their roots are used.
        self.assertFalse(set(calls) & set(VARIANT_ROOTS))


class TestVariantParents(unittest.TestCase):

    def test_direct_parents_without_redundant_ancestors(self):
        parents = g.variant_parents(VARIANT_ROOTS)
        self.assertEqual(parents["ros_core"], [])
        self.assertEqual(parents["ros_base"], ["ros_core"])
        self.assertEqual(parents["desktop"], ["ros_base"])
        self.assertEqual(parents["perception"], ["ros_base"])
        # ros_base is a direct dependency too, but desktop already brings it.
        self.assertEqual(parents["desktop_full"], ["desktop", "perception", "simulation"])


class TestGenerateLayers(unittest.TestCase):

    # Repositories in distribution.yaml that no variant needs.
    EXTRA_PINNED = ["navigation2"]
    EXTRA_EXCLUDED = {"libg2o": "release-only (g)"}

    def _generate(self, out_root, fetch=None, pinned_repos=None):
        names = pinned_repos if pinned_repos is not None else [
            r for r in VARIANT_REPOS if r != "unpinned"] + self.EXTRA_PINNED
        pinned = {
            r: g.PinnedRepo(_src(r, url=f"https://github.com/ros2/{r}.git", ref="rolling"), SHA_A)
            for r in names
        }
        excluded = {"unpinned": "release-only (u)", **self.EXTRA_EXCLUDED}
        return g.generate_layers(
            "rolling", SHA_C, _variant_distribution(), pinned, excluded, out_root, jobs=4,
            fetch=fetch or _variant_fetch([]))

    def test_layers_extend_each_other_and_add_only_new_repos(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            (out / "rolling").mkdir()
            (out / "rolling" / "ros2.repos").write_text("repositories: {}\n")
            (out / "rolling" / "ros_core.repos").write_text("repositories: {}\n")
            results = self._generate(out)
            self.assertEqual([p.name for p, _ in results],
                             [f"{v}.repos" for v in g.VARIANTS]
                             + ["rosdistro.repos", "ros2.repos", "ros_core.repos"])
            self.assertEqual([action for _, action in results], ["wrote"] * 7 + ["removed"] * 2)
            self.assertTrue(all(p.parent.name == "repos" for p, _ in results[:7]))
            self.assertFalse((out / "rolling" / "ros2.repos").exists())
            self.assertFalse((out / "rolling" / "ros_core.repos").exists())

            def own(variant):
                data = yaml.safe_load((out / "rolling" / "repos" / f"{variant}.repos").read_text())
                return data.get("extends"), set(data["repositories"])

            self.assertEqual(own("ros_core"), (None, {"variants", "rclcpp", "rcl"}))
            self.assertEqual(own("ros_base"), ("ros_core.repos", {"geometry2"}))
            self.assertEqual(own("desktop"), ("ros_base.repos", {"rviz"}))
            # cv_bridge's dependencies are all in ros_core already.
            self.assertEqual(own("perception"), ("ros_base.repos", {"vision_opencv"}))
            self.assertEqual(own("simulation"), ("ros_base.repos", {"ros_gz"}))
            self.assertEqual(
                own("desktop_full"),
                (["desktop.repos", "perception.repos", "simulation.repos"], set()))

            # The last layer adds everything no variant needs, and importing it
            # imports the whole distribution.
            self.assertEqual(own("rosdistro"), ("desktop_full.repos", {"navigation2"}))
            rosdistro = (out / "rolling" / "repos" / "rosdistro.repos").read_text()
            self.assertIn("#   libg2o: release-only (g)", rosdistro)
            self.assertNotIn("unpinned", rosdistro)      # listed by simulation, which needs it
            self.assertEqual(set(_vcs2l_import(out / "rolling" / "repos" / "rosdistro.repos")),
                             set(VARIANT_REPOS) - {"unpinned"} | {"navigation2"})

            # What vcs2l imports for each variant is that variant's full closure.
            self.assertEqual(set(_vcs2l_import(out / "rolling" / "repos" / "desktop_full.repos")),
                             set(VARIANT_REPOS) - {"unpinned"})
            self.assertEqual(set(_vcs2l_import(out / "rolling" / "repos" / "ros_base.repos")),
                             {"variants", "rclcpp", "rcl", "geometry2"})
            imported = _vcs2l_import(out / "rolling" / "repos" / "ros_base.repos")
            self.assertEqual(imported["rcl"], {"type": "git", "url": "https://github.com/ros2/rcl.git",
                                               "version": SHA_A})

            # A repository the variant needs but that can't be pinned is listed.
            simulation = (out / "rolling" / "repos" / "simulation.repos").read_text()
            self.assertIn("#   unpinned: release-only (u)", simulation)
            self.assertIn("# layer: simulation (extends ros_base)", simulation)
            # Rerunning rewrites nothing.
            results = self._generate(out)
            self.assertEqual([action for _, action in results], ["unchanged"] * 7)

    def test_package_xml_failure_writes_nothing(self):
        def fetch(url):
            if url.endswith("/tf2/1.0.0-1/package.xml"):
                raise RuntimeError("HTTP 500")
            return _variant_fetch([])(url)

        with tempfile.TemporaryDirectory() as d:
            with self.assertRaisesRegex(g.LayerError, "tf2"):
                self._generate(Path(d), fetch=fetch)
            self.assertFalse((Path(d) / "rolling").exists())

    def test_unpinned_variants_repo_writes_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaisesRegex(g.LayerError, "variants"):
                self._generate(Path(d), pinned_repos=["rclcpp"])
            self.assertFalse((Path(d) / "rolling").exists())

    def test_variant_package_xml_read_at_pinned_commit(self):
        calls = []
        with tempfile.TemporaryDirectory() as d:
            self._generate(Path(d), fetch=_variant_fetch(calls))
        self.assertIn(
            f"https://raw.githubusercontent.com/ros2/variants/{SHA_A}/ros_base/package.xml", calls)


if __name__ == "__main__":
    unittest.main()
