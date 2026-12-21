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

"""
Shared helpers for the dev workspace tools: reading layered .repos files,
finding packages in a checkout, and moving a recipe between
distros/<distro>/recipes/<repo>/ and a git branch in a clone.

A recipe is the difference between an upstream commit (the repository's pin
in distros/<distro>/repos/) and a checkout that builds with Bazel:

    recipes/<repo>/overlay/   files that don't exist upstream, relative to the repo root
    recipes/<repo>/patches/   changes to upstream files, as `git format-patch` output

The pin itself lives only in the .repos files; a recipe and the pin it was
saved against change in the same commit.

In a clone, the same recipe is a branch on top of the pin: one commit with
every overlay file, then one commit per patch.
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

import yaml

OVERLAY_DIR = "overlay"
PATCHES_DIR = "patches"
# Written by earlier versions of these tools; removed when a recipe is saved.
LEGACY_PIN_FILE = "PIN"
OVERLAY_SUBJECT = "rcr: add Bazel files"
STATE_FILE = "rcr-state.json"  # inside each clone's .git directory
IGNORE_MARKERS = ("COLCON_IGNORE", "AMENT_IGNORE", "CATKIN_IGNORE")
# Commits the tools create themselves get a fixed identity, so they work where
# git has no user configured (CI) and produce the same patches everywhere.
TOOL_IDENTITY = {
    "GIT_AUTHOR_NAME": "ROS Central Registry",
    "GIT_AUTHOR_EMAIL": "rcr@openrobotics.org",
    "GIT_COMMITTER_NAME": "ROS Central Registry",
    "GIT_COMMITTER_EMAIL": "rcr@openrobotics.org",
    # A fixed date keeps the overlay commit (and so every patch's parent) stable.
    "GIT_AUTHOR_DATE": "2026-01-01T00:00:00Z",
    "GIT_COMMITTER_DATE": "2026-01-01T00:00:00Z",
}


class RecipeError(Exception):
    """A recipe operation can't go ahead; the message says why."""


def branch_name(distro: str) -> str:
    return f"rcr/{distro}"


# ---------------------------------------------------------------------------
# Layered .repos files
# ---------------------------------------------------------------------------


def read_layer(path: Path, _seen: Optional[Set[Path]] = None) -> Dict[str, dict]:
    """
    Every repository a layered .repos file imports, with vcs2l's semantics:
    the files named by `extends` first, in order and relative to this file,
    then this file's own entries, which win.
    """
    path = path.resolve()
    seen = set(_seen or ())
    if path in seen:
        raise RecipeError(f"circular extends at {path}")
    seen.add(path)
    data = yaml.safe_load(path.read_text()) or {}
    parents = data.get("extends") or []
    repos: Dict[str, dict] = {}
    for parent in [parents] if isinstance(parents, str) else parents:
        repos.update(read_layer(path.parent / parent, seen))
    repos.update(data.get("repositories") or {})
    return repos


def layer_chain(path: Path) -> List[str]:
    """The layer names a file is built from, itself last (e.g. ros_core, ros_base)."""
    data = yaml.safe_load(path.read_text()) or {}
    parents = data.get("extends") or []
    names: List[str] = []
    for parent in [parents] if isinstance(parents, str) else parents:
        for name in layer_chain(path.parent / parent):
            if name not in names:
                names.append(name)
    names.append(path.stem)
    return names


ALL_REPOS_LAYER = "rosdistro"
# Repositories outside rosdistro that a distribution's Bazel files need (for
# example the protobuf type supports rosidl_core_generators uses), pinned to
# the commits the RCR modules use. Written by //tools/dev:setup_workspace.
BAZEL_REPOS_FILE = "bazel.repos"


def distro_pins(distro_dir: Path) -> Dict[str, dict]:
    """Every repository a distribution can check out: rosdistro.repos plus bazel.repos."""
    pins = read_layer(distro_dir / "repos" / f"{ALL_REPOS_LAYER}.repos")
    extra = distro_dir / "repos" / BAZEL_REPOS_FILE
    if extra.exists():
        pins.update(read_layer(extra))
    return pins


# ---------------------------------------------------------------------------
# Packages
# ---------------------------------------------------------------------------


def find_packages(repo_dir: Path) -> Dict[str, str]:
    """
    package name -> path relative to the repository root ("." for the root),
    for every package.xml not under a directory colcon would ignore.
    """
    found: Dict[str, str] = {}
    for root, dirs, files in os.walk(repo_dir):
        dirs[:] = sorted(d for d in dirs if d != ".git")
        if any(m in files for m in IGNORE_MARKERS):
            dirs[:] = []
            continue
        if "package.xml" in files:
            text = (Path(root) / "package.xml").read_text(errors="replace")
            m = re.search(r"<name>\s*([^<\s]+)\s*</name>", text)
            if m:
                rel = os.path.relpath(root, repo_dir)
                found[m.group(1)] = "." if rel == "." else rel.replace(os.sep, "/")
            dirs[:] = []  # packages don't nest
    return found


# ---------------------------------------------------------------------------
# git
# ---------------------------------------------------------------------------


def git(repo: Path, *args: str, check: bool = True, env: Optional[dict] = None,
        input: Optional[str] = None) -> subprocess.CompletedProcess:
    full_env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    if env:
        full_env.update(env)
    result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True,
                            env=full_env, input=input)
    if check and result.returncode != 0:
        raise RecipeError(f"git {' '.join(args)} failed in {repo}: {result.stderr.strip()}")
    return result


def head(repo: Path) -> str:
    return git(repo, "rev-parse", "HEAD").stdout.strip()


def is_dirty(repo: Path) -> bool:
    return bool(git(repo, "status", "--porcelain").stdout.strip())


def operation_in_progress(repo: Path) -> Optional[str]:
    gitdir = Path(git(repo, "rev-parse", "--absolute-git-dir").stdout.strip())
    for name, what in (("rebase-apply", "git am/rebase"), ("rebase-merge", "git rebase"),
                       ("MERGE_HEAD", "git merge"), ("CHERRY_PICK_HEAD", "git cherry-pick")):
        if (gitdir / name).exists():
            return what
    return None


def has_commit(repo: Path, sha: str) -> bool:
    return git(repo, "cat-file", "-e", f"{sha}^{{commit}}", check=False).returncode == 0


def ensure_commit(repo: Path, sha: str) -> None:
    """Fetch `sha` from origin if the clone doesn't have it yet."""
    if not has_commit(repo, sha):
        git(repo, "fetch", "--quiet", "origin", sha)
    if not has_commit(repo, sha):
        raise RecipeError(f"{sha} is not available from origin in {repo}")


def files_at(repo: Path, rev: str) -> Set[str]:
    out = git(repo, "ls-tree", "-r", "-z", "--name-only", rev).stdout
    return {p for p in out.split("\0") if p}


def working_files(repo: Path) -> Set[str]:
    """Tracked plus untracked-but-not-ignored files in the working tree."""
    out = git(repo, "ls-files", "-z", "--cached", "--others", "--exclude-standard").stdout
    return {p for p in out.split("\0") if p and (repo / p).exists()}


def buildifier() -> Optional[str]:
    """The buildifier binary to format Bazel files with: $BUILDIFIER, else from PATH."""
    return os.environ.get("BUILDIFIER") or shutil.which("buildifier")


def is_bazel_file(path: str) -> bool:
    name = os.path.basename(path)
    return name in ("BUILD", "BUILD.bazel", "MODULE.bazel", "REPO.bazel") or name.endswith((".bzl", ".MODULE.bazel"))


def format_bazel_files(paths: List[Path]) -> bool:
    """
    Format Bazel files with buildifier, as CI's lint check requires. Returns
    False (and warns once) if no buildifier is available.
    """
    paths = [p for p in paths if p.exists()]
    if not paths:
        return True
    tool = buildifier()
    if not tool:
        print("warning: buildifier not found (set $BUILDIFIER or put it on PATH); "
              "Bazel files were not formatted", file=sys.stderr)
        return False
    for i in range(0, len(paths), 200):
        subprocess.run([tool, "-mode=fix", *map(str, paths[i:i + 200])], check=False, capture_output=True)
    return True


# ---------------------------------------------------------------------------
# State recorded in each clone, so tools can tell saved from unsaved work
# ---------------------------------------------------------------------------


def recipe_hash(recipe_dir: Path) -> str:
    """A hash of every file in a recipe, so a changed recipe is noticed."""
    h = hashlib.sha256()
    if recipe_dir.exists():
        for path in sorted(p for p in recipe_dir.rglob("*") if p.is_file()):
            h.update(str(path.relative_to(recipe_dir)).encode() + b"\0")
            h.update(path.read_bytes() + b"\0")
    return h.hexdigest()


def _state_path(repo: Path) -> Path:
    return Path(git(repo, "rev-parse", "--absolute-git-dir").stdout.strip()) / STATE_FILE


def read_state(repo: Path) -> dict:
    path = _state_path(repo)
    return json.loads(path.read_text()) if path.exists() else {}


def write_state(repo: Path, pin: str, recipe_dir: Path) -> None:
    _state_path(repo).write_text(json.dumps(
        {"pin": pin, "head": head(repo), "recipe": recipe_hash(recipe_dir)}, indent=2) + "\n")


def unsaved_work(repo: Path, recipe_dir: Path) -> Optional[str]:
    """
    Why resetting this clone would lose work, or None if it wouldn't: it has
    uncommitted changes, an operation in progress, or commits made since the
    recipe was last applied or saved.
    """
    op = operation_in_progress(repo)
    if op:
        return f"{op} in progress"
    state = read_state(repo)
    if is_dirty(repo):
        # Uncommitted edits that save_recipes has already written to the recipe
        # (new files are saved straight from the working tree) aren't unsaved.
        if state.get("head") == head(repo) and recipe_matches(repo, state["pin"], recipe_dir):
            return None
        return "uncommitted changes"
    if not state:
        # Never set up by these tools: fine to reset if HEAD is an upstream
        # commit (as vcs2l leaves a fresh clone), not if someone committed here.
        upstream = git(repo, "for-each-ref", "--contains", "HEAD", "refs/remotes", "refs/tags",
                       check=False).stdout.strip()
        return None if upstream else "commits that aren't upstream, and no record of a recipe"
    if state.get("head") != head(repo):
        return "commits not saved to the recipe"
    return None


# ---------------------------------------------------------------------------
# Recipe -> branch
# ---------------------------------------------------------------------------


@dataclass
class ApplyResult:
    overlay_files: int = 0
    applied: List[str] = field(default_factory=list)
    failed: Optional[str] = None      # the patch that stopped `git am`
    detail: str = ""


def apply_recipe(repo: Path, recipe_dir: Path, pin: str, branch: str) -> ApplyResult:
    """
    Reset `branch` to `pin` and replay the recipe on it: one commit with the
    overlay, then `git am` for each patch. Stops at the first patch that
    doesn't apply, leaving `git am` in progress for the developer (or agent)
    to resolve with `git am --continue`.
    """
    result = ApplyResult()
    ensure_commit(repo, pin)
    git(repo, "checkout", "--quiet", "--force", "-B", branch, pin)
    git(repo, "clean", "--quiet", "-fdx")
    overlay = recipe_dir / OVERLAY_DIR
    if overlay.is_dir():
        for src in sorted(p for p in overlay.rglob("*") if p.is_file()):
            rel = src.relative_to(overlay)
            dst = repo / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
            os.chmod(dst, src.stat().st_mode)
            result.overlay_files += 1
        if result.overlay_files:
            git(repo, "add", "--all", "--force", ".")
            git(repo, "commit", "--quiet", "--no-verify", "-m", OVERLAY_SUBJECT, env=TOOL_IDENTITY)
    patches = sorted((recipe_dir / PATCHES_DIR).glob("*.patch")) if (recipe_dir / PATCHES_DIR).is_dir() else []
    for patch in patches:
        r = git(repo, "am", "--quiet", "--3way", "--keep-cr", str(patch), check=False,
                env={k: v for k, v in TOOL_IDENTITY.items() if k.startswith("GIT_COMMITTER")})
        if r.returncode != 0:
            result.failed = patch.name
            result.detail = (r.stdout + r.stderr).strip()
            return result
        result.applied.append(patch.name)
    return result


# ---------------------------------------------------------------------------
# Branch -> recipe
# ---------------------------------------------------------------------------


@dataclass
class SavedRecipe:
    overlay: Dict[str, bytes]
    patches: List[Tuple[str, str]]


def overlay_commit(repo: Path, pin: str) -> Optional[str]:
    """The overlay commit directly on top of `pin`, if there is one."""
    out = git(repo, "rev-list", "--reverse", "--format=%H %s", "--no-commit-header",
              f"{pin}..HEAD", check=False).stdout.splitlines()
    if out and out[0].split(" ", 1)[1:] == [OVERLAY_SUBJECT]:
        return out[0].split(" ", 1)[0]
    return None


def commit_upstream_changes(repo: Path, pin: str, message: str) -> bool:
    """Commit uncommitted changes to files that exist upstream; returns whether any."""
    upstream = files_at(repo, pin)
    changed = [p for p in git(repo, "diff", "-z", "--name-only", "--ignore-submodules=dirty", "HEAD").stdout.split("\0")
               if p and p in upstream]
    if not changed:
        return False
    git(repo, "add", "--", *changed)
    git(repo, "commit", "--quiet", "--no-verify", "-m", message)
    return True


def uncommitted_upstream_changes(repo: Path, pin: str) -> List[str]:
    upstream = files_at(repo, pin)
    return sorted(p for p in git(repo, "diff", "-z", "--name-only", "--ignore-submodules=dirty", "HEAD").stdout.split("\0")
                  if p and p in upstream)


def recipe_from_clone(repo: Path, pin: str) -> SavedRecipe:
    """
    Read a recipe back out of a clone: every working-tree file that doesn't
    exist at `pin` is overlay; every commit after the overlay commit that
    touches upstream files becomes a patch, limited to those files.
    """
    upstream = files_at(repo, pin)
    overlay = {p: (repo / p).read_bytes() for p in sorted(working_files(repo) - upstream)}
    base = overlay_commit(repo, pin) or pin
    patches: List[Tuple[str, str]] = []
    excludes = [f":(exclude,literal){p}" for p in sorted(files_at(repo, "HEAD") - upstream)]
    with tempfile.TemporaryDirectory() as out:
        git(repo, "format-patch", "--quiet", "--zero-commit", "--no-signature", "--full-index",
            "--keep-subject", "-o", out, f"{base}..HEAD", "--", ".", *excludes)
        for path in sorted(Path(out).glob("*.patch")):
            patches.append((path.name, path.read_bytes().decode("utf-8", errors="surrogateescape")))
    return SavedRecipe(overlay, patches)


def recipe_matches(repo: Path, pin: str, recipe_dir: Path) -> bool:
    """Whether saving the clone now would leave its recipe exactly as it is."""
    if not recipe_dir.exists() or uncommitted_upstream_changes(repo, pin):
        return False
    with tempfile.TemporaryDirectory() as d:
        scratch = Path(d) / "recipe"
        write_recipe(scratch, recipe_from_clone(repo, pin))
        return recipe_hash(scratch) == recipe_hash(recipe_dir)


def write_recipe(recipe_dir: Path, saved: SavedRecipe) -> bool:
    """Replace a recipe's overlay and patches; returns whether anything changed."""
    before = recipe_hash(recipe_dir)
    for sub in (OVERLAY_DIR, PATCHES_DIR):
        if (recipe_dir / sub).exists():
            shutil.rmtree(recipe_dir / sub)
    for rel, data in saved.overlay.items():
        dst = recipe_dir / OVERLAY_DIR / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(data)
    for name, text in saved.patches:
        dst = recipe_dir / PATCHES_DIR / name
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(text.encode("utf-8", errors="surrogateescape"))
    recipe_dir.mkdir(parents=True, exist_ok=True)
    (recipe_dir / LEGACY_PIN_FILE).unlink(missing_ok=True)
    return recipe_hash(recipe_dir) != before
