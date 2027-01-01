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
Port the overlay files that bootstrap_release carried forward from another
distro to the vendored sources of the distro's first version.

usage: bazel run //tools/chores:port_overlays -- --distro jazzy \
           --rcr-nightly DIR [--report FILE] [--source PACKAGE=VERSION ...] \
           PACKAGE [PACKAGE ...]

Vendor the packages first with //tools/ci:vendor_modules, and record the
result with //tools/ci:create_patch. For each package, in
workspace/vendor/<package>+/, this:

  1. runs reconcile_overlay from rcr-nightly (DIR/tools/reconcile_overlay.py,
     https://github.com/mjcarroll/rcr-nightly), which drops list entries
     naming files the new source lacks and adds code files that the new
     source has and the source version's tree lacked;
  2. deletes list and dict entries that reference a repository the new
     module does not declare, and a keyword left with an empty list; reports
     every other reference to one;
  3. deletes the "name": ["file"] entries step 1 puts into a select(),
     whose keys must be labels;
  4. deletes list entries naming a py.typed file the package lacks;
  5. deletes items from a loop over strings when the loop body names a
     source file after the item that is absent, or a repository after the
     item that is undeclared, as linter loops do with ament_<linter>;
  6. deletes "//msg:Name" style references to interfaces the package lacks;
  7. deletes rules left with an empty srcs list, and references to them.

Steps 2 to 7 edit only the files the overlay adds. The source version is the
one bootstrap_release copied the overlay from (distro_port_lib.source_version);
a package without one, new in this distro, is skipped.

--source PACKAGE=VERSION ports PACKAGE from VERSION instead: it first copies
VERSION's overlay files over the vendored tree. Use it when the copied overlay
is not the one to port, as in a distro bootstrapped while bootstrap_release
compared upstream versions as text and picked 6.7.1 over 6.10.1.
"""

import argparse
import ast
import importlib
import itertools
import json
import os
import posixpath
import re
import sys
from pathlib import Path
from typing import Callable, Dict, FrozenSet, Iterator, List, Optional, Set, Tuple

from tools.chores import distro_port_lib

BUILTIN_REPOS = {"bazel_tools"}
LABEL_REPO = re.compile(r"@@?([A-Za-z0-9_.\-]+)(?://|$)")
LINE_TAIL = re.compile(rb"\s*,?\s*(#.*)?")
SELECT_KEY = re.compile(r"[^@:/]+")
FILE_NAME = re.compile(r".+\.\w+")
INTERFACE_LABEL = re.compile(r"//(?P<kind>msg|srv|action):(?P<name>\w+)")
SOURCE_FILE = re.compile(r"\.(?:c|cc|cpp|cxx|h|hh|hpp|py)$")

Span = Tuple[int, int]
Edit = Tuple[int, int, str]


class Source:
    """A Starlark file parsed with ast, which maps ast positions to byte offsets and applies edits to the text."""

    def __init__(self, text: str):
        self.tree = ast.parse(text)
        self.data = text.encode()
        self.lines = self.data.split(b"\n")
        # ast columns count UTF-8 bytes, so every offset here is into self.data.
        self.starts = [0, *itertools.accumulate(len(line) + 1 for line in self.lines[:-1])]

    def lines_span(self, first: int, last: int) -> Span:
        """Returns the span of lines first to last (1-based), including the last one's newline."""
        end = self.starts[last] if last < len(self.starts) else len(self.data)
        return self.starts[first - 1], end

    def span(self, node: ast.expr) -> Span:
        return (
            self.starts[node.lineno - 1] + node.col_offset,
            self.starts[node.end_lineno - 1] + node.end_col_offset,
        )

    def segment(self, node: ast.expr) -> str:
        start, end = self.span(node)
        return self.data[start:end].decode()

    def line(self, lineno: int) -> str:
        return self.lines[lineno - 1].decode().strip()

    def own_line(self, first: ast.expr, last: Optional[ast.expr] = None) -> Optional[Span]:
        """
        Returns the span of the line that holds first to last (first alone by default), when nothing else is
        on it but a trailing comma and a comment; else None.
        """
        last = last or first
        if first.lineno != last.end_lineno:
            return None
        line = self.lines[first.lineno - 1]
        if line[: first.col_offset].strip() or LINE_TAIL.fullmatch(line, last.end_col_offset) is None:
            return None
        return self.lines_span(first.lineno, first.lineno)

    def apply(self, edits: List[Edit]) -> str:
        """Returns the text with each (start, end, replacement) applied; an edit inside another one is dropped."""
        unique = set(edits)
        outer = [edit for edit in unique if not any(
            other != edit and other[0] <= edit[0] and edit[1] <= other[1] for other in unique)]
        data = self.data
        for start, end, new in sorted(outer, reverse=True):
            data = data[:start] + new.encode() + data[end:]
        return data.decode()


def _is_str(node: Optional[ast.AST]) -> bool:
    return isinstance(node, ast.Constant) and isinstance(node.value, str)


def _calls(tree: ast.AST, name: str) -> Iterator[ast.Call]:
    return (
        node for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == name
    )


def _list_items(source: Source) -> Iterator[Tuple[ast.Constant, Span]]:
    """Yields each string literal that is a list element alone on its line, with that line's span."""
    for node in ast.walk(source.tree):
        if isinstance(node, ast.List):
            for elt in node.elts:
                line = source.own_line(elt) if _is_str(elt) else None
                if line is not None:
                    yield elt, line


def label_repo(value: str) -> Optional[str]:
    """Returns the repository an "@repo//..." or "@repo" label names, or None for any other string."""
    match = LABEL_REPO.match(value)
    return match.group(1) if match else None


def declared_repos(module_text: str, package: str) -> Set[str]:
    """Returns the repository names a MODULE.bazel makes visible to its own BUILD files."""
    tree = ast.parse(module_text)
    keywords = [kw for node in ast.walk(tree) if isinstance(node, ast.Call) for kw in node.keywords]
    use_repos = list(_calls(tree, "use_repo"))
    return (
        {kw.value.value for call in _calls(tree, "bazel_dep") for kw in call.keywords if kw.arg == "name"
         and _is_str(kw.value)}
        | {kw.value.value for kw in keywords if kw.arg == "repo_name" and _is_str(kw.value)}
        | {arg.value for call in use_repos for arg in call.args if _is_str(arg)}
        | {kw.arg for call in use_repos for kw in call.keywords if kw.arg}
        | {kw.value.value for call in use_repos for kw in call.keywords if _is_str(kw.value)}
        | BUILTIN_REPOS
        | {package}
    )


def drop_undeclared(text: str, declared: Set[str]) -> Tuple[str, List[str], List[str]]:
    """
    Deletes the list elements and dict entries that reference an undeclared repository and sit alone on their
    line, and those elements from a list that fits on one line. When that empties the list of a keyword alone
    on its line, the keyword goes too. Returns the new text, the deleted or edited lines and the lines that
    still reference one, each as "<line number>: <line>".
    """
    source = Source(text)

    def undeclared(node: Optional[ast.AST]) -> bool:
        return _is_str(node) and label_repo(node.value) not in declared | {None}

    keyword_lines = {kw.value: source.own_line(kw) for kw in ast.walk(source.tree) if isinstance(kw, ast.keyword)}
    deletions: Dict[Span, int] = {}
    rewrites: Dict[Span, Tuple[str, int]] = {}
    for node in ast.walk(source.tree):
        pairs = [(elt, elt) for elt in node.elts] if isinstance(node, ast.List) else []
        if isinstance(node, ast.Dict):
            pairs = [(key, value) for key, value in zip(node.keys, node.values) if key is not None]
        for first, last in pairs:
            line = source.own_line(first, last) if undeclared(last) else None
            if line is not None:
                deletions[line] = first.lineno
        if isinstance(node, ast.List) and node.lineno == node.end_lineno and any(map(undeclared, node.elts)):
            kept = [source.segment(elt) for elt in node.elts if not undeclared(elt)]
            keyword_line = keyword_lines.get(node)
            if kept or keyword_line is None:
                rewrites[source.span(node)] = (f"[{', '.join(kept)}]", node.lineno)
            else:
                deletions[keyword_line] = node.lineno
    removed = sorted({*deletions.values(), *(lineno for _, lineno in rewrites.values())})
    remaining = sorted({node.lineno for node in ast.walk(source.tree) if undeclared(node)} - set(removed))
    return (
        source.apply(
            [(start, end, "") for start, end in deletions]
            + [(start, end, new) for (start, end), (new, _) in rewrites.items()]
        ),
        [f"{number}: {source.line(number)}" for number in removed],
        [f"{number}: {source.line(number)}" for number in remaining],
    )


def drop_tests_in_selects(text: str) -> Tuple[str, List[str]]:
    """
    Deletes "name": ["file"] entries, alone on their line, from the dicts of select() calls; returns the new
    text and the deleted entries.
    """
    source = Source(text)
    deletions = [
        (key, source.own_line(key, value))
        for call in _calls(source.tree, "select")
        if call.args and isinstance(call.args[0], ast.Dict)
        for key, value in zip(call.args[0].keys, call.args[0].values)
        if _is_str(key) and SELECT_KEY.fullmatch(key.value)
        and isinstance(value, ast.List) and len(value.elts) == 1
        and _is_str(value.elts[0]) and FILE_NAME.fullmatch(value.elts[0].value)
    ]
    deletions = [(key, line) for key, line in deletions if line is not None]
    return (
        source.apply([(*line, "") for _, line in deletions]),
        [source.line(key.lineno) for key, _ in deletions],
    )


def drop_missing_py_typed(text: str, build_dir: str, files: FrozenSet[str]) -> Tuple[str, List[str]]:
    """
    Deletes the py.typed files that are not in files from lists: as an element alone on its line, or as a
    one-element list added to another list. build_dir is the BUILD file's directory and files the package's
    files, both relative to the package root. Returns the new text and the missing files.
    """
    source = Source(text)
    missing = sorted({
        node.value for node in ast.walk(source.tree)
        if _is_str(node) and node.value.endswith("py.typed")
        and posixpath.normpath(posixpath.join(build_dir, node.value)) not in files
    })

    def is_missing_list(node: ast.expr) -> bool:
        return isinstance(node, ast.List) and len(node.elts) == 1 and _is_str(node.elts[0]) \
            and node.elts[0].value in missing

    edits = [(*line, "") for elt, line in _list_items(source) if elt.value in missing]
    edits += [
        (*source.span(node), source.segment(node.left if is_missing_list(node.right) else node.right))
        for node in ast.walk(source.tree)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add)
        and (is_missing_list(node.left) or is_missing_list(node.right))
    ]
    return source.apply(edits), [posixpath.join(build_dir, name) for name in missing]


def render(node: ast.expr, var: str, item: str) -> Optional[str]:
    """
    Returns the string node evaluates to when var is item, for string literals, var, "+", "%" and
    str.format(); None for anything else.
    """
    if _is_str(node):
        return node.value
    if isinstance(node, ast.Name):
        return item if node.id == var else None
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = render(node.left, var, item), render(node.right, var, item)
        return None if left is None or right is None else left + right
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod) and _is_str(node.left):
        arg = render(node.right, var, item)
        try:
            return None if arg is None else node.left.value % arg
        except (TypeError, ValueError):
            return None
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "format"
            and _is_str(node.func.value) and not node.keywords):
        args = [render(arg, var, item) for arg in node.args]
        try:
            return None if None in args else node.func.value.value.format(*args)
        except (IndexError, KeyError, ValueError):
            return None
    return None


def templates(body: ast.expr, var: str) -> List[ast.expr]:
    """Returns the outermost "+", "%" and .format() expressions in body that use var."""
    candidates = [
        node for node in ast.walk(body)
        if isinstance(node, (ast.BinOp, ast.Call))
        and any(isinstance(name, ast.Name) and name.id == var for name in ast.walk(node))
    ]
    operands = {child for node in candidates if isinstance(node, ast.BinOp) for child in (node.left, node.right)}
    return [node for node in candidates if node not in operands]


def template_path(label: str, build_dir: str) -> Optional[str]:
    """
    Returns the package-relative path of the source file a label names, or None when it names no source file
    of this package (a label of another repository, or a file without a source extension).
    """
    if not SOURCE_FILE.search(label) or label.startswith("@"):
        return None
    if label.startswith("//"):
        package, colon, rest = label[2:].partition(":")
        return posixpath.normpath(posixpath.join(package, rest)) if colon else None
    if label.startswith(":"):
        label = label[1:]
    elif ":" in label:
        return None
    return posixpath.normpath(posixpath.join(build_dir, label))


def drop_missing_loop_items(
    text: str, build_dir: str, files: FrozenSet[str], declared: Optional[Set[str]] = None
) -> Tuple[str, List[str]]:
    """
    Deletes items from comprehension loops over a list of strings, one per line, when the comprehension body
    builds from the item ("{}.cpp".format(test), "test/%s.py" % name, name + ".cpp") a source file that is not
    in files, or, given declared, a repository named after the item ("@ament_{0}".format(linter)) that is not
    in declared. Skips comprehensions that list a rule's generated files (out, outs). Deletes a top-level
    comprehension left without items. Returns the new text and the deleted items.
    """
    source = Source(text)
    statements = {stmt.value: stmt for stmt in source.tree.body if isinstance(stmt, ast.Expr)}
    outputs = {
        node for kw in ast.walk(source.tree) if isinstance(kw, ast.keyword) and kw.arg in ("out", "outs")
        for node in ast.walk(kw.value)
    }

    def unusable(body: List[ast.expr], var: str, item: str) -> bool:
        rendered = [label for node in body if (label := render(node, var, item)) is not None]
        paths = [path for label in rendered if (path := template_path(label, build_dir)) is not None]
        repos = [repo for label in rendered if (repo := label_repo(label)) is not None and item in repo]
        return any(path not in files for path in paths) or (
            declared is not None and any(repo not in declared for repo in repos))

    edits: List[Edit] = []
    dropped: List[str] = []
    for comp in ast.walk(source.tree):
        if not isinstance(comp, ast.ListComp) or comp in outputs:
            continue
        for loop in comp.generators:
            if not (isinstance(loop.target, ast.Name) and isinstance(loop.iter, ast.List)
                    and all(_is_str(elt) for elt in loop.iter.elts)):
                continue
            lines = [source.own_line(elt) for elt in loop.iter.elts]
            body = templates(comp.elt, loop.target.id)
            if not body or None in lines:
                continue
            gone = [(elt, line) for elt, line in zip(loop.iter.elts, lines)
                    if unusable(body, loop.target.id, elt.value)]
            dropped += [elt.value for elt, _ in gone]
            edits += [(*line, "") for _, line in gone]
            stmt = statements.get(comp)
            if gone and len(gone) == len(lines) and stmt is not None:
                edits.append((*source.lines_span(stmt.lineno, stmt.end_lineno), ""))
    return source.apply(edits), dropped


def drop_missing_interfaces(
    text: str, files: FrozenSet[str], interface_builds: Dict[str, str]
) -> Tuple[str, List[str]]:
    """
    Deletes "//msg:Name" style list elements, alone on their line, when the package has neither msg/Name.msg
    nor a mention of "Name" in msg/BUILD.bazel (the text of interface_builds["msg"]). Returns the new text and
    the deleted entries.
    """
    source = Source(text)

    def missing(value: str) -> bool:
        match = INTERFACE_LABEL.fullmatch(value)
        if match is None:
            return False
        kind, name = match["kind"], match["name"]
        return f"{kind}/{name}.{kind}" not in files and f'"{name}"' not in interface_builds.get(kind, "")

    deletions = [(elt, line) for elt, line in _list_items(source) if missing(elt.value)]
    return (
        source.apply([(*line, "") for _, line in deletions]),
        [source.line(elt.lineno) for elt, _ in deletions],
    )


def drop_empty_rules(text: str) -> Tuple[str, List[str]]:
    """
    Deletes top-level rules whose srcs list was emptied (an empty list over several lines), with the blank line
    after each, and the ":name" list elements naming them; returns the new text and the names.
    """
    source = Source(text)

    def emptied(call: ast.Call) -> bool:
        srcs = next((kw.value for kw in call.keywords if kw.arg == "srcs"), None)
        return isinstance(srcs, ast.List) and not srcs.elts and srcs.lineno != srcs.end_lineno

    def name(call: ast.Call) -> str:
        value = next((kw.value for kw in call.keywords if kw.arg == "name"), None)
        return value.value if _is_str(value) else ast.unparse(call.func)

    rules = [
        stmt for stmt in source.tree.body
        if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call) and emptied(stmt.value)
    ]
    names = [name(stmt.value) for stmt in rules]
    blank_after = [stmt.end_lineno < len(source.lines) - 1 and not source.lines[stmt.end_lineno] for stmt in rules]
    edits = [
        (*source.lines_span(stmt.lineno, stmt.end_lineno + blank), "") for stmt, blank in zip(rules, blank_after)
    ]
    edits += [(*line, "") for elt, line in _list_items(source) if elt.value in {f":{n}" for n in names}]
    return source.apply(edits), names


Reconcile = Callable[[Path, Path, FrozenSet[str]], dict]


def reseed_overlay(package_dir: Path, version: str, vendored: Path) -> List[str]:
    """Copies the overlay files of package_dir's version over the vendored tree; returns their paths."""
    overlay = package_dir / version / "overlay"
    if not overlay.is_dir():
        raise LookupError(f"{overlay} does not exist")
    files = sorted(path.relative_to(overlay) for path in overlay.rglob("*") if path.is_file())
    for rel in files:
        (vendored / rel).parent.mkdir(parents=True, exist_ok=True)
        (vendored / rel).write_bytes((overlay / rel).read_bytes())
    return [str(rel) for rel in files]


def port_package(
    repo_root: Path, package: str, distro: str, reconcile: Reconcile, source: Optional[str] = None
) -> dict:
    """
    Ports one vendored package's overlay in place; returns what each step changed, by file. A given source
    version's overlay replaces the one bootstrap_release copied.
    """
    package_dir = repo_root / "modules" / package
    vendored = repo_root / "workspace" / "vendor" / f"{package}+"
    target = distro_port_lib.target_version(package_dir, distro)
    reseeded = reseed_overlay(package_dir, source, vendored) if source else []
    source = source or distro_port_lib.source_version(package_dir, distro)
    if source is None:
        return {"skipped": f"no version outside {distro}, so no carried-over overlay"}
    target_files = distro_port_lib.archive_files(*distro_port_lib.module_archive(repo_root, package, target))
    source_files = distro_port_lib.archive_files(*distro_port_lib.module_archive(repo_root, package, source))
    files = frozenset(str(path.relative_to(vendored)) for path in vendored.rglob("*") if path.is_file())
    added = sorted(files - target_files)
    report: dict = {"source_version": source, "reconcile": reconcile(vendored, vendored, frozenset(source_files) | set(added))}
    if reseeded:
        report["reseeded"] = reseeded

    declared = declared_repos((package_dir / target / "MODULE.bazel").read_text(), package)
    for rel in added:
        if rel.endswith(("BUILD.bazel", ".bzl")) or Path(rel).name == "BUILD":
            text, removed, remaining = drop_undeclared((vendored / rel).read_text(), declared)
            (vendored / rel).write_text(text)
            if removed:
                report.setdefault("dropped_repo_refs", {})[rel] = removed
            if remaining:
                report.setdefault("remaining_repo_refs", {})[rel] = remaining

    interface_builds = {
        kind: (vendored / kind / "BUILD.bazel").read_text()
        for kind in ("msg", "srv", "action")
        if (vendored / kind / "BUILD.bazel").exists()
    }
    steps: List[Tuple[str, Callable[[str, str], Tuple[str, List[str]]]]] = [
        ("tests_in_selects_removed", lambda text, _: drop_tests_in_selects(text)),
        ("py_typed_removed", lambda text, build_dir: drop_missing_py_typed(text, build_dir, files)),
        ("loop_items_removed", lambda text, build_dir: drop_missing_loop_items(text, build_dir, files, declared)),
        ("interfaces_removed", lambda text, _: drop_missing_interfaces(text, files, interface_builds)),
        ("empty_rules_removed", lambda text, _: drop_empty_rules(text)),
    ]
    build_files = [rel for rel in added if Path(rel).name in ("BUILD.bazel", "BUILD")]
    for key, step in steps:
        for rel in build_files:
            text, changes = step((vendored / rel).read_text(), posixpath.dirname(rel))
            (vendored / rel).write_text(text)
            if changes:
                report.setdefault(key, {})[rel] = changes
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--distro", required=True, help="The distro whose first versions to port, e.g. jazzy.")
    parser.add_argument("--rcr-nightly", required=True, type=Path, help="A checkout of rcr-nightly.")
    parser.add_argument("--report", type=Path, help="Write what each step changed to this JSON file.")
    parser.add_argument(
        "--source",
        action="append",
        default=[],
        metavar="PACKAGE=VERSION",
        help="Port PACKAGE from the overlay of VERSION instead of the one bootstrap_release copied. Repeatable.",
    )
    parser.add_argument("packages", nargs="+")
    args = parser.parse_args()

    repo_root = Path(os.environ.get("BUILD_WORKSPACE_DIRECTORY", ".")).resolve()
    working_dir = Path(os.environ.get("BUILD_WORKING_DIRECTORY", ".")).resolve()
    sys.path.insert(0, str((working_dir / args.rcr_nightly / "tools").resolve()))
    reconcile = importlib.import_module("reconcile_overlay").reconcile_overlay

    sources = distro_port_lib.parse_sources(args.source)
    report = {}
    failed = False
    for package in args.packages:
        try:
            report[package] = port_package(repo_root, package, args.distro, reconcile, sources.get(package))
        except (LookupError, OSError, SyntaxError, ValueError) as error:
            report[package] = {"error": f"{type(error).__name__}: {error}"}
            failed = True
        result = report[package]
        changed = ", ".join(sorted(set(result) - {"source_version", "reconcile", "reseeded"}))
        print(f"{package}: {result.get('error') or result.get('skipped') or changed or 'reconciled'}")
    if args.report:
        (working_dir / args.report).write_text(json.dumps(report, indent=1, sort_keys=True) + "\n")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
