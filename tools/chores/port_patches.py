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
Port the patches that bootstrap_release --drop-failing-patches dropped from
a distro's first version, with a 3-way merge into the vendored new source.

usage: bazel run //tools/chores:port_patches -- --distro jazzy \
           [--resolve PATH[:BLOCK]=MODE ...] [--source PACKAGE=VERSION ...] \
           PACKAGE [PACKAGE ...]

Vendor the packages first with //tools/ci:vendor_modules, and record the
result with //tools/ci:create_patch. A package's dropped patches are the
ones its source version (distro_port_lib.source_version) has and its new
version lacks. For each, git merge-file merges into the vendored file, with
the file in the source version's tree (upstream archive plus overlay) as the
base and that file with the patch applied as theirs. Then each conflict
block is resolved with a mode:

  ours    keeps the vendored side;
  theirs  keeps the patched side;
  graft   keeps ours plus the lines theirs added before or after the base
          text, or, when ours is empty, only the #include lines theirs
          added. It fails on a block that fits neither case.

--resolve sets the mode of one block (PATH:BLOCK, counted from 0) or of
every block of a file (PATH). PATH is relative to workspace/vendor, as in
rclcpp+/src/rclcpp/time_source.cpp. Other blocks get graft. The run fails
when a block stays unresolved, which leaves its markers in the file, or when
a --resolve names a file without conflicts.

--source PACKAGE=VERSION makes VERSION the source version of PACKAGE, in
place of the one bootstrap_release copied from. Use it when that copy is not
the one to port, as in a distro bootstrapped while bootstrap_release compared
upstream versions as text and picked 6.7.1 over 6.10.1. Give port_overlays
--source the same value.
"""

import argparse
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Union

from tools.chores import distro_port_lib

MODES = ("ours", "theirs", "graft")
BLOCK = re.compile(
    r"^<<<<<<< [^\n]*\n(?P<ours>.*?)^\|\|\|\|\|\|\| [^\n]*\n(?P<base>.*?)^=======\n(?P<theirs>.*?)^>>>>>>> [^\n]*\n",
    re.DOTALL | re.MULTILINE,
)


def target_path(patch_text: str) -> str:
    """Returns the file a single-file patch changes, from its "+++ b/" header."""
    match = re.search(r"(?m)^\+\+\+ b/(\S+)", patch_text)
    if match is None:
        raise ValueError("no '+++ b/' header")
    return match.group(1)


def parse_resolve(spec: str) -> Tuple[str, Optional[int], str]:
    """Parses PATH[:BLOCK]=MODE into (PATH, BLOCK or None, MODE)."""
    target, equals, mode = spec.rpartition("=")
    if not equals or mode not in MODES:
        raise ValueError(f"{spec}: expected PATH[:BLOCK]=MODE with MODE one of {', '.join(MODES)}")
    path, colon, block = target.rpartition(":")
    if colon and block.isdigit():
        return path, int(block), mode
    return target, None, mode


@dataclass(frozen=True)
class Conflict:
    """One conflict block of git merge-file --diff3: each side's text, and the block as merge-file wrote it."""

    ours: str
    base: str
    theirs: str
    merged: str


def parse_merged(text: str) -> List[Union[str, Conflict]]:
    """Splits git merge-file --diff3 output into the merged text between conflicts and the conflicts, in order."""
    pieces: List[Union[str, Conflict]] = []
    last = 0
    for match in BLOCK.finditer(text):
        pieces += [text[last : match.start()], Conflict(match["ours"], match["base"], match["theirs"], match.group(0))]
        last = match.end()
    return [*pieces, text[last:]]


def resolve_block(conflict: Conflict, mode: str) -> Optional[str]:
    """Returns the resolved text of one conflict block, or None when graft does not fit it."""
    ours, base, theirs = conflict.ours, conflict.base, conflict.theirs
    if mode == "ours":
        return ours
    if mode == "theirs":
        return theirs
    if not ours:
        base_lines = set(base.splitlines(keepends=True))
        return "".join(
            line for line in theirs.splitlines(keepends=True) if line.startswith("#include") and line not in base_lines
        )
    if base and theirs.startswith(base):
        return ours + theirs[len(base):]
    if base and theirs.endswith(base):
        return theirs[: -len(base)] + ours
    return None


def resolve_text(text: str, modes: Dict[Optional[int], str]) -> Tuple[str, List[int]]:
    """
    Resolves the conflict blocks in text. modes maps a block index, or None
    for every block, to a mode; the rest get graft. Returns the new text and
    the indexes of the blocks left unresolved. Raises ValueError when modes
    names a block the text lacks.
    """
    pieces = parse_merged(text)
    conflicts = [piece for piece in pieces if isinstance(piece, Conflict)]
    numbered = [index for index in modes if index is not None]
    if numbered and max(numbered) >= len(conflicts):
        raise ValueError(f"block {max(numbered)} requested, but there are {len(conflicts)}")
    resolved = [resolve_block(c, modes.get(index, modes.get(None, "graft"))) for index, c in enumerate(conflicts)]
    unresolved = [index for index, resolution in enumerate(resolved) if resolution is None]
    texts = iter(c.merged if resolution is None else resolution for c, resolution in zip(conflicts, resolved))
    return "".join(piece if isinstance(piece, str) else next(texts) for piece in pieces), unresolved


def extract_tree(repo_root: Path, package: str, version: str, destination: Path) -> Path:
    """Extracts a module version's upstream archive with its overlay on top; returns the source root."""
    archive, strip_prefix = distro_port_lib.module_archive(repo_root, package, version)
    with tarfile.open(archive, "r:*") as tar:
        tar.extractall(destination, filter="data")
    root = destination / strip_prefix
    overlay = repo_root / "modules" / package / version / "overlay"
    if overlay.exists():
        shutil.copytree(overlay, root, dirs_exist_ok=True)
    return root


def merge_patch(base_root: Path, patch: Path, vendored: Path, scratch: Path, labels: List[str]) -> Tuple[str, str]:
    """Merges one patch into the vendored tree; returns the patched file and an outcome word with any detail."""
    rel = target_path(patch.read_text())
    ours = vendored / rel
    if not ours.exists():
        return rel, "skipped: not in the vendored package"
    if not (base_root / rel).exists():
        return rel, "skipped: not in the source version's tree"
    theirs = scratch / rel
    theirs.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(base_root / rel, theirs)
    applied = subprocess.run(
        ["patch", "-p1", "--batch", "--no-backup-if-mismatch", "-i", str(patch.resolve())],
        cwd=scratch, capture_output=True, text=True,
    )
    if applied.returncode != 0:
        return rel, "failed: the patch does not apply to the source version's tree"
    merged = subprocess.run(
        ["git", "merge-file", "--diff3", *[arg for label in labels for arg in ("-L", label)],
         str(ours), str(base_root / rel), str(theirs)],
        capture_output=True, text=True,
    )
    if merged.returncode < 0 or merged.returncode > 127:
        return rel, f"failed: git merge-file: {merged.stderr.strip()}"
    return rel, "conflict" if merged.returncode else "clean"


def dropped_patches(package_dir: Path, target: str, source: str) -> List[Path]:
    """Returns the patches of the source version whose names the target version lacks, sorted."""
    kept = {path.name for path in (package_dir / target / "patches").glob("*.patch")}
    return sorted(path for path in (package_dir / source / "patches").glob("*.patch") if path.name not in kept)


def port_package(
    repo_root: Path, package: str, distro: str, source: Optional[str] = None
) -> List[Tuple[str, str, str]]:
    """
    Merges a package's dropped patches into its vendored tree; returns (patch, file, outcome) per patch. A given
    source replaces the one bootstrap_release copied from.
    """
    package_dir = repo_root / "modules" / package
    target = distro_port_lib.target_version(package_dir, distro)
    source = source or distro_port_lib.source_version(package_dir, distro)
    if source is None:
        return []
    if not (package_dir / source).is_dir():
        raise LookupError(f"{package_dir / source} does not exist")
    dropped = dropped_patches(package_dir, target, source)
    vendored = repo_root / "workspace" / "vendor" / f"{package}+"
    results = []
    with tempfile.TemporaryDirectory() as tmp:
        base_root = extract_tree(repo_root, package, source, Path(tmp) / "base")
        for patch in dropped:
            scratch = Path(tmp) / "theirs" / patch.stem
            rel, outcome = merge_patch(base_root, patch, vendored, scratch, [target, f"{source} base", f"{source} patched"])
            results.append((patch.name, rel, outcome))
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--distro", required=True, help="The distro whose first versions to port, e.g. jazzy.")
    parser.add_argument("--resolve", action="append", default=[], metavar="PATH[:BLOCK]=MODE")
    parser.add_argument(
        "--source",
        action="append",
        default=[],
        metavar="PACKAGE=VERSION",
        help="Use VERSION as PACKAGE's source version instead of the one bootstrap_release copied from. Repeatable.",
    )
    parser.add_argument("packages", nargs="+")
    args = parser.parse_args()

    repo_root = Path(os.environ.get("BUILD_WORKSPACE_DIRECTORY", ".")).resolve()
    vendor = repo_root / "workspace" / "vendor"
    try:
        specs = [parse_resolve(spec) for spec in args.resolve]
        sources = distro_port_lib.parse_sources(args.source)
    except ValueError as error:
        parser.error(str(error))
    modes: Dict[str, Dict[Optional[int], str]] = {}
    for path, block, mode in specs:
        modes.setdefault(path, {})[block] = mode

    failed = False
    conflicted = []
    for package in args.packages:
        for patch, rel, outcome in port_package(repo_root, package, args.distro, sources.get(package)):
            print(f"{package}: {patch}: {outcome}")
            failed |= outcome.startswith("failed")
            if outcome == "conflict":
                conflicted.append(f"{package}+/{rel}")

    for path in conflicted:
        try:
            text, unresolved = resolve_text((vendor / path).read_text(), modes.get(path, {}))
        except ValueError as error:
            print(f"{path}: {error}")
            failed = True
            continue
        (vendor / path).write_text(text)
        if unresolved:
            print(f"{path}: blocks {unresolved} left unresolved")
            failed = True
    for path in sorted(set(modes) - set(conflicted)):
        print(f"{path}: --resolve names a file without conflicts")
        failed = True
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
