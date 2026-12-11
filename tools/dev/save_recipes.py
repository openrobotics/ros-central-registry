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
Roll the Bazel changes in a dev workspace's clones back into their recipes
(distros/<distro>/recipes/<repo>/), so they can be committed together with
the .repos pins they were made against.

    bazel run //tools/dev:save_recipes -- --distro lyrical [--repo rclcpp ...]

For each clone:

- overlay/ becomes every file in the working tree that doesn't exist at the
  pin, as it is now (uncommitted edits included);
- patches/ becomes `git format-patch` of the commits after the overlay commit,
  limited to files that exist at the pin;
- PIN becomes the repository's pin in distros/<distro>/repos/.

Uncommitted changes to upstream files are refused unless --message is given,
in which case they are committed with that message first. A clone whose
branch isn't based on its pin (for example, after a pin update without
setup_workspace --rebase) is refused too.
"""

import argparse
import json
import os
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Dict, List, Optional

from tools.dev import recipes_lib as rl
from tools.dev.setup_workspace import DEFAULT_WORKSPACE, SRC_DIR


@dataclass
class SaveReport:
    name: str
    action: str           # saved, unchanged, skipped, failed
    detail: str = ""
    overlay_files: int = 0
    patches: int = 0


def save_one(repo_dir: Path, recipe_dir: Path, pin: str, message: Optional[str]) -> SaveReport:
    name = repo_dir.name
    op = rl.operation_in_progress(repo_dir)
    if op:
        return SaveReport(name, "failed", f"{op} in progress; finish it first")
    if not rl.has_commit(repo_dir, pin) or rl.git(
            repo_dir, "merge-base", "--is-ancestor", pin, "HEAD", check=False).returncode != 0:
        return SaveReport(name, "failed", f"HEAD is not based on the pin {pin[:12]}; "
                                          "run setup_workspace --rebase first")
    pending = rl.uncommitted_upstream_changes(repo_dir, pin)
    if pending:
        if not message:
            return SaveReport(name, "failed", "uncommitted changes to upstream files (" + ", ".join(pending[:5])
                              + ("..." if len(pending) > 5 else "") + "); commit them or pass --message")
        rl.commit_upstream_changes(repo_dir, pin, message)
    # Format new Bazel files in the clone first, so the clone and its recipe match.
    new_files = rl.working_files(repo_dir) - rl.files_at(repo_dir, pin)
    rl.format_bazel_files([repo_dir / p for p in sorted(new_files) if rl.is_bazel_file(p)])
    saved = rl.recipe_from_clone(repo_dir, pin)
    if not saved.overlay and not saved.patches and not recipe_dir.exists():
        return SaveReport(name, "skipped", "no Bazel files or patches")
    changed = rl.write_recipe(recipe_dir, saved)
    rl.write_state(repo_dir, pin, recipe_dir)
    return SaveReport(name, "saved" if changed else "unchanged",
                      overlay_files=len(saved.overlay), patches=len(saved.patches))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--distro", required=True)
    parser.add_argument("--workspace", default=DEFAULT_WORKSPACE)
    parser.add_argument("--repo", action="append", help="Only save these repositories (repeatable).")
    parser.add_argument("--message", help="Commit uncommitted upstream changes with this message first.")
    parser.add_argument("--report", type=Path, help="Write a JSON report here.")
    args = parser.parse_args()

    repo_root = Path(os.environ.get("BUILD_WORKSPACE_DIRECTORY", ".")).resolve()
    distro_dir = repo_root / "distros" / args.distro
    pins: Dict[str, dict] = rl.distro_pins(distro_dir)
    src = (repo_root / args.workspace / SRC_DIR).resolve()
    names = args.repo or sorted(p.name for p in src.iterdir() if (p / ".git").exists())
    reports: List[SaveReport] = []
    for name in names:
        if name not in pins:
            reports.append(SaveReport(name, "failed", f"not in {args.distro}'s repos files"))
            continue
        try:
            reports.append(save_one(src / name, distro_dir / "recipes" / name,
                                    str(pins[name]["version"]), args.message))
        except rl.RecipeError as e:
            reports.append(SaveReport(name, "failed", str(e)))
    for r in reports:
        if r.action != "unchanged" or args.repo:
            print(f"  {r.name}: {r.action}" + (f" -- {r.detail}" if r.detail else "")
                  + (f" ({r.overlay_files} overlay files, {r.patches} patches)" if r.action == "saved" else ""))
    if args.report:
        args.report.write_text(json.dumps([asdict(r) for r in reports], indent=2) + "\n")
    failed = [r.name for r in reports if r.action == "failed"]
    if failed:
        sys.exit(f"{len(failed)} repositories not saved: {', '.join(failed)}")


if __name__ == "__main__":
    main()
