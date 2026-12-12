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
Turn the pin and recipe changes in distros/ into reviewable commits: one per
upstream repository, each holding that repository's .repos pin change and its
recipe change together, with a message that links the two.

    bazel run //tools/dev:propose_change -- --distro lyrical            # describe every change
    bazel run //tools/dev:propose_change -- --distro lyrical --repo rclcpp --commit
    bazel run //tools/dev:propose_change -- --distro lyrical --pr-body /tmp/pr.md

It compares the working tree of distros/<distro>/ with --base (default
origin/main):

- a repository's pin is its entry in rosdistro.repos or bazel.repos; a moved
  pin links to the upstream compare view (old..new);
- a repository's recipe is distros/<distro>/recipes/<repo>/; the message lists
  the overlay files and patches added, changed and removed.

--commit makes one signed-off commit per repository (the layered .repos files
plus the recipe), in a stable order. Nothing is pushed: open the pull request
from the commits, with --pr-body as its description.
"""

import argparse
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import yaml

from tools.dev import recipes_lib as rl


@dataclass
class RepoChange:
    name: str
    url: str = ""
    old_pin: str = ""
    new_pin: str = ""
    overlay: Dict[str, List[str]] = field(default_factory=dict)  # added/modified/deleted -> paths
    patches: Dict[str, List[str]] = field(default_factory=dict)

    @property
    def pin_moved(self) -> bool:
        return bool(self.old_pin) and bool(self.new_pin) and self.old_pin != self.new_pin

    @property
    def recipe_changed(self) -> bool:
        return any(self.overlay.values()) or any(self.patches.values())


def compare_url(url: str, old: str, new: str) -> str:
    """A browsable link to the upstream changes between two pins, where the host has one."""
    m = re.match(r"https://(github\.com|gitlab\.com)/(.+?)(\.git)?/?$", url)
    if not m:
        return ""
    host, path = m.group(1), m.group(2)
    if host == "github.com":
        return f"https://github.com/{path}/compare/{old}...{new}"
    return f"https://gitlab.com/{path}/-/compare/{old}...{new}"


def pins_from_text(texts: Dict[str, str]) -> Dict[str, dict]:
    """repo -> {url, version} from layered .repos file contents (name -> text), later files winning."""
    pins: Dict[str, dict] = {}
    for _, text in sorted(texts.items()):
        data = yaml.safe_load(text) or {}
        pins.update(data.get("repositories") or {})
    return pins


_STATUS = {"A": "added", "M": "modified", "D": "deleted"}


def classify_recipe_changes(name_status: str, recipes_prefix: str) -> Dict[str, Dict[str, Dict[str, List[str]]]]:
    """
    repo -> {"overlay"|"patches" -> {added|modified|deleted -> [paths]}}, from
    `git diff --name-status` lines under <recipes_prefix>/<repo>/.
    """
    out: Dict[str, Dict[str, Dict[str, List[str]]]] = {}
    for line in name_status.splitlines():
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        status, path = parts[0][0], parts[-1]
        if not path.startswith(recipes_prefix + "/") or status not in _STATUS:
            continue
        rest = path[len(recipes_prefix) + 1:].split("/", 2)
        if len(rest) < 3 or rest[1] not in (rl.OVERLAY_DIR, rl.PATCHES_DIR):
            continue
        repo, kind, rel = rest
        out.setdefault(repo, {}).setdefault(kind, {}).setdefault(_STATUS[status], []).append(rel)
    return out


def collect_changes(base_pins: Dict[str, dict], new_pins: Dict[str, dict],
                    recipes: Dict[str, Dict[str, Dict[str, List[str]]]]) -> List[RepoChange]:
    changes: List[RepoChange] = []
    for name in sorted(set(new_pins) | set(recipes)):
        old = base_pins.get(name, {})
        new = new_pins.get(name, {})
        c = RepoChange(
            name=name,
            url=new.get("url") or old.get("url", ""),
            old_pin=str(old.get("version", "")),
            new_pin=str(new.get("version", "")),
            overlay=recipes.get(name, {}).get(rl.OVERLAY_DIR, {}),
            patches=recipes.get(name, {}).get(rl.PATCHES_DIR, {}),
        )
        if c.pin_moved or c.recipe_changed or (new and not old):
            changes.append(c)
    return changes


def commit_message(distro: str, c: RepoChange) -> str:
    if c.pin_moved and c.recipe_changed:
        subject = f"{distro}/{c.name}: move to {c.new_pin[:12]} and update its recipe"
    elif c.pin_moved:
        subject = f"{distro}/{c.name}: move to {c.new_pin[:12]}"
    elif not c.old_pin and c.new_pin:
        subject = f"{distro}/{c.name}: add at {c.new_pin[:12]}"
    else:
        subject = f"{distro}/{c.name}: update its recipe"
    lines = [subject, ""]
    if c.pin_moved:
        lines.append(f"Pin: {c.old_pin[:12]} -> {c.new_pin[:12]}")
        link = compare_url(c.url, c.old_pin, c.new_pin)
        if link:
            lines.append(f"Upstream changes: {link}")
    elif c.new_pin:
        lines.append(f"Pin: {c.new_pin[:12]} (unchanged)" if c.old_pin else f"Pin: {c.new_pin[:12]} ({c.url})")
    for kind, title in ((c.patches, "Patches"), (c.overlay, "Overlay files")):
        if not any(kind.values()):
            continue
        lines += ["", f"{title}:"]
        for action in ("added", "modified", "deleted"):
            for path in sorted(kind.get(action, [])):
                lines.append(f"  {action}: {path}")
    if c.pin_moved and any(c.patches.get("deleted", [])):
        lines += ["", "Removed patches whose fix is upstream at the new pin (see the upstream changes above)."]
    return "\n".join(lines) + "\n"


def pr_body(distro: str, changes: List[RepoChange]) -> str:
    out = [f"## {distro}: pin and recipe changes", ""]
    out += ["| Repository | Pin | Recipe |", "|---|---|---|"]
    for c in changes:
        if c.pin_moved:
            link = compare_url(c.url, c.old_pin, c.new_pin)
            pin = f"[{c.old_pin[:7]}…{c.new_pin[:7]}]({link})" if link else f"{c.old_pin[:7]}…{c.new_pin[:7]}"
        else:
            pin = c.new_pin[:7] or "—"
        counts = []
        for kind, label in ((c.patches, "patches"), (c.overlay, "overlay files")):
            parts = [f"{len(kind[a])} {a}" for a in ("added", "modified", "deleted") if kind.get(a)]
            if parts:
                counts.append(f"{label}: " + ", ".join(parts))
        out.append(f"| `{c.name}` | {pin} | {'; '.join(counts) or 'unchanged'} |")
    out += [
        "",
        "Each commit moves one repository's pin together with the recipe saved against it, so every",
        "recipe applies cleanly to its pin (`bazel run //tools/dev:check_recipes`).",
    ]
    return "\n".join(out) + "\n"


def repo_entry(text: str, name: str) -> Optional[Tuple[int, int]]:
    """Line slice (start, end) of `name`'s entry under `repositories:` in a .repos file."""
    lines = text.splitlines(keepends=True)
    header = f"  {name}:"
    for i, line in enumerate(lines):
        if line.rstrip("\r\n") == header:
            j = i + 1
            while j < len(lines) and (lines[j].startswith("    ") or not lines[j].strip()):
                j += 1
            return (i, j)
    return None


def apply_entry(old_text: str, new_text: str, name: str) -> Optional[str]:
    """Return `old_text` with only `name`'s entry replaced by its entry in `new_text`."""
    old_span = repo_entry(old_text, name)
    new_span = repo_entry(new_text, name)
    if old_span is None or new_span is None:
        return None
    old_lines = old_text.splitlines(keepends=True)
    new_lines = new_text.splitlines(keepends=True)
    return "".join(old_lines[:old_span[0]] + new_lines[new_span[0]:new_span[1]] + old_lines[old_span[1]:])


def _git(repo_root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo_root), *args], check=True, capture_output=True, text=True).stdout


def _repos_texts_at(repo_root: Path, distro: str, ref: Optional[str]) -> Dict[str, str]:
    repos_dir = Path("distros") / distro / "repos"
    texts: Dict[str, str] = {}
    names = [f"{rl.ALL_REPOS_LAYER}.repos", rl.BAZEL_REPOS_FILE]
    for name in names:
        path = repos_dir / name
        if ref is None:
            full = repo_root / path
            if full.exists():
                texts[name] = _flatten(full)
        else:
            try:
                texts[name] = _git(repo_root, "show", f"{ref}:{path}")
            except subprocess.CalledProcessError:
                continue
    return texts


def _flatten(path: Path) -> str:
    """A layered file's full contents (following extends) as one repositories document."""
    return yaml.safe_dump({"repositories": rl.read_layer(path)})


def _base_pins(repo_root: Path, distro: str, base: str) -> Dict[str, dict]:
    """Pins at --base, following extends in a temporary checkout of the repos directory."""
    import tempfile
    repos_dir = f"distros/{distro}/repos"
    try:
        listing = _git(repo_root, "ls-tree", "--name-only", f"{base}:{repos_dir}").split()
    except subprocess.CalledProcessError:
        return {}
    with tempfile.TemporaryDirectory() as tmp:
        for name in listing:
            Path(tmp, name).write_text(_git(repo_root, "show", f"{base}:{repos_dir}/{name}"))
        pins: Dict[str, dict] = {}
        for name in (f"{rl.ALL_REPOS_LAYER}.repos", rl.BAZEL_REPOS_FILE):
            if Path(tmp, name).exists():
                pins.update(rl.read_layer(Path(tmp, name)))
        return pins


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--distro", required=True)
    parser.add_argument("--repo", action="append", default=[], help="Only these repositories (default: every changed one)")
    parser.add_argument("--base", default="origin/main", help="The ref to compare distros/ with")
    parser.add_argument("--commit", action="store_true", help="Make one signed-off commit per repository")
    parser.add_argument("--pr-body", type=Path, help="Write a pull request description here")
    args = parser.parse_args()

    repo_root = Path(os.environ.get("BUILD_WORKSPACE_DIRECTORY", ".")).resolve()
    distro_dir = repo_root / "distros" / args.distro
    if not distro_dir.is_dir():
        parser.error(f"no distribution {args.distro} in {repo_root / 'distros'}")
    recipes_prefix = f"distros/{args.distro}/recipes"
    name_status = _git(repo_root, "diff", "--name-status", "--no-renames", args.base, "--", recipes_prefix)
    name_status += "".join(f"A\t{p}\n" for p in _git(
        repo_root, "ls-files", "--others", "--exclude-standard", "--", recipes_prefix).splitlines())
    changes = collect_changes(
        _base_pins(repo_root, args.distro, args.base),
        rl.distro_pins(distro_dir),
        classify_recipe_changes(name_status, recipes_prefix),
    )
    if args.repo:
        changes = [c for c in changes if c.name in set(args.repo)]
    if not changes:
        print(f"No pin or recipe changes in distros/{args.distro} relative to {args.base}.")
        return
    for c in changes:
        print(commit_message(args.distro, c))
    if args.pr_body:
        args.pr_body.write_text(pr_body(args.distro, changes))
        print(f"Wrote {args.pr_body}")
    if args.commit:
        repos_glob = f"distros/{args.distro}/repos"
        for i, c in enumerate(changes):
            paths = [f"{recipes_prefix}/{c.name}"]
            if c.pin_moved or (c.new_pin and not c.old_pin):
                paths.append(repos_glob)  # the layered files move together; the first commit carries them
            existing = [p for p in paths if (repo_root / p).exists() or _git(repo_root, "ls-files", "--", p)]
            subprocess.run(["git", "-C", str(repo_root), "add", "-A", "--", *existing], check=True)
            if not _git(repo_root, "diff", "--cached", "--name-only"):
                continue
            subprocess.run(["git", "-C", str(repo_root), "commit", "-s", "-q", "-F", "-"],
                           input=commit_message(args.distro, c), text=True, check=True)
            print(f"Committed {c.name}")


if __name__ == "__main__":
    sys.exit(main())

