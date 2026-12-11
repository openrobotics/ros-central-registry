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
Check that every recipe in distros/<distro>/recipes/ still matches its pin.

    bazel run //tools/dev:check_recipes -- --distro lyrical           # PINs only
    bazel run //tools/dev:check_recipes -- --distro lyrical --apply   # and every patch applies

Fails if a recipe's PIN differs from its repository's pin in
distros/<distro>/repos/ (a pin moved without the recipe being saved against
it), if a recipe names a repository the distribution doesn't have, or, with
--apply, if the recipe doesn't apply cleanly to its pin. --apply fetches only
the pinned commit of each repository into a scratch clone.
"""

import argparse
import json
import os
import sys
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Dict, List, Optional

from tools.dev import recipes_lib as rl


@dataclass
class CheckResult:
    repo: str
    ok: bool
    detail: str = ""


def check_pin(name: str, recipe_dir: Path, pins: Dict[str, dict]) -> Optional[str]:
    """Why a recipe's PIN is wrong, or None."""
    if name not in pins:
        return "repository is not in the distribution's repos files"
    pin = rl.read_pin(recipe_dir)
    want = str(pins[name]["version"])
    if pin is None:
        return "recipe has no PIN file"
    if pin != want:
        return f"PIN {pin[:12]} differs from the repos pin {want[:12]}; save the recipe against the new pin"
    return None


def check_applies(name: str, recipe_dir: Path, url: str, pin: str, scratch: Path) -> Optional[str]:
    """Why the recipe doesn't apply to `pin`, or None. Fetches only that commit."""
    repo = scratch / name
    repo.mkdir(parents=True)
    rl.git(repo, "init", "--quiet")
    rl.git(repo, "remote", "add", "origin", url)
    rl.git(repo, "fetch", "--quiet", "--depth", "1", "origin", pin)
    result = rl.apply_recipe(repo, recipe_dir, pin, "check")
    if result.failed:
        return f"{result.failed} does not apply: {result.detail.splitlines()[0] if result.detail else ''}"
    return None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--distro", required=True)
    parser.add_argument("--repo", action="append", help="Only check these repositories (repeatable).")
    parser.add_argument("--apply", action="store_true", help="Also check that every recipe applies to its pin.")
    parser.add_argument("--report", type=Path, help="Write a JSON report here.")
    args = parser.parse_args()

    repo_root = Path(os.environ.get("BUILD_WORKSPACE_DIRECTORY", ".")).resolve()
    distro_dir = repo_root / "distros" / args.distro
    pins = rl.distro_pins(distro_dir)
    recipes = distro_dir / "recipes"
    names = args.repo or sorted(p.name for p in recipes.iterdir() if p.is_dir()) if recipes.exists() else []
    results: List[CheckResult] = []
    with tempfile.TemporaryDirectory() as scratch:
        for name in names:
            recipe_dir = recipes / name
            problem = check_pin(name, recipe_dir, pins)
            if problem is None and args.apply:
                try:
                    problem = check_applies(name, recipe_dir, pins[name]["url"], str(pins[name]["version"]),
                                            Path(scratch))
                except rl.RecipeError as e:
                    problem = str(e)
            results.append(CheckResult(name, problem is None, problem or ""))
    bad = [r for r in results if not r.ok]
    for r in bad:
        print(f"  {r.repo}: {r.detail}", file=sys.stderr)
    print(f"{len(results) - len(bad)} of {len(results)} recipes OK")
    if args.report:
        args.report.write_text(json.dumps([asdict(r) for r in results], indent=2) + "\n")
    if bad:
        sys.exit(1)


if __name__ == "__main__":
    main()
