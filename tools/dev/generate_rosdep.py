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
Generate rosdep proxy modules (distros/rosdep/rosdep-<key>/) out of the
third-party targets in the RCR `rosdistro` module's overlay/cc/BUILD.bazel.

Each target there wraps a BCR module (`alias(name = "eigen", actual =
"@eigen")`, a `cc_shared_library` around it, ...). This tool gives every such
target exactly one owning rosdep key, recorded in distros/rosdep/keys.yaml,
and writes one module per key holding copies of the targets it owns, with
the same names, so a package moves over by relabelling `@rosdistro//cc:X` to
`@rosdep-<key>//:X`.

Two steps:

    # Propose owners for targets nobody owns yet, by matching the rosdep keys
    # each package names in its package.xml against the @rosdistro//cc:*
    # labels in its overlay, across the latest version of every module.
    bazel run //tools/dev:generate_rosdep -- propose --distro lyrical

    # After reviewing keys.yaml, write the proxy modules it describes.
    bazel run //tools/dev:generate_rosdep -- write

A target that refers to another key's target refers to that key's proxy
(`@rosdep-<other>//:x`), so every library still has exactly one owner and one
shared-library copy. A target that needs something only the rosdistro module
can provide (a repository from one of its module extensions or repository
rules, such as the `pip_ros` hub) is written as an alias back to
`@rosdistro//cc:<target>` for now, and reported as a bridge.
"""

import argparse
import os
import re
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Set, Tuple

import yaml

from tools.dev import recipes_lib

ROSDEP_DIR = Path("distros") / "rosdep"
KEYS_FILE = "keys.yaml"
OVERRIDES_FILE = "overrides.MODULE.bazel"
PROXY_PREFIX = "rosdep-"
# String literals that are labels: "@repo", "@repo//pkg:name", "//pkg:name" or ":name".
_LABEL_RE = re.compile(r'"(?:@([\w.+-]*)(//[^"]*)?|//([\w./+-]*)(?::([^"]+))?|:([^"]+))"')
# A top-level call: either on one line, or closed by a ")" in column 0.
_STATEMENT_RE = re.compile(r"(?ms)^([a-z_]\w*)\(([^\n]*\)\n|.*?^\)\n)")
_NAME_RE = re.compile(r'^\s*name = "([^"]+)",', re.M)
_GROUP_RE = re.compile(r"^# ([A-Za-z0-9][\w .,+/()-]*)$")
_STEM_RE = re.compile(r"(_public_headers|_headers|_header|_library|_shared|_bins|_bin|_cfg|_main|_impl|_lib_file|_lib)+$")
_BAZEL_DEP_RE = re.compile(r'bazel_dep\(\s*name = "([^"]+)",\s*version = "([^"]+)"')

COPYRIGHT = """# Copyright 2026 Open Source Robotics Foundation, Inc.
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


@dataclass
class Target:
    """One top-level rule call in the rosdistro cc/BUILD.bazel."""

    name: str
    rule: str
    text: str
    group: str
    local_refs: Set[str] = field(default_factory=set)   # other targets in the same package
    repos: Set[str] = field(default_factory=set)         # external repositories referenced
    rosdistro_refs: Set[str] = field(default_factory=set)  # //pkg:name labels elsewhere in rosdistro


@dataclass
class ParsedBuild:
    targets: Dict[str, Target]
    loads: Dict[str, str]  # symbol -> load label


def stem(name: str) -> str:
    """A target's family name: `console_bridge_library` -> `console_bridge`."""
    return _STEM_RE.sub("", name) or name


def proxy_name(key: str) -> str:
    """The Bazel module (and repository) name of a key's proxy."""
    return PROXY_PREFIX + re.sub(r"[^a-z0-9._-]", "_", key.lower())


def parse_build(text: str) -> ParsedBuild:
    """
    Split a buildifier-formatted BUILD file into its named targets, each
    tagged with the section header comment (`# eigen`) above it.
    """
    loads: Dict[str, str] = {}
    for label, symbols in re.findall(r'(?m)^load\("([^"]+)",([^)]*)\)', text):
        for sym in re.findall(r'"([^"]+)"', symbols):
            loads[sym] = label

    targets: Dict[str, Target] = {}
    group = ""
    pos = 0
    for m in _STATEMENT_RE.finditer(text):
        # A section header is the first line of a comment block that follows a
        # blank line (`# eigen`, possibly followed by explanatory lines).
        prev_blank = True
        for line in text[pos:m.start()].splitlines():
            stripped = line.strip()
            g = _GROUP_RE.match(stripped)
            if prev_blank and g and "License" not in line and "Copyright" not in line:
                group = g.group(1).strip()
            prev_blank = not stripped
        pos = m.end()
        rule, body = m.group(1), m.group(2)
        if rule in ("load", "package", "exports_files"):
            continue
        name = _NAME_RE.search(body)
        if not name:
            continue
        t = Target(name=name.group(1), rule=rule, text=m.group(0), group=group)
        for m in _LABEL_RE.finditer(body):
            repo, _rest, pkg, tname, local = m.groups()
            if local is not None:
                t.local_refs.add(local)
            elif repo is not None:
                t.repos.add(repo or "rosdistro")
            elif pkg == "cc" and tname:
                t.local_refs.add(tname)
            elif pkg not in ("conditions", "visibility"):
                t.rosdistro_refs.add(f"//{pkg}:{tname}" if tname else f"//{pkg}")
        targets[t.name] = t
    for t in targets.values():
        t.local_refs &= set(targets)
    return ParsedBuild(targets, loads)


def parse_bazel_deps(module_text: str) -> Dict[str, str]:
    """`bazel_dep` name -> version in a MODULE.bazel."""
    return dict(_BAZEL_DEP_RE.findall(module_text))


# ---------------------------------------------------------------------------
# Ownership
# ---------------------------------------------------------------------------


def load_keys(path: Path) -> Dict[str, List[str]]:
    if not path.exists():
        return {}
    data = yaml.safe_load(path.read_text()) or {}
    return {str(k): sorted(set(v or [])) for k, v in data.items()}


def render_keys(keys: Dict[str, List[str]], proposed: Dict[str, str]) -> str:
    """keys.yaml, sorted; targets proposed by `propose` carry a comment."""
    lines = [
        COPYRIGHT.rstrip("\n"),
        "",
        "# rosdep key -> the @rosdistro//cc targets its proxy module owns.",
        "# Maintained with `bazel run //tools/dev:generate_rosdep -- propose`, then by hand:",
        "# a target marked `# proposed` was assigned automatically and should be checked.",
    ]
    for key in sorted(keys):
        targets = sorted(set(keys[key]))
        if not targets:
            continue
        lines.append(f"{key}:")
        for t in targets:
            note = f"  # proposed: {proposed[t]}" if t in proposed else ""
            lines.append(f"  - {t}{note}")
    return "\n".join(lines) + "\n"


def owners(keys: Dict[str, List[str]]) -> Dict[str, str]:
    """target -> key, refusing targets claimed by two keys."""
    owner: Dict[str, str] = {}
    for key, targets in keys.items():
        for t in targets:
            if t in owner and owner[t] != key:
                raise ValueError(f"target {t} is owned by both {owner[t]} and {key}")
            owner[t] = key
    return owner


def claim_closure(owner: Dict[str, str], targets: Dict[str, Target]) -> Tuple[Dict[str, str], Dict[str, Set[str]]]:
    """
    Give each unowned target that owned targets depend on to the key that
    depends on it. Returns (owner extended, {target: keys}) where the second
    lists unowned targets several keys depend on, which need a decision.
    """
    owner = dict(owner)
    conflicts: Dict[str, Set[str]] = {}
    changed = True
    while changed:
        changed = False
        wanted: Dict[str, Set[str]] = {}
        for name, key in owner.items():
            for ref in targets[name].local_refs if name in targets else ():
                if ref not in owner:
                    wanted.setdefault(ref, set()).add(key)
        for ref, keys in wanted.items():
            if len(keys) == 1:
                owner[ref] = next(iter(keys))
                changed = True
            else:
                conflicts[ref] = keys
    return owner, {r: k for r, k in conflicts.items() if r not in owner}


def name_matched_key(group: str, known: Set[str]) -> Optional[str]:
    """
    The rosdep key a target family is named after, among `known` keys (the ones
    package.xml files declare), or None. Boost follows rosdep's split: a
    compiled library (`boost.filesystem`) is `libboost-<lib>-dev` (or
    `libboost-<lib>`), anything header-only is `boost`.
    """
    g = group.lower()
    if g.startswith("boost."):
        lib = g[len("boost."):].replace("_", "-")
        for k in (f"libboost-{lib}-dev", f"libboost-{lib}"):
            if k in known:
                return k
        return "boost" if "boost" in known else None
    for base in dict.fromkeys([g, g.replace("_", "-")]):
        for k in (base, f"lib{base}-dev", f"{base}-dev", f"lib{base}", f"python3-{base}"):
            if k in known:
                return k
    return None


ROSDEP_DB_URLS = (
    "https://raw.githubusercontent.com/ros/rosdistro/master/rosdep/base.yaml",
    "https://raw.githubusercontent.com/ros/rosdistro/master/rosdep/python.yaml",
)


def fetch_rosdep_keys() -> Set[str]:
    """Every key in rosdep's database (ros/rosdistro's rosdep/*.yaml)."""
    import requests
    keys: Set[str] = set()
    for url in ROSDEP_DB_URLS:
        r = requests.get(url, timeout=60)
        r.raise_for_status()
        keys |= set((yaml.safe_load(r.text) or {}).keys())
    return keys


def propose_owners(
    usage: Dict[str, Set[str]],
    declared: Dict[str, Set[str]],
    targets: Dict[str, Target],
    owner: Dict[str, str],
    rosdep_keys: Iterable[str] = (),
) -> Dict[str, Tuple[str, str]]:
    """
    Propose an owning key for every target packages use that has none.

    `usage` maps package -> @rosdistro//cc targets its overlay uses; `declared`
    maps package -> the non-ROS dependency names in its package.xml. A target's
    proposed key is the one declared by the largest share of the packages using
    it; a target's whole family (`console_bridge`, `console_bridge_library`,
    ... see stem()) votes together, so helper targets follow the main one.
    Returns {target: (key, reason)}.
    """
    key_users: Dict[str, int] = {}
    for deps in declared.values():
        for key in deps:
            key_users[key] = key_users.get(key, 0) + 1
    by_group: Dict[str, Set[str]] = {}
    for t in targets.values():
        by_group.setdefault(stem(t.name), set()).add(t.name)
    proposals: Dict[str, Tuple[str, str]] = {}
    for group, members in sorted(by_group.items()):
        users = [p for p, used in usage.items() if used & members]
        if not users:
            continue
        # A key named after the target family wins over co-occurrence votes,
        # which pick whatever unrelated key the same packages happen to declare.
        named = name_matched_key(group, set(key_users)) or name_matched_key(group, set(rosdep_keys))
        if named:
            for name in members:
                if name not in owner:
                    proposals[name] = (named, f"named after {group}*")
            continue
        votes: Dict[str, int] = {}
        for p in users:
            for key in declared.get(p, ()):
                votes[key] = votes.get(key, 0) + 1
        if not votes:
            continue
        # Score each key by how specific it is to this section: the share of
        # the section's users declaring it times the share of the key's
        # declarers using the section (so generic keys like `cmake` or
        # `python3`, declared everywhere, score low). Ties go to a key sharing
        # a word with the section or target names.
        words = set(re.findall(r"[a-z0-9]+", (group + " " + " ".join(members)).lower()))

        def score(k: str):
            return (votes[k] / len(users) * votes[k] / key_users[k],
                    bool(set(re.findall(r"[a-z0-9]+", k)) & words), votes[k])

        best = max(sorted(votes), key=score)
        # A vote only counts when the key is about this target (shares a word
        # with it), or is strongly specific to it (`gtest` for googletest: most
        # of its users declare it, and most of its declarers use it).
        # Otherwise it's whatever unrelated key the same packages happen to
        # declare (`gfortran` for mcap, `patchelf` for mujoco): leave the
        # target unowned for a person to assign.
        share, specificity = votes[best] / len(users), votes[best] / key_users[best]
        strong = len(users) >= 2 and share >= 0.5 and specificity >= 0.5
        if not score(best)[1] and not strong:
            continue
        reason = (f"declared by {votes[best]} of the {len(users)} packages using {group}*"
                  f" ({key_users[best]} declare it overall)")
        for name in members:
            if name not in owner:
                proposals[name] = (best, reason)
    return proposals


# ---------------------------------------------------------------------------
# Proxy modules
# ---------------------------------------------------------------------------


@dataclass
class Proxy:
    key: str
    build: str
    module: str
    files: List[str]            # files to copy from the rosdistro cc package
    bridged: List[str]          # targets aliased back to @rosdistro//cc
    pins: Dict[str, str] = field(default_factory=dict)  # versionless bazel_dep -> seed version


# ---------------------------------------------------------------------------
# Version pins
#
# Proxies declare their third-party libraries without a version
# (`bazel_dep(name = "tinyxml2")`), and each distribution's
# overrides.MODULE.bazel pins every one with single_version_override. A pin is
# exact, so adding another module to a workspace can't move a library the way
# minimal version selection would (it picks the highest version anything asks
# for). Rule sets (rules_cc, platforms, ...) keep a minimum version: the
# toolchain and the RCR infrastructure need to agree on those.
# ---------------------------------------------------------------------------

RULE_MODULES = frozenset({"bazel_skylib", "llvm", "platforms", "rules_cc", "rules_license", "rules_python", "rules_shell"})

# ---------------------------------------------------------------------------
# No proxy depends on the rosdistro module. These replace the few things the
# copied targets still take from it:
# ---------------------------------------------------------------------------

# Targets built from repositories only rosdistro's module extensions create
# (its pip hub), and the module target that replaces each: (label, bazel_dep).
NATIVE_REPLACEMENTS = {
    "clang-format": ("@llvm//tools:clang-format", "llvm"),
    "clang-tidy": ("@llvm//tools:clang-tidy", "llvm"),
}

# Repositories a proxy creates itself with a module extension, instead of
# taking them from rosdistro: repository -> (bazel_dep, MODULE.bazel lines).
EXTENSION_REPOS = {
    "pybind11": ("pybind11_bazel", [
        'internal_configure = use_extension("@pybind11_bazel//:internal_configure.bzl", "internal_configure_extension")',
        'use_repo(internal_configure, "pybind11")',
    ]),
}

# Targets elsewhere in rosdistro that a proxy copies rather than depending on.
ROSDISTRO_COPIES: Dict[str, str] = {}
# Targets elsewhere in rosdistro whose replacement lives in the rosdep module:
# label -> replacement. rosdistro's `dynamic_mode_off` marked targets that can't
# work when everything is linked statically; that is now @rosdep//:linkage.
ROSDISTRO_RELABELS = {
    "//:dynamic_mode_off": "@rosdep//:static_linkage",
}
# Symbols loaded from rosdistro whose definition now lives in the rosdep module:
# symbol -> the .bzl a proxy loads it from instead.
ROSDISTRO_SYMBOL_RELABELS = {
    "cc_public_headers": "@rosdep//cc:defs.bzl",
    "collect_transitive_dynamic_deps": "@rosdep//cc:defs.bzl",
}
# Symbols loaded from rosdistro whose replacement lives in the rosdep module:
# symbol -> the .bzl that now provides it.
ROSDISTRO_SYMBOL_RELABELS = {
    "cc_public_headers": "@rosdep//cc:defs.bzl",
    "collect_transitive_dynamic_deps": "@rosdep//cc:defs.bzl",
}
PINS_BEGIN = "# BEGIN rosdep proxy pins"
PINS_END = "# END rosdep proxy pins"
_OVERRIDE_RE = re.compile(r"(?:single_version|archive|git|local_path)_override\((.*?)\)", re.S)
_VERSIONLESS_DEP_RE = re.compile(r'bazel_dep\(\s*name = "([^"]+)",?\s*\)')


def is_pinned_dep(name: str) -> bool:
    """Whether a proxy's bazel_dep on `name` is versionless and pinned by the distribution."""
    return name != "rosdistro" and not name.startswith(("rosdep-", "rosdep"))


def parse_pins(text: str) -> Dict[str, str]:
    """module -> version for every single_version_override with a version in a MODULE.bazel."""
    pins = {}
    code = "\n".join(line.split("#", 1)[0] for line in text.splitlines())  # ignore comments
    for body in _OVERRIDE_RE.findall(code):
        name = re.search(r'module_name = "([^"]+)"', body)
        version = re.search(r'\bversion = "([^"]+)"', body)
        if name:
            pins[name.group(1)] = version.group(1) if version else "*"
    return pins


def versionless_deps(module_text: str) -> List[str]:
    """The bazel_deps in a MODULE.bazel that don't state a version."""
    return sorted(set(_VERSIONLESS_DEP_RE.findall(module_text)))


def update_pins(text: str, wanted: Dict[str, str]) -> Tuple[str, List[str]]:
    """
    Add a pin to an overrides.MODULE.bazel for each module in `wanted` that it
    doesn't pin yet, inside a managed block (versions already there, inside
    or outside the block, are kept: they are the distribution's to choose).
    Returns the new text and the modules added.
    """
    pins = parse_pins(text)
    added = sorted(m for m in wanted if m not in pins)
    if not added:
        return text, []
    block_pins = dict(parse_pins(text[text.index(PINS_BEGIN):text.index(PINS_END)])) if PINS_BEGIN in text else {}
    block_pins.update({m: wanted[m] for m in added})
    block = "\n".join(
        [PINS_BEGIN + " (generate_rosdep adds one per library the proxies use; edit versions freely)"]
        + [f'single_version_override(\n    module_name = "{m}",\n    version = "{v}",\n)' for m, v in sorted(block_pins.items())]
        + [PINS_END]
    )
    if PINS_BEGIN in text:
        start = text.index(PINS_BEGIN)
        end = text.index(PINS_END) + len(PINS_END)
        text = text[:start] + block + text[end:]
    else:
        text = text.rstrip("\n") + "\n\n" + block + "\n"
    return text, added


def _rewrite_labels(text: str, owner: Dict[str, str], key: str) -> str:
    def sub(m: re.Match) -> str:
        repo, _rest, pkg, tname, local = m.groups()
        if local is not None:
            ref = local
        elif repo is not None:
            return m.group(0)
        elif pkg == "cc" and tname:
            ref = tname
        elif f"//{pkg}:{tname}" in ROSDISTRO_COPIES:
            return f'":{tname}"'
        elif pkg not in ("conditions", "visibility"):
            return f'"@rosdistro//{pkg}' + (f":{tname}" if tname else "") + '"'
        else:
            return m.group(0)
        other = owner.get(ref)
        if other is None or other == key:
            return f'":{ref}"'
        return f'"@{proxy_name(other)}//:{ref}"'
    return _LABEL_RE.sub(sub, text)


def build_proxy(
    key: str,
    parsed: ParsedBuild,
    owner: Dict[str, str],
    bazel_deps: Dict[str, str],
    cc_files: Set[str],
    rosdistro_version: str = "",
    copies: Optional[Dict[str, Set[str]]] = None,
) -> Proxy:
    """
    Build one key's proxy. `copies` lists self-contained targets (no
    dependencies of their own, like an empty cc_library) that several keys
    need; each of those keys gets its own copy rather than a cross-proxy
    dependency.
    """
    names = sorted({t for t, k in owner.items() if k == key and t in parsed.targets}
                   | {t for t, ks in (copies or {}).items() if key in ks})
    body: List[str] = []
    repos: Set[str] = set()
    other_proxies: Set[str] = set()
    files: Set[str] = set()
    bridged: List[str] = []
    used_symbols: Set[str] = set()
    copied: Set[str] = set()
    for name in names:
        t = parsed.targets[name]
        unknown = {r for r in t.repos if r not in bazel_deps and r != "rosdistro" and r not in EXTENSION_REPOS}
        if unknown:
            if name in NATIVE_REPLACEMENTS:
                label, module = NATIVE_REPLACEMENTS[name]
                body.append(f'alias(\n    name = "{name}",\n    actual = "{label}",\n)\n')
                repos.add(module)
                continue
            bridged.append(name)
            body.append(f'alias(\n    name = "{name}",\n    actual = "@rosdistro//cc:{name}",\n)\n')
            repos.add("rosdistro")
            continue
        source = t.text
        for ref in sorted(t.rosdistro_refs & set(ROSDISTRO_RELABELS)):
            source = source.replace(f'"{ref}"', f'"{ROSDISTRO_RELABELS[ref]}"')
            other_proxies.add("rosdep")
        text = _rewrite_labels(source, owner, key)
        body.append(text)
        used_symbols.add(t.rule)
        repos |= t.repos
        copied |= t.rosdistro_refs & set(ROSDISTRO_COPIES)
        uncommented = "\n".join(line.split("#", 1)[0] for line in text.splitlines())
        if (t.rosdistro_refs - set(ROSDISTRO_COPIES) - set(ROSDISTRO_RELABELS)) or "@rosdistro//" in uncommented:
            repos.add("rosdistro")
        for ref in t.local_refs:
            if owner.get(ref) not in (None, key):
                other_proxies.add(proxy_name(owner[ref]))
        files |= {s for s in re.findall(r'"([^"@:/][^"]*)"', t.text) if s in cc_files}

    body += [ROSDISTRO_COPIES[ref] for ref in sorted(copied)]
    loads: Dict[str, Set[str]] = {}
    for sym in sorted(used_symbols):
        label = parsed.loads.get(sym)
        if label is None:
            continue
        if sym in ROSDISTRO_SYMBOL_RELABELS:
            label = ROSDISTRO_SYMBOL_RELABELS[sym]
            other_proxies.add("rosdep")
        elif label.startswith("//cc:") and label[len("//cc:"):] in cc_files:
            files.add(label[len("//cc:"):])  # a .bzl next to the targets: copy it along
            label = ":" + label[len("//cc:"):]
        elif label.startswith("//"):
            label = "@rosdistro" + label
            repos.add("rosdistro")
        loads.setdefault(label, set()).add(sym)
    if any("select(" in b and "@platforms//" in b for b in body):
        repos.add("platforms")

    build = [COPYRIGHT]
    for label in sorted(loads):
        syms = ", ".join(f'"{s}"' for s in sorted(loads[label]))
        build.append(f'load("{label}", {syms})')
    if loads:
        build.append("")
    build += ['package(default_visibility = ["//visibility:public"])', ""]
    if files:
        build += ["exports_files([" + ", ".join(f'"{f}"' for f in sorted(files)) + "])", ""]
    build.append("\n".join(body).rstrip("\n"))

    extension_lines: List[str] = []
    for repo in sorted(repos & set(EXTENSION_REPOS)):
        module, lines = EXTENSION_REPOS[repo]
        repos = (repos - {repo}) | {module}
        extension_lines += lines
    deps = {r: bazel_deps.get(r, "") for r in repos if r != "rosdistro"}
    for label in loads:
        repo = label.split("//")[0].lstrip("@") if label.startswith("@") else ""
        if repo and repo != "rosdistro" and repo not in other_proxies:
            deps.setdefault(repo, bazel_deps.get(repo, ""))
    module = [COPYRIGHT, "module(", f'    name = "{proxy_name(key)}",', '    version = "0.0.0",', ")", ""]
    module.append("# Libraries have no version here: each distribution's overrides.MODULE.bazel pins")
    module.append("# them exactly. Rule sets state a minimum.")
    pins = {}
    for dep in sorted(deps):
        version = deps[dep]
        if is_pinned_dep(dep):
            module.append(f'bazel_dep(name = "{dep}")')
            if version:
                pins[dep] = version
        else:
            module.append(f'bazel_dep(name = "{dep}", version = "{version}")' if version
                          else f'bazel_dep(name = "{dep}")')
    for dep in sorted(other_proxies):
        module.append(f'bazel_dep(name = "{dep}", version = "0.0.0")')
    if extension_lines:
        module += [""] + extension_lines
    if "rosdistro" in repos:
        module += ["", "# Bridge: rules or targets only the rosdistro module provides so far.",
                   f'bazel_dep(name = "rosdistro", version = "{rosdistro_version}")']
    return Proxy(key, "\n".join(build) + "\n", "\n".join(module) + "\n", sorted(files), bridged, pins)


def has_system_sources(proxy_dir: Path) -> bool:
    """
    Whether a proxy has been split into a subpackage per dependency source
    (bcr/, ubuntu-resolute/, ...; distros/README.md, "Dependency sources").
    Those proxies are maintained by hand until generation learns the split, so
    `write` leaves them alone rather than flattening them back.
    """
    return (proxy_dir / "bcr" / "BUILD.bazel").exists()


def write_proxy(proxy: Proxy, out_dir: Path, cc_dir: Path) -> bool:
    """Write one proxy module; returns whether anything changed."""
    d = out_dir / proxy_name(proxy.key)
    changed = False
    wanted = {"BUILD.bazel": proxy.build, "MODULE.bazel": proxy.module}
    for rel, text in wanted.items():
        path = d / rel
        old = path.read_text() if path.exists() else None
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        recipes_lib.format_bazel_files([path])
        if path.read_text() != old:
            changed = True
    for rel in proxy.files:
        src, dst = cc_dir / rel, d / rel
        if not dst.exists() or dst.read_bytes() != src.read_bytes():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
            changed = True
    # A .bzl copied along by an earlier run whose symbols now come from elsewhere.
    for stale in sorted(d.glob("*.bzl")):
        if stale.name not in proxy.files:
            stale.unlink()
            changed = True
    return changed


# ---------------------------------------------------------------------------
# Inputs from ./modules
# ---------------------------------------------------------------------------


def _version_key(v: str):
    return [(0, int(x)) if x.isdigit() else (1, x) for x in re.split(r"[.\-]", v)]


def latest_modules(modules_dir: Path) -> Dict[str, str]:
    """module name -> latest version directory (skipping 0.0.0 stubs)."""
    latest: Dict[str, str] = {}
    for d in modules_dir.iterdir():
        versions = [v.name for v in d.iterdir() if v.is_dir() and v.name != "0.0.0"] if d.is_dir() else []
        if versions:
            latest[d.name] = max(versions, key=_version_key)
    return latest


def overlay_rosdistro_cc_usage(module_dir: Path) -> Set[str]:
    """The @rosdistro//cc:* targets one module version's overlay refers to."""
    used: Set[str] = set()
    for path in module_dir.glob("overlay/**/*"):
        if path.suffix in (".bazel", ".bzl") or path.name in ("BUILD", "BUILD.bazel"):
            used |= set(re.findall(r'"@rosdistro//cc:([^"]+)"', path.read_text(errors="replace")))
    return {u for u in used if not u.endswith(".bzl")}


def rosdistro_dir(modules_dir: Path) -> Path:
    latest = max((v.name for v in (modules_dir / "rosdistro").iterdir() if v.is_dir()), key=_version_key)
    return modules_dir / "rosdistro" / latest


def fetch_declared_dependencies(
    distro: str, packages: Iterable[str], jobs: int, modules: Set[str],
    fetch: Optional[Callable[[str], Set[str]]] = None,
) -> Dict[str, Set[str]]:
    """
    package -> the dependency names in its released package.xml that no
    module in ./modules provides: rosdep keys, plus the few ROS packages the
    RCR takes from the BCR instead (fastdds, fastcdr, cyclonedds).
    """
    from tools.dev import rosdistro_fetch as rosdistro_lib
    from tools.dev import update_distros

    distribution = rosdistro_lib.fetch_distribution_yaml_at_ref(distro, "master")
    repo_of, urls = update_distros.released_packages(distribution)
    fetch = fetch or update_distros.fetch_package_xml
    wanted = [p for p in packages if p in urls]

    def one(p: str) -> Tuple[str, Set[str]]:
        try:
            return p, {d for d in fetch(urls[p]) if d not in modules}
        except Exception:  # noqa: BLE001 -- a missing package.xml only weakens proposals
            return p, set()

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        return dict(pool.map(one, wanted))


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("propose", help="Propose owners for unowned targets that packages use.")
    p.add_argument("--distro", default="lyrical", help="Distribution whose package.xml files to read.")
    p.add_argument("--packages", nargs="*", help="Only consider these packages (default: every module).")
    p.add_argument("--jobs", type=int, default=32)
    w = sub.add_parser("write", help="Write the proxy modules keys.yaml describes.")
    w.add_argument("--key", action="append", help="Only write these keys (default: all).")
    w.add_argument("--distro", action="append",
                   help="Distributions whose overrides.MODULE.bazel get pins (default: every one with that file).")
    args = parser.parse_args()

    repo_root = Path(os.environ.get("BUILD_WORKSPACE_DIRECTORY", ".")).resolve()
    modules_dir = repo_root / "modules"
    out_dir = repo_root / ROSDEP_DIR
    keys_path = out_dir / KEYS_FILE
    rd = rosdistro_dir(modules_dir)
    cc_dir = rd / "overlay" / "cc"
    parsed = parse_build((cc_dir / "BUILD.bazel").read_text())
    keys = load_keys(keys_path)

    if args.command == "propose":
        latest = latest_modules(modules_dir)
        names = args.packages or [m for m in latest if m not in ("rosdistro", "ros")]
        usage = {m: overlay_rosdistro_cc_usage(modules_dir / m / latest[m]) for m in names if m in latest}
        usage = {m: u for m, u in usage.items() if u}
        declared = fetch_declared_dependencies(args.distro, usage, args.jobs, set(latest))
        owner = owners(keys)
        proposals = propose_owners(usage, declared, parsed.targets, owner, fetch_rosdep_keys())
        used = set().union(*usage.values()) if usage else set()
        for t, (key, _reason) in proposals.items():
            keys.setdefault(key, []).append(t)
        owner = owners(keys)
        unassigned = sorted(t for t in used if t in parsed.targets and t not in owner)
        out_dir.mkdir(parents=True, exist_ok=True)
        keys_path.write_text(render_keys(keys, {t: r for t, (_k, r) in proposals.items()}))
        print(f"proposed owners for {len(proposals)} target(s); {len(unassigned)} used target(s) still unowned")
        for t in unassigned:
            print(f"  unowned: {t}", file=sys.stderr)
        return

    explicit = owners(keys)
    owner, conflicts = claim_closure(explicit, parsed.targets)
    copies = {t: ks for t, ks in conflicts.items()
              if not parsed.targets[t].repos and not parsed.targets[t].local_refs}
    conflicts = {t: ks for t, ks in conflicts.items() if t not in copies}
    for t in sorted(set(owner) - set(explicit)):
        print(f"note: {t} has no owner in {KEYS_FILE}; {owner[t]} takes it because it depends on it",
              file=sys.stderr)
    for t, ks in sorted(conflicts.items()):
        print(f"warning: {t} is needed by {', '.join(sorted(ks))}; assign it in {keys_path}", file=sys.stderr)
    bazel_deps = parse_bazel_deps((rd / "MODULE.bazel").read_text())
    cc_files = {str(p.relative_to(cc_dir)) for p in cc_dir.rglob("*") if p.is_file()}
    pins: Dict[str, str] = {}
    refused: List[str] = []
    for key in sorted(args.key or keys):
        if key not in keys:
            sys.exit(f"error: {key} is not in {keys_path}")
        proxy = build_proxy(key, parsed, owner, bazel_deps, cc_files, rd.name, copies)
        if 'name = "rosdistro"' in proxy.module:
            refused.append(f"{proxy_name(key)}: {', '.join(proxy.bridged) or 'labels or loads from @rosdistro'}")
            continue
        pins.update(proxy.pins)
        if has_system_sources(out_dir / proxy_name(key)):
            print(f"skipped {out_dir / proxy_name(key)}: it has dependency-source subpackages; edit it by hand")
            continue
        changed = write_proxy(proxy, out_dir, cc_dir)
        print(f"{'wrote' if changed else 'unchanged'} {out_dir / proxy_name(key)}")
    distros_dir = repo_root / "distros"
    targets = [distros_dir / d / OVERRIDES_FILE for d in args.distro] if args.distro else \
        sorted(distros_dir.glob(f"*/{OVERRIDES_FILE}"))
    for overrides in targets:
        text, added = update_pins(overrides.read_text() if overrides.exists() else "", pins)
        if added:
            overrides.write_text(text)
            recipes_lib.format_bazel_files([overrides])
            print(f"pinned {', '.join(added)} in {overrides.relative_to(repo_root)}")
    if refused:
        sys.exit("error: not written, because they would depend on the rosdistro module (add a replacement "
                 "to NATIVE_REPLACEMENTS, EXTENSION_REPOS or ROSDISTRO_COPIES):\n"
                 + "\n".join(f"  {r}" for r in refused))


if __name__ == "__main__":
    main()
