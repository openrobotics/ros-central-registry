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
Resolve a dated ros/rosdistro release tag (e.g. lyrical/2026-10-05) to exact
upstream git commits by following each repository's GBP release repo
(tracks.yaml + upstream tags), and write a vcs2l .repos file:

    distros/<distro>/releases/<date>.repos

Usage:
    bazel run //tools/dev:resolve_release -- --distro lyrical --release 2026-10-05
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
from typing import Callable, Dict, List, Optional, Set, Tuple
from urllib.parse import urlparse

import requests
import yaml

from tools.dev import rosdistro_fetch as rosdistro_lib

RELEASES_DIR = "releases"
RELEASE_DISTROS = ("humble", "jazzy", "lyrical")
ROSDISTRO_URL = "https://github.com/ros/rosdistro.git"
_SHA_RE = re.compile(r"[0-9a-f]{40}")
_DATED_TAG_RE = re.compile(r"^([a-z0-9_]+)/(\d{4}-\d{2}-\d{2})$")


@dataclass(frozen=True)
class ReleaseEntry:
    name: str
    gbp_url: str
    release_version: str
    upstream_version: str
    source_url: Optional[str] = None
    doc_url: Optional[str] = None


@dataclass(frozen=True)
class ResolvedRepo:
    name: str
    url: str
    sha: str
    release_version: str
    tag: str
    from_gbp_upstream: bool = False


def upstream_version(release_version: str) -> str:
    """Strip the bloom release increment suffix, e.g. '7.1.3-1' -> '7.1.3'."""
    if "-" in release_version:
        base, inc = release_version.rsplit("-", 1)
        if inc.isdigit():
            return base
    return release_version


def expand_release_tag(template: Optional[str], up_ver: str) -> Optional[str]:
    """
    Expand a bloom tracks.yaml `release_tag` template for `up_ver`.
    Returns None when the template is unset or interactive (:{ask}, :{none}).
    """
    if not template:
        return None
    template = str(template).strip()
    if not template or ":{ask}" in template or ":{none}" in template:
        return None
    if ":{version}" in template:
        return template.replace(":{version}", up_ver)
    return template


def extract_release_entries(distribution: dict) -> Dict[str, ReleaseEntry]:
    """Extract every repository with a release url and version from distribution.yaml."""
    entries: Dict[str, ReleaseEntry] = {}
    for name, info in (distribution.get("repositories") or {}).items():
        info = info or {}
        release = info.get("release") or {}
        gbp_url = release.get("url")
        rel_ver = release.get("version")
        if not gbp_url or not rel_ver:
            continue
        rel_ver = str(rel_ver)
        source = info.get("source") or {}
        doc = info.get("doc") or {}
        entries[name] = ReleaseEntry(
            name=name,
            gbp_url=str(gbp_url),
            release_version=rel_ver,
            upstream_version=upstream_version(rel_ver),
            source_url=str(source["url"]) if source.get("url") else None,
            doc_url=str(doc["url"]) if doc.get("url") else None,
        )
    return entries


def _github_owner_repo(url: str) -> Optional[Tuple[str, str]]:
    parsed = urlparse(url)
    if parsed.netloc != "github.com":
        return None
    parts = parsed.path.strip("/").removesuffix(".git").split("/")
    if len(parts) < 2:
        return None
    return parts[0], parts[1]


def fetch_tracks_yaml(gbp_url: str, session: Optional[requests.Session] = None) -> Optional[dict]:
    """Fetch and parse tracks.yaml from a GBP release repository's default branch."""
    owner_repo = _github_owner_repo(gbp_url)
    if not owner_repo:
        return None
    owner, repo = owner_repo
    getter = session.get if session is not None else requests.get
    for branch in ("master", "main"):
        url = f"https://raw.githubusercontent.com/{owner}/{repo}/{branch}/tracks.yaml"
        try:
            resp = getter(url, timeout=30)
        except requests.RequestException:
            return None
        if resp.status_code == 200:
            try:
                data = yaml.safe_load(resp.text)
                return data if isinstance(data, dict) else None
            except yaml.YAMLError:
                return None
        if resp.status_code != 404:
            return None
    return None


def parse_ls_remote_tags(output: str) -> Dict[str, str]:
    """
    Parse `git ls-remote --tags <url>` output into {tag_name: commit_sha}.
    For annotated tags, the peeled `^{}` commit SHA wins over the tag object SHA.
    """
    tags: Dict[str, str] = {}
    peeled: Dict[str, str] = {}
    for line in output.splitlines():
        parts = line.split()
        if len(parts) != 2:
            continue
        sha, ref = parts
        if not ref.startswith("refs/tags/"):
            continue
        name = ref[len("refs/tags/"):]
        if name.endswith("^{}"):
            peeled[name[:-3]] = sha
        else:
            tags[name] = sha
    tags.update(peeled)
    return tags


def git_ls_remote_tags(url: str) -> str:
    """Run `git ls-remote --tags <url>` without prompting for credentials."""
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    result = subprocess.run(
        ["git", "ls-remote", "--tags", url],
        capture_output=True,
        text=True,
        timeout=120,
        check=True,
        env=env,
    )
    return result.stdout


def candidate_tags(
    up_ver: str,
    repo_name: str,
    distro: str,
    track_tag: Optional[str] = None,
) -> List[str]:
    """Ordered candidate upstream tag names for a released version."""
    candidates: List[str] = []
    raw = [
        track_tag,
        up_ver,
        f"v{up_ver}",
        f"{distro}-{up_ver}",
        f"{repo_name}-{up_ver}",
        f"release/{up_ver}",
        f"releases/{up_ver}",
        f"ros2-{up_ver}",
    ]
    for c in raw:
        if c and c not in candidates:
            candidates.append(c)
    return candidates


def _select_track(tracks_data: Optional[dict], distro: str) -> dict:
    if not tracks_data:
        return {}
    tracks = tracks_data.get("tracks") or {}
    if not isinstance(tracks, dict):
        return {}
    if distro in tracks and isinstance(tracks[distro], dict):
        return tracks[distro]
    return {}


def resolve_one(
    entry: ReleaseEntry,
    distro: str,
    fetch_tracks: Callable[[str], Optional[dict]] = fetch_tracks_yaml,
    ls_remote_tags: Callable[[str], str] = git_ls_remote_tags,
) -> Tuple[Optional[ResolvedRepo], Optional[str]]:
    """
    Resolve one ReleaseEntry to its exact upstream commit SHA.
    Returns (ResolvedRepo, None) on success or (None, error_reason) on failure.
    """
    tracks_data = fetch_tracks(entry.gbp_url)
    track = _select_track(tracks_data, distro)
    track_vcs = str(track["vcs_uri"]).strip() if track.get("vcs_uri") else None
    track_tag = expand_release_tag(track.get("release_tag"), entry.upstream_version)

    # Candidate upstream git URLs in priority order.
    upstream_urls: List[str] = []
    for u in (track_vcs, entry.source_url, entry.doc_url):
        if u and u not in upstream_urls:
            upstream_urls.append(u)

    if track_tag and _SHA_RE.fullmatch(track_tag) and upstream_urls:
        return ResolvedRepo(
            name=entry.name,
            url=upstream_urls[0],
            sha=track_tag,
            release_version=entry.release_version,
            tag=track_tag,
        ), None

    candidates = candidate_tags(entry.upstream_version, entry.name, distro, track_tag)
    last_err: Optional[str] = None
    for url in upstream_urls:
        try:
            tags = parse_ls_remote_tags(ls_remote_tags(url))
        except (subprocess.SubprocessError, OSError) as e:
            msg = (getattr(e, "stderr", None) or str(e)).strip()
            last_err = msg.splitlines()[-1] if msg else type(e).__name__
            continue
        for tag in candidates:
            if tag in tags:
                return ResolvedRepo(
                    name=entry.name,
                    url=url,
                    sha=tags[tag],
                    release_version=entry.release_version,
                    tag=tag,
                ), None

    # Fallback: resolve `upstream/<upstream_version>` directly on the GBP release repo.
    gbp_tag = f"upstream/{entry.upstream_version}"
    try:
        gbp_tags = parse_ls_remote_tags(ls_remote_tags(entry.gbp_url))
    except (subprocess.SubprocessError, OSError) as e:
        msg = (getattr(e, "stderr", None) or str(e)).strip()
        err = msg.splitlines()[-1] if msg else type(e).__name__
        return None, f"upstream tag not found and GBP ls-remote failed ({err})"

    if gbp_tag in gbp_tags:
        return ResolvedRepo(
            name=entry.name,
            url=entry.gbp_url,
            sha=gbp_tags[gbp_tag],
            release_version=entry.release_version,
            tag=gbp_tag,
            from_gbp_upstream=True,
        ), None

    detail = f" ({last_err})" if last_err else ""
    return None, (
        f"no matching tag for {entry.upstream_version} in upstream "
        f"or {gbp_tag} in {entry.gbp_url}{detail}"
    )


def resolve_release(
    distribution: dict,
    distro: str,
    fetch_tracks: Callable[[str], Optional[dict]] = fetch_tracks_yaml,
    ls_remote_tags: Callable[[str], str] = git_ls_remote_tags,
    jobs: int = 32,
    only: Optional[Set[str]] = None,
) -> Tuple[Dict[str, ResolvedRepo], Dict[str, str]]:
    """Resolve all released repositories in `distribution` in parallel."""
    entries = extract_release_entries(distribution)
    if only is not None:
        entries = {k: v for k, v in entries.items() if k in only}

    resolved: Dict[str, ResolvedRepo] = {}
    failed: Dict[str, str] = {}

    def _one(entry: ReleaseEntry):
        repo, err = resolve_one(entry, distro, fetch_tracks=fetch_tracks, ls_remote_tags=ls_remote_tags)
        return entry.name, repo, err

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for name, repo, err in pool.map(_one, entries.values()):
            if repo is not None:
                resolved[name] = repo
            else:
                failed[name] = err or "unknown error"

    return resolved, failed


def render_release_repos(
    distro: str,
    release: str,
    resolved: Dict[str, ResolvedRepo],
    failed: Dict[str, str],
) -> str:
    """Render a vcs2l .repos file for a dated rosdistro release."""
    lines = [
        f"# Generated by `bazel run //tools/dev:resolve_release -- --distro {distro} --release {release}`"
        " -- do not edit by hand.",
        f"# distro: {distro}",
        f"# release: {release}",
        f"# rosdistro: https://github.com/ros/rosdistro/blob/{distro}/{release}/{distro}/distribution.yaml",
        "#",
        "# Exact upstream commits for each released repository in this rosdistro snapshot,",
        "# resolved via each repository's GBP release tracks.yaml and upstream git tags.",
    ]
    if not resolved:
        lines.append("repositories: {}")
    else:
        lines.append("repositories:")
        for name in sorted(resolved):
            r = resolved[name]
            note = f"{r.release_version} (tag {r.tag})"
            if r.from_gbp_upstream:
                note = f"{r.release_version} (from gbp {r.tag})"
            lines += [
                f"  {name}:",
                "    type: git",
                f"    url: {r.url}",
                f"    version: {r.sha}  # {note}",
            ]
    if failed:
        lines.append("")
        lines.append("# Unresolved repositories:")
        for name in sorted(failed):
            lines.append(f"#   {name}: {failed[name]}")
    return "\n".join(lines) + "\n"


def list_dated_releases(
    distro: str,
    ls_remote_tags: Callable[[str], str] = git_ls_remote_tags,
) -> List[str]:
    """
    List all dated `<distro>/YYYY-MM-DD` release tags on ros/rosdistro, sorted
    chronologically (oldest first).
    """
    tags = parse_ls_remote_tags(ls_remote_tags(ROSDISTRO_URL))
    dates: List[str] = []
    prefix = f"{distro}/"
    for name in tags:
        if not name.startswith(prefix):
            continue
        m = _DATED_TAG_RE.match(name)
        if m and m.group(1) == distro:
            dates.append(m.group(2))
    dates.sort()
    return dates


class _Memoize:
    """Thread-safe per-key memoizer (also caches exceptions) for network/git calls."""

    def __init__(self, fn: Callable[[str], object]) -> None:
        self._fn = fn
        self._guard = threading.Lock()
        self._key_locks: Dict[str, threading.Lock] = {}
        self._values: Dict[str, Tuple[bool, object]] = {}

    def __call__(self, key: str):
        with self._guard:
            if key in self._values:
                ok, val = self._values[key]
                if ok:
                    return val
                raise val  # type: ignore[misc]
            key_lock = self._key_locks.setdefault(key, threading.Lock())
        with key_lock:
            with self._guard:
                if key in self._values:
                    ok, val = self._values[key]
                    if ok:
                        return val
                    raise val  # type: ignore[misc]
            try:
                val = self._fn(key)
            except Exception as e:
                with self._guard:
                    self._values[key] = (False, e)
                raise
            with self._guard:
                self._values[key] = (True, val)
            return val


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--distro",
        action="append",
        help=f"ROS distribution name (repeatable; defaults to {', '.join(RELEASE_DISTROS)} with --all).",
    )
    parser.add_argument("--release", default=None, help="Single dated rosdistro release tag (e.g. 2026-10-05).")
    parser.add_argument(
        "--all",
        action="store_true",
        help="Resolve every dated ros/rosdistro release tag for the selected distro(s).",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-resolve and overwrite existing releases/<date>.repos files (with --all).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Output .repos path (single --release only; default: distros/<distro>/releases/<release>.repos).",
    )
    parser.add_argument("--jobs", type=int, default=32, help="Parallel git/HTTP workers (default: 32).")
    parser.add_argument("--repo", action="append", help="Only resolve these repositories (repeatable).")
    args = parser.parse_args()

    if args.all and args.release:
        parser.error("cannot combine --all with --release")
    if not args.all and not args.release:
        parser.error("pass either --release <YYYY-MM-DD> or --all")
    if args.all and args.output:
        parser.error("--output cannot be used with --all")

    distros = args.distro or (list(RELEASE_DISTROS) if args.all else [])
    if not distros:
        parser.error("--distro is required with --release")
    for d in distros:
        if d == "rolling":
            sys.exit("error: rolling has no dated releases to serialize to registry modules")

    repo_root = Path(os.environ.get("BUILD_WORKSPACE_DIRECTORY", ".")).resolve()
    only = set(args.repo) if args.repo else None

    # Share tracks.yaml and git ls-remote --tags caches across all distros & releases.
    cached_tracks = _Memoize(lambda url: fetch_tracks_yaml(url))
    cached_ls_remote = _Memoize(git_ls_remote_tags)

    for distro in distros:
        if args.all:
            dates = list_dated_releases(distro, ls_remote_tags=cached_ls_remote)
            print(f"Found {len(dates)} dated releases for {distro}.")
        else:
            dates = [args.release]

        for date in dates:
            out_path = args.output or (repo_root / "distros" / distro / RELEASES_DIR / f"{date}.repos")
            if args.all and out_path.exists() and not args.force:
                print(f"  [{distro}/{date}] already exists, skipping (use --force to regenerate)")
                continue
            ref = f"{distro}/{date}"
            distribution = rosdistro_lib.fetch_distribution_yaml_at_ref(distro, ref)
            resolved, failed = resolve_release(
                distribution,
                distro,
                fetch_tracks=cached_tracks,
                ls_remote_tags=cached_ls_remote,
                jobs=args.jobs,
                only=only,
            )
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(render_release_repos(distro, date, resolved, failed))
            gbp_fallbacks = sum(1 for r in resolved.values() if r.from_gbp_upstream)
            rel_out = out_path.relative_to(repo_root) if out_path.is_relative_to(repo_root) else out_path
            print(
                f"  [{ref}] wrote {rel_out}: "
                f"{len(resolved)} resolved ({gbp_fallbacks} via GBP upstream tag), {len(failed)} unresolved."
            )
            if failed and not args.all:
                for name in sorted(failed):
                    print(f"    UNRESOLVED {name}: {failed[name]}", file=sys.stderr)


if __name__ == "__main__":
    main()
