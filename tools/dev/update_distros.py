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
Generate layered vcs2l repository files for each distribution, one per ROS 2
variant plus one for everything else in ros/rosdistro:

    distros/<distro>/repos/ros_core.repos
    distros/<distro>/repos/ros_base.repos      extends ros_core.repos
    distros/<distro>/repos/desktop.repos       extends ros_base.repos
    distros/<distro>/repos/perception.repos    extends ros_base.repos
    distros/<distro>/repos/simulation.repos    extends ros_base.repos
    distros/<distro>/repos/desktop_full.repos  extends desktop, perception, simulation
    distros/<distro>/repos/rosdistro.repos     extends desktop_full.repos

Each file lists only the repositories its layer adds; importing it with vcs2l
also imports everything it `extends`. Importing rosdistro.repos therefore
checks out every repository in <distro>/distribution.yaml.

Usage:
    bazel run //tools/dev:update_distros                     # all DEFAULT_DISTROS
    bazel run //tools/dev:update_distros -- --distro rolling
    bazel run //tools/dev:update_distros -- --distro lyrical --repo rclcpp   # re-pin one repository

Import a layer (vcs2l resolves `extends` relative to the input file, so it
has to be given with --input rather than on stdin):
    vcs import --input distros/rolling/repos/desktop.repos src

Every repository is pinned to the commit SHA at the tip of the development
branch its distribution.yaml `source` entry names. distribution.yaml is read
from ros/rosdistro's master tip (pinned to the SHA it resolved to, recorded
in each file header). Each branch tip is resolved with `git ls-remote`, so it
works for any git host and costs no GitHub API quota. A repository with no
`source` entry falls back to its `doc` entry (which names a URL and branch
too); one with neither (release-only) is listed as a comment at the end of
the layer that needs it, since it has no development branch to track.

Which layer a repository belongs to comes from the variant metapackages in
ros2/variants (see VARIANTS and generate_layers()).

If a branch can't be resolved (network error, deleted branch, repo gone)
and an existing file already pins that same URL, the old pin is kept and
marked stale rather than dropped. A file whose entries didn't change is left
untouched, so a rosdistro-only header change never produces a diff.
"""

import argparse
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional, Set, Tuple
from urllib.parse import urlparse

import requests
import yaml

from tools.dev import rosdistro_fetch as rosdistro_lib

DEFAULT_DISTROS = ("humble", "jazzy", "lyrical", "rolling")
ROSDISTRO_URL = "https://github.com/ros/rosdistro.git"
_SHA_RE = re.compile(r"[0-9a-f]{40}")

# The ROS 2 variants (REP 2001) to write a layered .repos file for. Each is a
# metapackage in https://github.com/ros2/variants; which variants it builds on
# (and so which files it `extends`) comes from its package.xml, e.g. ros_base
# exec_depends on ros_core and desktop_full on desktop, perception and
# simulation.
VARIANTS = ("ros_core", "ros_base", "desktop", "perception", "simulation", "desktop_full")
# The distribution.yaml repository holding the variant metapackages.
VARIANTS_REPO = "variants"
# The last layer: every repository in distribution.yaml no variant needs.
ROSDISTRO_LAYER = "rosdistro"
# Optional CI layer: repositories in ros2/ros2's ros2.repos that aren't already
# in `desktop`, plus a pinless `ci.txt` filter for `--config=ci`.
CI_LAYER = "ci"
CI_BASE_VARIANT = "desktop"
CI_SKIP_REPOS = frozenset({"googletest"})
ROS2_REPOS_URL = "https://raw.githubusercontent.com/ros2/ros2/{distro}/ros2.repos"
# The layer files live in distros/<distro>/<REPOS_DIR>/.
REPOS_DIR = "repos"
# What earlier versions of this tool wrote, directly in distros/<distro>/; removed.
LEGACY_REPOS_FILE = "ros2.repos"
# Header lines recording where the inputs came from. They move whenever
# rosdistro or ros2/variants gains an unrelated commit, so they alone never
# cause a file to be rewritten (see write_if_changed).
_PROVENANCE_PREFIXES = ("# rosdistro: ", "# variants: ")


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
    only: Optional[Set[str]] = None,
) -> Tuple[Dict[str, PinnedRepo], Dict[str, str]]:
    """
    Resolve every source to a SHA in parallel. Returns (pinned, failed). A
    failure falls back to the previous pin when it was for the same URL.

    With `only`, every other repository keeps its previous pin (if it had one
    for the same URL) without being resolved again, so only those pins move.
    """
    pinned: Dict[str, PinnedRepo] = {}
    if only is not None:
        kept = {}
        for name, src in sources.items():
            old = previous.get(name) or {}
            if (name not in only and old.get("url") == src.url
                    and _SHA_RE.fullmatch(str(old.get("version", "")))):
                pinned[name] = PinnedRepo(src, str(old["version"]))
            else:
                kept[name] = src
        sources = kept
    def _one(src: RepoSource):
        try:
            return src, resolve_ref(src.url, src.ref, ls_remote), None
        except (subprocess.SubprocessError, LookupError, OSError) as e:
            # git's own reason (e.g. "repository not found") is on stderr, not in str(e)
            msg = (getattr(e, "stderr", None) or str(e)).strip()
            return src, None, msg.splitlines()[-1] if msg else type(e).__name__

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
    """The `repositories` mapping of an existing .repos file, or {}."""
    if not path.exists():
        return {}
    data = yaml.safe_load(path.read_text()) or {}
    return data.get("repositories") or {}


def load_previous_pins(distro_dir: Path) -> Dict[str, dict]:
    """Every repository pinned by any existing .repos file for a distro."""
    previous: Dict[str, dict] = {}
    for path in sorted(distro_dir.glob("*.repos")):
        previous.update(load_previous(path))
    return previous


def _repositories_lines(pinned: Dict[str, PinnedRepo]) -> List[str]:
    """The sorted `repositories:` block for `pinned`."""
    if not pinned:
        return ["repositories: {}"]
    lines = ["repositories:"]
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
    return lines


def _excluded_lines(title: str, excluded: Dict[str, str]) -> List[str]:
    if not excluded:
        return []
    return ["", f"# {title}"] + [f"#   {name}: {excluded[name]}" for name in sorted(excluded)]


def _entries(text: str) -> List[str]:
    """Every line but the provenance ones, which move on unrelated commits."""
    return [line for line in text.splitlines() if not line.startswith(_PROVENANCE_PREFIXES)]


def write_if_changed(path: Path, text: str) -> bool:
    """Write `text` unless the existing file differs only in its header."""
    if path.exists() and _entries(path.read_text()) == _entries(text):
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return True


# ---------------------------------------------------------------------------
# Variant layers
# ---------------------------------------------------------------------------


def _github_raw_url(repo_url: str, ref: str, path: str) -> str:
    """raw.githubusercontent.com URL of `path` at `ref` in a GitHub repository."""
    parsed = urlparse(repo_url)
    if parsed.netloc != "github.com":
        raise ValueError(f"not a GitHub repository: {repo_url}")
    owner, repo = parsed.path.strip("/").split("/")[:2]
    repo = repo[:-len(".git")] if repo.endswith(".git") else repo
    return f"https://raw.githubusercontent.com/{owner}/{repo}/{ref}/{path}"


def released_packages(distribution: dict) -> Tuple[Dict[str, str], Dict[str, str]]:
    """
    Map every released package in a parsed distribution.yaml to the
    repository it comes from, and to the URL of its package.xml at its
    release tag (the root of bloom's release branch). Returns
    (package -> repository, package -> package.xml URL).
    """
    repo_of: Dict[str, str] = {}
    package_xml_url: Dict[str, str] = {}
    for repo_name, info in (distribution.get("repositories") or {}).items():
        release = (info or {}).get("release") or {}
        tag_template = (release.get("tags") or {}).get("release")
        packages = release.get("packages") or [repo_name]
        for package in packages:
            repo_of[package] = repo_name
            if release.get("url") and release.get("version") and tag_template:
                tag = tag_template.format(package=package, version=release["version"])
                try:
                    package_xml_url[package] = _github_raw_url(release["url"], tag, "package.xml")
                except ValueError:
                    pass
    return repo_of, package_xml_url


def fetch_package_xml(url: str) -> Set[str]:
    """Every dependency a package.xml at `url` declares (see rosdistro_lib)."""
    response = requests.get(url, timeout=60)
    response.raise_for_status()
    return rosdistro_lib.parse_package_xml_dependencies(response.text)


def dependency_closures(
    roots: Dict[str, Set[str]],
    known: Set[str],
    deps_of: Callable[[str], Set[str]],
    jobs: int = 32,
) -> Dict[str, Set[str]]:
    """
    The transitive closure of each root package (the root included), over
    the dependency names in `known` -- anything else is a system dependency.
    `roots` maps each root to its direct dependencies, which are used
    instead of `deps_of` whenever the walk reaches a root; every other
    package's dependencies are looked up once with `deps_of`, `jobs` at a
    time.
    """
    graph: Dict[str, Set[str]] = {root: set(deps) & known for root, deps in roots.items()}
    frontier = set().union(*graph.values()) - set(graph) if graph else set()
    with ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
        while frontier:
            batch = sorted(frontier)
            for package, deps in zip(batch, pool.map(deps_of, batch)):
                graph[package] = set(deps) & known
            frontier = set().union(*(graph[p] for p in batch)) - set(graph)

    def closure(root: str) -> Set[str]:
        seen, stack = set(), [root]
        while stack:
            package = stack.pop()
            if package not in seen:
                seen.add(package)
                stack.extend(graph.get(package, ()))
        return seen

    return {root: closure(root) for root in roots}


def variant_parents(variant_deps: Dict[str, Set[str]]) -> Dict[str, List[str]]:
    """
    The variants each variant directly builds on, in VARIANTS order, minus
    any already reachable through another parent (so desktop_full extends
    desktop, perception and simulation, not ros_base too).
    """
    direct = {v: [p for p in VARIANTS if p in variant_deps.get(v, ())] for v in variant_deps}

    def ancestors(v: str) -> Set[str]:
        found: Set[str] = set()
        for parent in direct[v]:
            found |= {parent} | ancestors(parent)
        return found

    return {
        v: [p for p in parents if not any(p in ancestors(q) for q in parents if q != p)]
        for v, parents in direct.items()
    }


def variant_layers(
    closures: Dict[str, Set[str]],
    parents: Dict[str, List[str]],
    repo_of: Dict[str, str],
) -> Dict[str, Set[str]]:
    """
    The repositories each variant needs that none of the variants it
    (transitively) extends already provide.
    """
    repos = {v: {repo_of[p] for p in closures[v] if p in repo_of} for v in closures}

    def inherited(v: str) -> Set[str]:
        found: Set[str] = set()
        for parent in parents[v]:
            found |= repos[parent] | inherited(parent)
        return found

    return {v: repos[v] - inherited(v) for v in closures}


def render_layer(
    distro: str,
    layer: str,
    parents: List[str],
    rosdistro_sha: str,
    variants_url: str,
    pinned: Dict[str, PinnedRepo],
    excluded: Dict[str, str],
) -> str:
    """Render one layer's vcs2l file (deterministic: sorted, no timestamps)."""
    if layer == ROSDISTRO_LAYER:
        what = [
            f"# Every repository in {distro}/distribution.yaml that none of the",
            "# variants needs, on top of the files it extends. Importing it imports",
            "# the whole distribution.",
        ]
        excluded_title = "Not included (no development branch to pin):"
    else:
        what = [f"# The repositories the {layer} variant needs on top of the files it extends."]
        excluded_title = f"Needed by {layer} but not included (no development branch to pin):"
    lines = [
        "# Generated by `bazel run //tools/dev:update_distros` -- do not edit by hand.",
        f"# distro: {distro}",
        f"# layer: {layer}" + (f" (extends {', '.join(parents)})" if parents else ""),
        f"# rosdistro: https://github.com/ros/rosdistro/blob/{rosdistro_sha}/{distro}/distribution.yaml",
        f"# variants: {variants_url}",
        "#",
        *what,
        "# Each version is the commit at the tip of the branch named in the",
        "# trailing comment (from the repository's distribution.yaml entry).",
        "#",
        "# Import with `vcs import --input <this file> <directory>`: vcs2l resolves",
        "# `extends` relative to the input file, so piping it in on stdin doesn't work.",
    ]
    if len(parents) == 1:
        lines.append(f"extends: {parents[0]}.repos")
    elif parents:
        lines.append("extends:")
        lines += [f"  - {parent}.repos" for parent in parents]
    lines += _repositories_lines(pinned)
    lines += _excluded_lines(excluded_title, excluded)
    return "\n".join(lines) + "\n"


class LayerError(Exception):
    """The layers can't be worked out; the message says why."""


def plan_layers(
    distribution: dict,
    pinned: Dict[str, PinnedRepo],
    excluded: Dict[str, str],
    jobs: int,
    fetch: Callable[[str], Set[str]] = fetch_package_xml,
) -> Tuple[Dict[str, List[str]], Dict[str, Set[str]], str]:
    """
    Work out which repositories go in which layer. Returns (parents of each
    layer, repositories each layer adds, URL of the ros2/variants tree read).

    A variant's packages are its metapackage's dependency closure. The
    metapackages' own package.xml files are read from ros2/variants at the
    commit the layers pin it to; every other package.xml comes from that
    package's release tag in rosdistro (the same release data the RCR's own
    bootstrap reads), since the development branches are only known as
    commits, not as file trees. All REP 149 dependency types count, test
    dependencies included, matching how the RCR computes its variants.

    The rosdistro layer extends desktop_full and adds every repository in
    distribution.yaml (pinned or excluded) that no variant needs.

    Raises LayerError if ros2/variants isn't pinned or any package.xml
    can't be read, rather than producing incomplete layers.
    """
    variants_pin = pinned.get(VARIANTS_REPO)
    if variants_pin is None:
        raise LayerError(f"{VARIANTS_REPO} is not pinned, so its package.xml files can't be read")

    repo_of, package_xml_url = released_packages(distribution)

    def variant_url(variant: str) -> str:
        return _github_raw_url(variants_pin.source.url, variants_pin.sha, f"{variant}/package.xml")

    errors: Dict[str, str] = {}

    def deps_of(package: str) -> Set[str]:
        url = package_xml_url.get(package)
        if url is None:
            return set()  # Not released: nothing to read, and nothing can need it.
        try:
            return fetch(url)
        except Exception as e:  # noqa: BLE001 -- any failure means incomplete layers
            errors[package] = f"{url}: {e}"
            return set()

    try:
        roots = {v: fetch(variant_url(v)) for v in VARIANTS}
    except Exception as e:  # noqa: BLE001
        raise LayerError(f"could not read the variant package.xml files ({e})") from e
    closures = dependency_closures(roots, set(repo_of) | set(VARIANTS), deps_of, jobs)
    if errors:
        raise LayerError("could not read package.xml for " + "; ".join(
            f"{name} ({errors[name]})" for name in sorted(errors)))

    parents = variant_parents(roots)
    layers = variant_layers(closures, parents, repo_of)
    in_variants = set().union(*layers.values())
    parents[ROSDISTRO_LAYER] = [VARIANTS[-1]]
    layers[ROSDISTRO_LAYER] = (set(pinned) | set(excluded)) - in_variants

    repo_url = variants_pin.source.url
    tree = f"{repo_url[:-len('.git')] if repo_url.endswith('.git') else repo_url}/tree/{variants_pin.sha}"
    return parents, layers, tree


def fetch_ros2_repos_urls(distro: str) -> Set[str]:
    """Normalized repository URLs from ros2/ros2's `<distro>/ros2.repos`."""
    url = ROS2_REPOS_URL.format(distro=distro)
    resp = requests.get(url, timeout=30)
    resp.raise_for_status()
    data = yaml.safe_load(resp.text)
    repos = (data or {}).get("repositories") or {}
    return {
        v["url"].rstrip("/").removesuffix(".git").lower()
        for v in repos.values()
        if isinstance(v, dict) and v.get("url")
    }


def generate_layers(
    distro: str,
    rosdistro_sha: str,
    distribution: dict,
    pinned: Dict[str, PinnedRepo],
    excluded: Dict[str, str],
    out_root: Path,
    jobs: int,
    fetch: Callable[[str], Set[str]] = fetch_package_xml,
    fetch_ci: Optional[Callable[[str], Set[str]]] = None,
) -> List[Tuple[Path, str]]:
    """
    Write every layer for a distro (see plan_layers) into
    distros/<distro>/repos/, and remove files earlier versions of this tool
    wrote directly in distros/<distro>/. Returns
    [(path, "wrote" | "unchanged" | "removed")]. Raises LayerError, having
    written nothing, if the layers can't be worked out.
    """
    parents, layers, variants_tree = plan_layers(distribution, pinned, excluded, jobs, fetch)
    all_layers = list(VARIANTS)
    ci_names: List[str] = []
    if fetch_ci is not None:
        ci_urls = fetch_ci(distro)
        if ci_urls:
            def _norm(u: str) -> str:
                return u.rstrip("/").removesuffix(".git").lower()
            ci_names = sorted(
                name for name, p in pinned.items()
                if _norm(p.source.url) in ci_urls and name not in CI_SKIP_REPOS
            )
            # Ancestors of CI_BASE_VARIANT + itself
            def _closure(v: str) -> Set[str]:
                s = set(layers[v])
                for par in parents.get(v, []):
                    s |= _closure(par)
                return s
            ci_extra = set(ci_names) - _closure(CI_BASE_VARIANT)
            parents[CI_LAYER] = [CI_BASE_VARIANT]
            layers[CI_LAYER] = ci_extra
            layers[ROSDISTRO_LAYER] -= ci_extra
            parents[ROSDISTRO_LAYER] = [VARIANTS[-1], CI_LAYER]
            all_layers.append(CI_LAYER)
    all_layers.append(ROSDISTRO_LAYER)
    results = []
    for layer in all_layers:
        repos = layers[layer]
        text = render_layer(
            distro, layer, parents[layer], rosdistro_sha, variants_tree,
            {name: pinned[name] for name in repos if name in pinned},
            {name: excluded.get(name, "not pinned") for name in repos if name not in pinned},
        )
        path = out_root / distro / REPOS_DIR / f"{layer}.repos"
        results.append((path, "wrote" if write_if_changed(path, text) else "unchanged"))
    if ci_names:
        ci_txt = (
            "# Generated by `bazel run //tools/dev:update_distros` -- do not edit by hand.\n"
            f"# Repositories tested by `--config={CI_LAYER}` (matching ros2/ros2's {distro}/ros2.repos).\n"
            "# Pinless: URLs and SHAs live in the layered .repos files.\n"
            + "\n".join(ci_names) + "\n"
        )
        ci_txt_path = out_root / distro / REPOS_DIR / f"{CI_LAYER}.txt"
        results.append((ci_txt_path, "wrote" if write_if_changed(ci_txt_path, ci_txt) else "unchanged"))
    for name in (LEGACY_REPOS_FILE, *(f"{layer}.repos" for layer in VARIANTS + (ROSDISTRO_LAYER,))):
        legacy = out_root / distro / name
        if legacy.exists():
            legacy.unlink()
            results.append((legacy, "removed"))
    return results


def generate(
    distro: str, rosdistro_sha: str, out_root: Path, jobs: int, only: Optional[Set[str]] = None,
) -> Tuple[List[Tuple[Path, str]], Dict[str, str]]:
    distribution = rosdistro_lib.fetch_distribution_yaml_at_ref(distro, rosdistro_sha)
    sources, skipped = select_sources(distribution)
    if only:
        unknown = sorted(set(only) - set(sources) - set(skipped))
        if unknown:
            raise ValueError(f"not in {distro}/distribution.yaml: {', '.join(unknown)}")
    previous = {**load_previous_pins(out_root / distro), **load_previous_pins(out_root / distro / REPOS_DIR)}
    pinned, failed = pin_sources(sources, previous, jobs=jobs, only=set(only) if only else None)
    stale = {n: "stale" for n, p in pinned.items() if p.stale}
    problems = {**failed, **stale}
    try:
        results = generate_layers(
            distro, rosdistro_sha, distribution, pinned, {**skipped, **failed}, out_root, jobs,
            fetch_ci=fetch_ros2_repos_urls)
    except LayerError as e:
        return [], {**problems, "(all layers)": f"not updated: {e}"}
    return results, problems


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--distro", action="append", help="Distribution to generate (repeatable). "
                        f"Default: {', '.join(DEFAULT_DISTROS)}.")
    parser.add_argument("--rosdistro-ref", default="master", help="ros/rosdistro branch, tag or SHA to read.")
    parser.add_argument("--output-root", type=Path, help="Default: <repo>/distros.")
    parser.add_argument("--jobs", type=int, default=32, help="Parallel git ls-remote calls.")
    parser.add_argument("--repo", action="append",
                        help="Only re-pin this repository (repeatable); every other pin stays as it is. "
                             "Which layer a repository belongs to is still recomputed.")
    args = parser.parse_args()

    workspace = Path(os.environ.get("BUILD_WORKSPACE_DIRECTORY", ".")).resolve()
    out_root = (args.output_root or workspace / "distros").resolve()
    try:
        rosdistro_sha = resolve_ref(ROSDISTRO_URL, args.rosdistro_ref)
    except (subprocess.SubprocessError, LookupError) as e:
        sys.exit(f"error: could not resolve ros/rosdistro {args.rosdistro_ref}: {e}")

    for distro in args.distro or DEFAULT_DISTROS:
        try:
            results, problems = generate(distro, rosdistro_sha, out_root, args.jobs, args.repo)
        except ValueError as e:
            sys.exit(f"error: {e}")
        for path, action in results:
            print(f"{distro}: {action} {path}")
        for name in sorted(problems):
            print(f"  warning: {name}: {problems[name]}", file=sys.stderr)


if __name__ == "__main__":
    main()
