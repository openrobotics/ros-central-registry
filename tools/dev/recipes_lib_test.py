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

import os
import shutil
import tempfile
import unittest
from pathlib import Path

from tools.dev import recipes_lib as rl

IDENTITY = {
    "GIT_AUTHOR_NAME": "Dev", "GIT_AUTHOR_EMAIL": "dev@example.org",
    "GIT_COMMITTER_NAME": "Dev", "GIT_COMMITTER_EMAIL": "dev@example.org",
    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
}


class GitTestCase(unittest.TestCase):

    def setUp(self):
        self._env = dict(os.environ)
        os.environ.update(IDENTITY)
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(self._env)))

    def upstream(self, files):
        """A repository with one commit holding `files`; returns (path, sha)."""
        repo = self.tmp / "upstream"
        repo.mkdir()
        rl.git(repo, "init", "--quiet", "-b", "main")
        for rel, text in files.items():
            (repo / rel).parent.mkdir(parents=True, exist_ok=True)
            (repo / rel).write_text(text)
        rl.git(repo, "add", ".")
        rl.git(repo, "commit", "--quiet", "-m", "upstream")
        return repo, rl.head(repo)

    def clone(self, upstream, name):
        dst = self.tmp / name
        rl.git(self.tmp, "clone", "--quiet", str(upstream), str(dst))
        return dst


class TestLayers(unittest.TestCase):

    def test_extends_follows_vcs2l_semantics(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "core.repos").write_text(
                "repositories:\n  a: {type: git, url: u, version: '1'}\n  b: {type: git, url: u, version: '1'}\n")
            (d / "sim.repos").write_text(
                "extends: core.repos\nrepositories:\n  c: {type: git, url: u, version: '1'}\n")
            (d / "full.repos").write_text(
                "extends:\n  - core.repos\n  - sim.repos\nrepositories:\n  b: {type: git, url: u, version: '2'}\n")
            repos = rl.read_layer(d / "full.repos")
            self.assertEqual(sorted(repos), ["a", "b", "c"])
            self.assertEqual(repos["b"]["version"], "2")       # the file's own entry wins
            self.assertEqual(rl.layer_chain(d / "full.repos"), ["core", "sim", "full"])

    def test_circular_extends(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "a.repos").write_text("extends: b.repos\nrepositories: {}\n")
            (d / "b.repos").write_text("extends: a.repos\nrepositories: {}\n")
            with self.assertRaises(rl.RecipeError):
                rl.read_layer(d / "a.repos")

    def test_distro_pins_include_bazel_repos(self):
        with tempfile.TemporaryDirectory() as d:
            repos = Path(d) / "repos"
            repos.mkdir()
            (repos / "rosdistro.repos").write_text("repositories:\n  a: {type: git, url: u, version: '1'}\n")
            self.assertEqual(sorted(rl.distro_pins(Path(d))), ["a"])
            (repos / "bazel.repos").write_text("repositories:\n  b: {type: git, url: u, version: '2'}\n")
            self.assertEqual(sorted(rl.distro_pins(Path(d))), ["a", "b"])


class TestFindPackages(unittest.TestCase):

    def test_packages_and_ignore_markers(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            for path, name in (("pkg_a", "a"), ("nested/pkg_b", "b"), ("ignored/pkg_c", "c")):
                (d / path).mkdir(parents=True)
                (d / path / "package.xml").write_text(f"<package><name> {name} </name></package>")
            (d / "ignored" / "COLCON_IGNORE").write_text("")
            self.assertEqual(rl.find_packages(d), {"a": "pkg_a", "b": "nested/pkg_b"})

    def test_package_at_repo_root(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "package.xml").write_text("<package><name>root_pkg</name></package>")
            self.assertEqual(rl.find_packages(Path(d)), {"root_pkg": "."})


class TestRoundTrip(GitTestCase):

    def test_save_then_apply_reproduces_the_branch(self):
        upstream, pin = self.upstream({"pkg/src/a.c": "int a;\n", "pkg/package.xml": "<package/>\n"})
        clone = self.clone(upstream, "work")
        recipe = self.tmp / "recipes" / "repo"
        self.assertEqual(rl.apply_recipe(clone, recipe, pin, "rcr/test").overlay_files, 0)

        # A developer adds Bazel files, fixes upstream code, and edits more without committing.
        (clone / "pkg" / "BUILD.bazel").write_text("cc_library(name = 'a')\n")
        rl.git(clone, "add", ".")
        rl.git(clone, "commit", "--quiet", "-m", rl.OVERLAY_SUBJECT)
        (clone / "pkg" / "src" / "a.c").write_text("int a = 1;\n")
        (clone / "pkg" / "MODULE.bazel").write_text("module(name = 'pkg')\n")
        rl.git(clone, "add", ".")
        rl.git(clone, "commit", "--quiet", "-m", "pkg: initialise a\n\nUpstream PR: #1")
        (clone / "pkg" / "BUILD.bazel").write_text("cc_library(name = 'a', srcs = ['src/a.c'])\n")

        self.assertEqual(rl.unsaved_work(clone, recipe), "uncommitted changes")
        saved = rl.recipe_from_clone(clone, pin)
        # Overlay: new files as they are now; the patch only touches upstream files.
        self.assertEqual(sorted(saved.overlay), ["pkg/BUILD.bazel", "pkg/MODULE.bazel"])
        self.assertIn(b"srcs", saved.overlay["pkg/BUILD.bazel"])
        self.assertEqual(len(saved.patches), 1)
        name, text = saved.patches[0]
        self.assertIn("Subject: pkg: initialise a", text)
        self.assertIn("Upstream PR: #1", text)
        self.assertIn("pkg/src/a.c", text)
        self.assertNotIn("MODULE.bazel", text)
        self.assertTrue(rl.write_recipe(recipe, saved))
        self.assertFalse(rl.write_recipe(recipe, saved))      # idempotent
        self.assertEqual(sorted(p.name for p in recipe.iterdir()), ["overlay", "patches"])  # no PIN

        # A fresh clone gets the same tree back.
        fresh = self.clone(upstream, "fresh")
        result = rl.apply_recipe(fresh, recipe, pin, "rcr/test")
        self.assertIsNone(result.failed)
        self.assertEqual(result.applied, [name])
        for rel in ("pkg/BUILD.bazel", "pkg/MODULE.bazel", "pkg/src/a.c"):
            self.assertEqual((fresh / rel).read_text(), (clone / rel).read_text(), rel)
        rl.write_state(fresh, pin, recipe)
        self.assertIsNone(rl.unsaved_work(fresh, recipe))
        # Saving the fresh clone again gives the same recipe.
        self.assertFalse(rl.write_recipe(recipe, rl.recipe_from_clone(fresh, pin)))

        # Uncommitted edits to new files are unsaved until save_recipes writes them.
        (fresh / "pkg" / "BUILD.bazel").write_text("cc_library(name = 'b')\n")
        self.assertEqual(rl.unsaved_work(fresh, recipe), "uncommitted changes")
        rl.write_recipe(recipe, rl.recipe_from_clone(fresh, pin))
        self.assertIsNone(rl.unsaved_work(fresh, recipe))

        # A new commit is unsaved work.
        (fresh / "pkg" / "src" / "a.c").write_text("int a = 2;\n")
        rl.git(fresh, "commit", "--quiet", "-am", "more")
        self.assertEqual(rl.unsaved_work(fresh, recipe), "commits not saved to the recipe")

    def test_legacy_pin_file_is_removed(self):
        recipe = self.tmp / "recipe"
        recipe.mkdir()
        (recipe / "PIN").write_text("a" * 40 + "\n")
        rl.write_recipe(recipe, rl.SavedRecipe({"BUILD.bazel": b""}, []))
        self.assertFalse((recipe / "PIN").exists())

    def test_patch_that_does_not_apply_stops_in_progress(self):
        upstream, pin = self.upstream({"a.txt": "one\n"})
        clone = self.clone(upstream, "work")
        recipe = self.tmp / "recipe"
        rl.apply_recipe(clone, recipe, pin, "rcr/test")
        (clone / "a.txt").write_text("two\n")
        rl.git(clone, "commit", "--quiet", "-am", "change a")
        rl.write_recipe(recipe, rl.recipe_from_clone(clone, pin))

        # Upstream moves on in a way that conflicts with the patch.
        (upstream / "a.txt").write_text("three\n")
        rl.git(upstream, "commit", "--quiet", "-am", "upstream change")
        new_pin = rl.head(upstream)
        fresh = self.clone(upstream, "fresh")
        result = rl.apply_recipe(fresh, recipe, new_pin, "rcr/test")
        self.assertIsNotNone(result.failed)
        self.assertEqual(rl.operation_in_progress(fresh), "git am/rebase")
        self.assertEqual(rl.unsaved_work(fresh, recipe), "git am/rebase in progress")

    def test_uncommitted_upstream_changes_are_listed_and_committed(self):
        upstream, pin = self.upstream({"a.txt": "one\n"})
        clone = self.clone(upstream, "work")
        rl.apply_recipe(clone, self.tmp / "recipe", pin, "rcr/test")
        (clone / "a.txt").write_text("two\n")
        (clone / "BUILD.bazel").write_text("")
        self.assertEqual(rl.uncommitted_upstream_changes(clone, pin), ["a.txt"])
        self.assertTrue(rl.commit_upstream_changes(clone, pin, "fix a"))
        self.assertEqual(rl.uncommitted_upstream_changes(clone, pin), [])
        self.assertEqual(len(rl.recipe_from_clone(clone, pin).patches), 1)


class TestFormatting(unittest.TestCase):

    def test_bazel_files(self):
        self.assertTrue(rl.is_bazel_file("pkg/BUILD.bazel"))
        self.assertTrue(rl.is_bazel_file("MODULE.bazel"))
        self.assertTrue(rl.is_bazel_file("x/defs.bzl"))
        self.assertTrue(rl.is_bazel_file("overrides.MODULE.bazel"))
        self.assertFalse(rl.is_bazel_file("src/a.c"))


if __name__ == "__main__":
    unittest.main()
