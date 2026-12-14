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
Keep dependency chains compact: an `:ament_package` target may only appear in
the deps of another ament_package target (distros/README.md, goal 4), and an
ament_package may not be the only place something needed at run time is
declared.

    bazel run //tools/dev:check_deps -- --distro lyrical
    bazel run //tools/dev:check_deps -- --distro lyrical --update-baseline

Scans the BUILD files in every recipe overlay (distros/<distro>/recipes/) and
every rosdep proxy (distros/rosdep/) without building anything, and lists each
rule that refers to an `:ament_package` target but isn't one of the rules
allowed to (ALLOWED_RULES), and each run-time attribute (RUNTIME_ATTRS:
executables, libraries, plugins, share data, ...) set on an ament_package
rather than on an ament_index target it depends on. Violations recorded in
distros/<distro>/compactness_baseline.txt are tolerated, so the check can run
in CI while the existing ones are cleaned up; any other violation fails it,
and so does a baseline entry that has been fixed (so the baseline only ever
shrinks; refresh it with --update-baseline).

It also fails if any rosdep proxy (distros/rosdep/rosdep-*) depends on the
rosdistro module or refers to @rosdistro: proxies replace rosdistro's
third-party hub, so they must not lean on it. That check has no baseline.
"""

import argparse
import os
import re
import sys
from pathlib import Path
from typing import Iterable, List, Set

# Rules (and macros wrapping them) whose deps are other packages' ament_package targets.
ALLOWED_RULES = frozenset({"ament_package", "rosidl_ament_package", "ament_underlay"})
BASELINE_FILE = "compactness_baseline.txt"
_STATEMENT_RE = re.compile(r"(?ms)^([a-z_]\w*)\(([^\n]*\)\n|.*?^\)\n)")
_NAME_RE = re.compile(r'^\s*name = "([^"]+)",', re.M)
_AMENT_PACKAGE_REF = re.compile(r'"(?:@[\w.+-]+)?(?://)?:ament_package"')


def violations(build_text: str, where: str) -> List[str]:
    """`<where>:<rule>:<name>` for each rule that wrongly depends on an :ament_package."""
    found = []
    for m in _STATEMENT_RE.finditer(build_text):
        rule, body = m.group(1), m.group(2)
        if rule in ALLOWED_RULES or rule in ("load", "exports_files", "package"):
            continue
        if _AMENT_PACKAGE_REF.search(body):
            name = _NAME_RE.search(body)
            found.append(f"{where}:{rule}:{name.group(1) if name else '?'}")
    return found


# What a package needs at run time. An ament_package returns no files, so
# anything declared only there can't reach a binary's runfiles: it belongs on
# an ament_index target (by convention :ament_runtime) that the ament_package
# depends on.
RUNTIME_ATTRS = ("executables", "programs", "libraries", "sonames", "components", "lib_data",
                 "data", "plugins", "plugin_categories")
_ATTR_RE = re.compile(r"^    ([a-z_]+) = ", re.M)


def runtime_on_package(build_text: str, where: str) -> List[str]:
    """`<where>:ament_package:<name>:<attr>` for each run-time attribute an ament_package declares itself."""
    found = []
    for m in _STATEMENT_RE.finditer(build_text):
        rule, body = m.group(1), m.group(2)
        if rule != "ament_package":
            continue
        name = _NAME_RE.search(body)
        for attr in _ATTR_RE.findall(body):
            if attr in RUNTIME_ATTRS:
                found.append(f"{where}:{rule}:{name.group(1) if name else '?'}:{attr}")
    return found


def build_files(roots: Iterable[Path]) -> Iterable[Path]:
    for root in roots:
        if root.exists():
            yield from sorted(p for p in root.rglob("*") if p.name in ("BUILD", "BUILD.bazel"))


def scan(repo_root: Path, distro: str) -> List[str]:
    distro_dir = repo_root / "distros" / distro
    found: List[str] = []
    for path in build_files([distro_dir / "recipes", repo_root / "distros" / "rosdep"]):
        text = path.read_text(errors="replace")
        where = str(path.relative_to(repo_root / "distros"))
        found += violations(text, where)
        found += runtime_on_package(text, where)
    return sorted(found)


_ROSDISTRO_DEP = re.compile(r'bazel_dep\(\s*name = "rosdistro"')


def rosdistro_uses(rosdep_dir: Path) -> List[str]:
    """`<proxy>/<file>` for every rosdep proxy file that depends on or refers to the rosdistro module."""
    found = []
    for proxy in sorted(rosdep_dir.glob("rosdep-*")):
        for path in sorted(p for p in proxy.rglob("*") if p.is_file()):
            if path.name == "MODULE.bazel":
                code = "\n".join(line.split("#", 1)[0] for line in path.read_text(errors="replace").splitlines())
                if _ROSDISTRO_DEP.search(code):
                    found.append(str(path.relative_to(rosdep_dir)))
            elif path.name in ("BUILD", "BUILD.bazel") or path.suffix == ".bzl":
                if "@rosdistro//" in path.read_text(errors="replace"):
                    found.append(str(path.relative_to(rosdep_dir)))
    return found


def read_baseline(path: Path) -> Set[str]:
    if not path.exists():
        return set()
    return {line.strip() for line in path.read_text().splitlines() if line.strip() and not line.startswith("#")}


def render_baseline(entries: Iterable[str]) -> str:
    return ("# Rules that depend on an :ament_package without being an ament_package themselves.\n"
            "# Tolerated by //tools/dev:check_deps until fixed; this list should only shrink.\n"
            + "".join(f"{e}\n" for e in sorted(entries)))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--distro", required=True)
    parser.add_argument("--update-baseline", action="store_true", help="Rewrite the baseline to the current state.")
    args = parser.parse_args()

    repo_root = Path(os.environ.get("BUILD_WORKSPACE_DIRECTORY", ".")).resolve()
    baseline_path = repo_root / "distros" / args.distro / BASELINE_FILE
    uses = rosdistro_uses(repo_root / "distros" / "rosdep")
    for u in uses:
        print(f"  rosdistro: {u} depends on or refers to the rosdistro module", file=sys.stderr)
    found = scan(repo_root, args.distro)
    if args.update_baseline:
        baseline_path.write_text(render_baseline(found))
        print(f"baseline now lists {len(found)} violations")
        return
    baseline = read_baseline(baseline_path)
    new = [v for v in found if v not in baseline]
    fixed = sorted(baseline - set(found))
    for v in new:
        print(f"  new: {v}", file=sys.stderr)
    for v in fixed:
        print(f"  fixed (remove it from {BASELINE_FILE}): {v}", file=sys.stderr)
    print(f"{len(found)} violations, {len(new)} new, {len(fixed)} fixed; "
          f"{len(uses)} rosdep proxy files use rosdistro")
    if new or fixed or uses:
        sys.exit(1)


if __name__ == "__main__":
    main()
