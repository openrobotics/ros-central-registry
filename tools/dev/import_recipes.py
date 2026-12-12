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
Seed recipes from the RCR modules in ./modules: for each package in a dev
workspace's clones, take the latest version of its module, repackage it
relative to the repository root, and save it as the repository's recipe.

    bazel run //tools/dev:setup_workspace -- --distro lyrical --variant ros_core
    bazel run //tools/dev:import_recipes -- --distro lyrical [--repo rclcpp ...]
    bazel run //tools/dev:setup_workspace -- --distro lyrical --variant ros_core

Per package (at <path> in its repository):

- overlay/** and MODULE.bazel are copied to <path>/, with every
  `@rosdistro//cc:X` label relabelled to the rosdep proxy that owns X
  (distros/rosdep/keys.yaml) and a bazel_dep on each proxy used added to
  MODULE.bazel. Files that don't exist upstream go in the overlay commit; an
  overlay file that replaces an upstream file becomes its own commit, so it
  ends up as a patch.
- patches/* are applied under <path>/ in source.json order, one commit each.
  A patch that doesn't apply to the pinned upstream commit is skipped and
  reported, for a developer to port by hand.

Then the clone is saved as the recipe (as //tools/dev:save_recipes would).
Only clones with no recipe yet are imported unless --force is given.
"""

import argparse
import json
import os
import re
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Set, Tuple

from tools.dev import generate_rosdep as gr
from tools.dev import recipes_lib as rl
from tools.dev.setup_workspace import DEFAULT_WORKSPACE, SRC_DIR

_ROSDISTRO_CC = re.compile(r'"@rosdistro//cc:([^"]+)"')
_BAZEL_DEP_LINE = re.compile(r'(?m)^bazel_dep\(name = "([^"]+)"')


@dataclass
class PackageImport:
    package: str
    path: str
    version: str = ""
    overlay_files: int = 0
    replaced_upstream: List[str] = field(default_factory=list)
    patches_applied: List[str] = field(default_factory=list)
    patches_failed: List[str] = field(default_factory=list)
    unowned_targets: List[str] = field(default_factory=list)
    proxies: List[str] = field(default_factory=list)


@dataclass
class RepoImport:
    name: str
    action: str = ""      # imported, skipped, failed
    detail: str = ""
    packages: List[PackageImport] = field(default_factory=list)


def relabel(text: str, owner: Dict[str, str]) -> Tuple[str, Set[str], Set[str]]:
    """
    Relabel `@rosdistro//cc:X` to `@rosdep-<key>//:X`. Returns the new text,
    the proxies used and the targets with no owner (left as they are).
    """
    used: Set[str] = set()
    unowned: Set[str] = set()

    def sub(m: re.Match) -> str:
        target = m.group(1)
        if target.endswith(".bzl"):
            return m.group(0)  # rules stay in rosdistro
        key = owner.get(target)
        if key is None:
            unowned.add(target)
            return m.group(0)
        used.add(gr.proxy_name(key))
        return f'"@{gr.proxy_name(key)}//:{target}"'

    return _ROSDISTRO_CC.sub(sub, text), used, unowned


def add_proxy_deps(module_text: str, proxies: Set[str]) -> str:
    """Add a bazel_dep for each proxy MODULE.bazel doesn't depend on yet."""
    have = set(_BAZEL_DEP_LINE.findall(module_text))
    missing = sorted(p for p in proxies if p not in have)
    if not missing:
        return module_text
    lines = ["", "# Third-party dependencies, through rosdep proxy modules (distros/rosdep/)."]
    lines += [f'bazel_dep(name = "{p}", version = "0.0.0")' for p in missing]
    return module_text.rstrip("\n") + "\n" + "\n".join(lines) + "\n"


def module_files(module_dir: Path) -> Dict[str, Path]:
    """Files a module version adds to its package: overlay/** plus MODULE.bazel."""
    files = {str(p.relative_to(module_dir / "overlay")): p
             for p in sorted((module_dir / "overlay").rglob("*")) if p.is_file()}
    files["MODULE.bazel"] = module_dir / "MODULE.bazel"
    return files


def patch_order(module_dir: Path) -> Tuple[List[str], int]:
    """Patch file names in the order source.json applies them, and the strip level."""
    source = json.loads((module_dir / "source.json").read_text())
    names = list(source.get("patches") or {})
    on_disk = sorted(p.name for p in (module_dir / "patches").glob("*")) if (module_dir / "patches").is_dir() else []
    names += [n for n in on_disk if n not in names]
    return names, int(source.get("patch_strip", 0))


def stage_package(repo_dir: Path, pkg: str, path: str, module_dir: Path, owner: Dict[str, str],
                  upstream: Set[str]) -> Tuple[PackageImport, Dict[str, bytes], Dict[str, bytes]]:
    """
    Work out what one package adds. Returns (report, new files, replaced
    upstream files), both keyed by path relative to the repository root.
    """
    rep = PackageImport(package=pkg, path=path, version=module_dir.name)
    proxies: Set[str] = set()
    unowned: Set[str] = set()
    texts: Dict[str, bytes] = {}
    for rel, src in module_files(module_dir).items():
        data = src.read_bytes()
        if src.suffix in (".bazel", ".bzl") or src.name in ("BUILD", "MODULE.bazel"):
            text, used, missing = relabel(data.decode(), owner)
            proxies |= used
            unowned |= missing
            data = text.encode()
        texts[rel] = data
    texts["MODULE.bazel"] = add_proxy_deps(texts["MODULE.bazel"].decode(), proxies).encode()
    rep.proxies = sorted(proxies)
    rep.unowned_targets = sorted(unowned)
    new: Dict[str, bytes] = {}
    replaced: Dict[str, bytes] = {}
    for rel, data in texts.items():
        full = rel if path == "." else f"{path}/{rel}"
        (replaced if full in upstream else new)[full] = data
    rep.overlay_files = len(new)
    rep.replaced_upstream = sorted(replaced)
    return rep, new, replaced


def write_files(repo_dir: Path, files: Dict[str, bytes]) -> None:
    for rel, data in files.items():
        dst = repo_dir / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(data)


def import_repo(repo_dir: Path, recipe_dir: Path, pin: str, branch: str, modules_dir: Path,
                latest: Dict[str, str], owner: Dict[str, str], force: bool) -> RepoImport:
    report = RepoImport(name=repo_dir.name)
    if recipe_dir.exists() and not force:
        report.action, report.detail = "skipped", "already has a recipe (use --force to re-import)"
        return report
    packages = {p: path for p, path in rl.find_packages(repo_dir).items() if p in latest}
    if not packages:
        report.action, report.detail = "skipped", "no package here has an RCR module"
        return report
    if rl.operation_in_progress(repo_dir) or rl.is_dirty(repo_dir):
        report.action, report.detail = "failed", "clone has uncommitted changes or an operation in progress"
        return report

    rl.ensure_commit(repo_dir, pin)
    rl.git(repo_dir, "checkout", "--quiet", "--force", "-B", branch, pin)
    rl.git(repo_dir, "clean", "--quiet", "-fdx")
    upstream = rl.files_at(repo_dir, pin)

    staged = []
    all_new: Dict[str, bytes] = {}
    for pkg, path in sorted(packages.items()):
        module_dir = modules_dir / pkg / latest[pkg]
        rep, new, replaced = stage_package(repo_dir, pkg, path, module_dir, owner, upstream)
        staged.append((pkg, path, module_dir, rep, replaced))
        all_new.update(new)
        report.packages.append(rep)

    # 1. One overlay commit with every new file (formatted, since relabelling
    #    can leave lists out of buildifier's order).
    write_files(repo_dir, all_new)
    rl.format_bazel_files([repo_dir / p for p in sorted(all_new) if rl.is_bazel_file(p)])
    rl.git(repo_dir, "add", "--all", "--force", ".")
    if rl.git(repo_dir, "diff", "--cached", "--quiet", check=False).returncode != 0:
        rl.git(repo_dir, "commit", "--quiet", "--no-verify", "-m", rl.OVERLAY_SUBJECT, env=rl.TOOL_IDENTITY)

    for pkg, path, module_dir, rep, replaced in staged:
        # 2. Overlay files that replace upstream files, as their own commit.
        if replaced:
            write_files(repo_dir, replaced)
            rl.git(repo_dir, "add", "--", *replaced)
        # Upstream may already ship the RCR version (e.g. after upstreaming):
        # then there is nothing to commit.
        if replaced and rl.git(repo_dir, "diff", "--cached", "--quiet", check=False).returncode != 0:
            rl.git(repo_dir, "commit", "--quiet", "--no-verify", "-m",
                   f"{pkg}: replace {', '.join(sorted(replaced))} with the RCR version\n\n"
                   f"Imported from modules/{pkg}/{module_dir.name}/overlay.", env=rl.TOOL_IDENTITY)
        # 3. The module's patches, re-rooted under the package's path.
        names, strip = patch_order(module_dir)
        for name in names:
            patch = module_dir / "patches" / name
            args = ["apply", "--index", f"-p{strip}"]
            if path != ".":
                args.append(f"--directory={path}")
            if rl.git(repo_dir, *args, "--check", str(patch), check=False).returncode != 0:
                rep.patches_failed.append(name)
                continue
            rl.git(repo_dir, *args, str(patch))
            rl.git(repo_dir, "commit", "--quiet", "--no-verify", "-m",
                   f"{pkg}: {name}\n\nImported from modules/{pkg}/{module_dir.name}/patches/{name}.",
                   env=rl.TOOL_IDENTITY)
            rep.patches_applied.append(name)

    rl.write_recipe(recipe_dir, rl.recipe_from_clone(repo_dir, pin))
    rl.write_state(repo_dir, pin, recipe_dir)
    failed = sum(len(p.patches_failed) for p in report.packages)
    report.action = "imported"
    report.detail = f"{len(report.packages)} packages" + (f", {failed} patches to port by hand" if failed else "")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--distro", required=True)
    parser.add_argument("--workspace", default=DEFAULT_WORKSPACE)
    parser.add_argument("--repo", action="append", help="Only import these repositories (repeatable).")
    parser.add_argument("--force", action="store_true", help="Re-import repositories that already have a recipe.")
    parser.add_argument("--report", type=Path, help="Write a JSON report here.")
    args = parser.parse_args()

    repo_root = Path(os.environ.get("BUILD_WORKSPACE_DIRECTORY", ".")).resolve()
    modules_dir = repo_root / "modules"
    distro_dir = repo_root / "distros" / args.distro
    pins = rl.distro_pins(distro_dir)
    src = (repo_root / args.workspace / SRC_DIR).resolve()
    latest = gr.latest_modules(modules_dir)
    owner = gr.owners(gr.load_keys(repo_root / gr.ROSDEP_DIR / gr.KEYS_FILE))
    branch = rl.branch_name(args.distro)

    names = args.repo or sorted(p.name for p in src.iterdir() if (p / ".git").exists())
    reports: List[RepoImport] = []
    for name in names:
        if name not in pins:
            reports.append(RepoImport(name, "failed", f"not in {args.distro}'s repos files"))
            continue
        try:
            reports.append(import_repo(src / name, distro_dir / "recipes" / name, str(pins[name]["version"]),
                                       branch, modules_dir, latest, owner, args.force))
        except rl.RecipeError as e:
            reports.append(RepoImport(name, "failed", str(e)))

    unowned: Set[str] = set()
    for r in reports:
        print(f"  {r.name}: {r.action}" + (f" -- {r.detail}" if r.detail else ""))
        for p in r.packages:
            for name in p.patches_failed:
                print(f"      {p.package}: patch {name} does not apply", file=sys.stderr)
            unowned |= set(p.unowned_targets)
    if unowned:
        print(f"targets with no rosdep proxy yet (left as @rosdistro//cc): {', '.join(sorted(unowned))}",
              file=sys.stderr)
    if args.report:
        args.report.write_text(json.dumps([asdict(r) for r in reports], indent=2) + "\n")
    if any(r.action == "failed" for r in reports):
        sys.exit(1)


if __name__ == "__main__":
    main()
