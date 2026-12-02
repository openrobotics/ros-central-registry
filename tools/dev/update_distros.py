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
Generate distros/<distro>/ros2.repos: one vcstool entry per repository in
ros/rosdistro's <distro>/distribution.yaml, pinned to the commit SHA at the
tip of the development branch that repository's `source` entry names.

Usage:
    bazel run //tools/dev:update_distros                     # all DEFAULT_DISTROS
    bazel run //tools/dev:update_distros -- --distro rolling

distribution.yaml is read from ros/rosdistro's master tip (pinned to the SHA
it resolved to, recorded in the file header). Each branch tip is resolved
with `git ls-remote`, so it works for any git host and costs no GitHub API
quota. A repository with no `source` entry falls back to its `doc` entry
(which names a URL and branch too); one with neither (release-only) is
listed as a comment at the end of the file, since it has no development
branch to track.

If a branch can't be resolved (network error, deleted branch, repo gone)
and the existing file already pins that same URL, the old pin is kept and
marked stale rather than dropped. If no entry changed, the existing file is
left untouched, so a rosdistro-only header change never produces a diff.
"""

import argparse
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

import yaml

from tools.ci import rosdistro_lib

DEFAULT_DISTROS = ("humble", "jazzy", "lyrical", "rolling")
ROSDISTRO_URL = "https://github.com/ros/rosdistro.git"
_SHA_RE = re.compile(r"[0-9a-f]{40}")


@dataclass(frozen=True)
class RepoSource:
    name: str
    type: str
    url: str
    ref: str
    origin: str  # "source" or "doc": which distribution.yaml entry it came from


@dataclass(frozen=True)
class PinnedRepo:
    source: RepoSource
    sha: str
    stale: bool = False


def select_sources(distribution: dict) -> Tuple[Dict[str, RepoSource], Dict[str, str]]:
    """
    Pick the development branch of every repository in a parsed
    distribution.yaml. Returns (sources, skipped), where skipped maps a
    repository with no trackable branch to the reason why.
    """
    sources: Dict[str, RepoSource] = {}
    skipped: Dict[str, str] = {}
    for name, info in (distribution.get("repositories") or {}).items():
        info = info or {}
        for origin in ("source", "doc"):
            entry = info.get(origin)
            if entry and entry.get("url") and entry.get("version"):
                sources[name] = RepoSource(
                    name=name,
                    type=entry.get("type", "git"),
                    url=entry["url"],
                    ref=str(entry["version"]),
                    origin=origin,
                )
                break
        else:
            release = info.get("release") or {}
            if release.get("url"):
                skipped[name] = f"release-only ({release['url']})"
            else:
                skipped[name] = "no source, doc or release entry"
    return sources, skipped


def parse_ls_remote(output: str, ref: str) -> Optional[str]:
    """
    Pick the commit `ref` names out of `git ls-remote <url> <patterns>`
    output: a branch wins over a tag, and an annotated tag resolves to the
    commit it points at (its peeled `^{}` line).
    """
    refs = {}
    for line in output.splitlines():
        parts = line.split()
        if len(parts) == 2:
            refs[parts[1]] = parts[0]
    for candidate in (f"refs/heads/{ref}", f"refs/tags/{ref}^{{}}", f"refs/tags/{ref}"):
        if candidate in refs:
            return refs[candidate]
    return None


def git_ls_remote(url: str, ref: str) -> str:
    """Run `git ls-remote` for one ref, never prompting for credentials."""
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    result = subprocess.run(
        ["git", "ls-remote", url, f"refs/heads/{ref}", f"refs/tags/{ref}", f"refs/tags/{ref}^{{}}"],
        capture_output=True, text=True, timeout=120, check=True, env=env,
    )
    return result.stdout


def resolve_ref(url: str, ref: str, ls_remote: Callable[[str, str], str] = git_ls_remote) -> str:
    """Resolve a branch/tag (or pass through a full SHA) to a commit SHA."""
    if _SHA_RE.fullmatch(ref):
        return ref
    sha = parse_ls_remote(ls_remote(url, ref), ref)
    if sha is None:
        raise LookupError(f"{ref} not found in {url}")
    return sha


def pin_sources(
    sources: Dict[str, RepoSource],
    previous: Dict[str, dict],
    ls_remote: Callable[[str, str], str] = git_ls_remote,
    jobs: int = 32,
) -> Tuple[Dict[str, PinnedRepo], Dict[str, str]]:
    """
    Resolve every source to a SHA in parallel. Returns (pinned, failed). A
    failure falls back to the previous pin when it was for the same URL.
    """
    def _one(src: RepoSource):
        try:
            return src, resolve_ref(src.url, src.ref, ls_remote), None
        except (subprocess.SubprocessError, LookupError, OSError) as e:
            # git's own reason (e.g. "repository not found") is on stderr, not in str(e)
            msg = (getattr(e, "stderr", None) or str(e)).strip()
            return src, None, msg.splitlines()[-1] if msg else type(e).__name__

    pinned: Dict[str, PinnedRepo] = {}
    failed: Dict[str, str] = {}
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for src, sha, err in pool.map(_one, sources.values()):
            if sha:
                pinned[src.name] = PinnedRepo(src, sha)
                continue
            old = previous.get(src.name) or {}
            if old.get("url") == src.url and _SHA_RE.fullmatch(str(old.get("version", ""))):
                pinned[src.name] = PinnedRepo(src, str(old["version"]), stale=True)
            else:
                failed[src.name] = f"could not resolve {src.ref} ({err})"
    return pinned, failed


def load_previous(path: Path) -> Dict[str, dict]:
    """The `repositories` mapping of an existing ros2.repos, or {}."""
    if not path.exists():
        return {}
    data = yaml.safe_load(path.read_text()) or {}
    return data.get("repositories") or {}


def render_repos(
    distro: str,
    rosdistro_sha: str,
    pinned: Dict[str, PinnedRepo],
    excluded: Dict[str, str],
) -> str:
    """Render a deterministic vcstool .repos file (sorted, no timestamps)."""
    lines = [
        "# Generated by `bazel run //tools/dev:update_distros` -- do not edit by hand.",
        f"# distro: {distro}",
        f"# rosdistro: https://github.com/ros/rosdistro/blob/{rosdistro_sha}/{distro}/distribution.yaml",
        "#",
        "# Each version is the commit at the tip of the branch named in the",
        "# trailing comment (from the repository's distribution.yaml entry).",
        "repositories:",
    ]
    for name in sorted(pinned):
        p = pinned[name]
        note = p.source.ref
        if p.source.origin != "source":
            note += f" (from {p.source.origin} entry)"
        if p.stale:
            note += " (stale: branch could not be resolved, previous pin kept)"
        lines += [
            f"  {name}:",
            f"    type: {p.source.type}",
            f"    url: {p.source.url}",
            f"    version: {p.sha}  # {note}",
        ]
    if excluded:
        lines += ["", "# Not included (no development branch to pin):"]
        lines += [f"#   {name}: {excluded[name]}" for name in sorted(excluded)]
    return "\n".join(lines) + "\n"


def _entries(text: str) -> List[str]:
    """Every line but the `# rosdistro:` provenance one, which moves every run."""
    return [line for line in text.splitlines() if not line.startswith("# rosdistro: ")]


def write_if_changed(path: Path, text: str) -> bool:
    """Write `text` unless the existing file differs only in its header."""
    if path.exists() and _entries(path.read_text()) == _entries(text):
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return True


def generate(distro: str, rosdistro_sha: str, out_root: Path, jobs: int) -> Tuple[Path, bool, Dict[str, str]]:
    distribution = rosdistro_lib.fetch_distribution_yaml_at_ref(distro, rosdistro_sha)
    sources, skipped = select_sources(distribution)
    path = out_root / distro / "ros2.repos"
    pinned, failed = pin_sources(sources, load_previous(path), jobs=jobs)
    changed = write_if_changed(path, render_repos(distro, rosdistro_sha, pinned, {**skipped, **failed}))
    stale = {n: "stale" for n, p in pinned.items() if p.stale}
    return path, changed, {**failed, **stale}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--distro", action="append", help="Distribution to generate (repeatable). "
                        f"Default: {', '.join(DEFAULT_DISTROS)}.")
    parser.add_argument("--rosdistro-ref", default="master", help="ros/rosdistro branch, tag or SHA to read.")
    parser.add_argument("--output-root", type=Path, help="Default: <repo>/distros.")
    parser.add_argument("--jobs", type=int, default=32, help="Parallel git ls-remote calls.")
    args = parser.parse_args()

    workspace = Path(os.environ.get("BUILD_WORKSPACE_DIRECTORY", ".")).resolve()
    out_root = (args.output_root or workspace / "distros").resolve()
    try:
        rosdistro_sha = resolve_ref(ROSDISTRO_URL, args.rosdistro_ref)
    except (subprocess.SubprocessError, LookupError) as e:
        sys.exit(f"error: could not resolve ros/rosdistro {args.rosdistro_ref}: {e}")

    for distro in args.distro or DEFAULT_DISTROS:
        path, changed, problems = generate(distro, rosdistro_sha, out_root, args.jobs)
        print(f"{distro}: {'wrote' if changed else 'unchanged'} {path}")
        for name in sorted(problems):
            print(f"  warning: {name}: {problems[name]}", file=sys.stderr)


if __name__ == "__main__":
    main()
