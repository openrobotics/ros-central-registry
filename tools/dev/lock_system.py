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
Lock the system packages a rosdep dependency source uses (distros/README.md,
"Dependency sources and packaging").

    bazel run //tools/dev:lock_system                          # everything
    bazel run //tools/dev:lock_system -- ubuntu-resolute       # one source
    bazel run //tools/dev:lock_system -- lyrical               # one distribution's pip_ros

Reads distros/rosdep/rosdep/platforms/<source>.yaml, which names the package
archive (an apt snapshot, or rpm repositories), the architectures and the
packages the rosdep proxies need, and writes <source>.lock.json next to it:
every package in the dependency closure, per architecture, with its version,
download URLs and sha256. The @rosdep module's `system_packages` extension reads the lock
file, so builds never resolve anything against a live archive; moving to a
newer archive is a reviewable change to the manifest and the lock file.

Each manifest also names the Python minor version the source ships
(`python`, checked against the locked interpreter package) and the Python
packages rosdep says to take from pip on that source (`pip_packages`), which
are locked with uv for that Python version into <source>.pip.txt.

A distribution's distros/<distro>/pyproject.toml (the Python requirements the
`bcr` dependency source takes from pip) is locked the same way, into
distros/<distro>/requirements.txt, for every Python version it supports.

Two formats:

  apt  `snapshot`, `archs` (Debian arch -> archive URL, `{snapshot}` expanded),
       `suites`, `components`, `packages`.
  rpm  `archs` (rpm arch names), `repos` (each a `url` with `{arch}` expanded,
       and optionally `koji`, a Koji packages URL whose per-build paths never
       change, tried before the repository), `packages`.
"""

import argparse
import gzip
import json
import lzma
import os
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Tuple

import requests
import yaml
import zstandard

PLATFORMS_DIR = Path("distros") / "rosdep" / "rosdep" / "platforms"
DISTROS_DIR = Path("distros")
LOCK_VERSION = 2
# Packages that carry the distribution's Python interpreter version.
PYTHON_PACKAGES = ("python3", "python3-minimal")


# ---------------------------------------------------------------------------
# Version comparison
# ---------------------------------------------------------------------------


def _order(c: str) -> int:
    if c == "~":
        return -1
    if c.isalpha():
        return ord(c)
    return ord(c) + 256


def _compare_fragment(a: str, b: str) -> int:
    i = j = 0
    while i < len(a) or j < len(b):
        # Non-digit prefix, compared character by character.
        while (i < len(a) and not a[i].isdigit()) or (j < len(b) and not b[j].isdigit()):
            ac = _order(a[i]) if i < len(a) and not a[i].isdigit() else 0
            bc = _order(b[j]) if j < len(b) and not b[j].isdigit() else 0
            if ac != bc:
                return -1 if ac < bc else 1
            if i < len(a) and not a[i].isdigit():
                i += 1
            if j < len(b) and not b[j].isdigit():
                j += 1
        # Digit run, compared numerically.
        si = i
        while i < len(a) and a[i].isdigit():
            i += 1
        sj = j
        while j < len(b) and b[j].isdigit():
            j += 1
        an, bn = int(a[si:i] or 0), int(b[sj:j] or 0)
        if an != bn:
            return -1 if an < bn else 1
    return 0


def _split_version(v: str) -> Tuple[int, str, str]:
    epoch = 0
    if ":" in v:
        e, v = v.split(":", 1)
        epoch = int(e)
    upstream, _, revision = v.rpartition("-") if "-" in v else (v, "", "0")
    return epoch, upstream, revision


def compare_versions(a: str, b: str) -> int:
    """Compare two Debian versions like dpkg --compare-versions: -1, 0 or 1."""
    ea, ua, ra = _split_version(a)
    eb, ub, rb = _split_version(b)
    if ea != eb:
        return -1 if ea < eb else 1
    return _compare_fragment(ua, ub) or _compare_fragment(ra, rb)


_RPM_SEGMENT = re.compile(r"~|\^|[A-Za-z]+|[0-9]+")


def rpmvercmp(a: str, b: str) -> int:
    """rpm's version segment comparison (rpmvercmp): -1, 0 or 1."""
    if a == b:
        return 0
    sa, sb = _RPM_SEGMENT.findall(a), _RPM_SEGMENT.findall(b)
    while sa or sb:
        x = sa.pop(0) if sa else None
        y = sb.pop(0) if sb else None
        if x == "~" or y == "~":  # tilde sorts before everything, even the end
            if x != y:
                return -1 if x == "~" else 1
            continue
        if x == "^" or y == "^":  # caret sorts after the end, before anything else
            if x is None:
                return -1
            if y is None:
                return 1
            if x != y:
                return -1 if x == "^" else 1
            continue
        if x is None or y is None:
            return -1 if x is None else 1
        if x.isdigit() != y.isdigit():  # numbers sort after letters
            return 1 if x.isdigit() else -1
        if x.isdigit():
            xi, yi = int(x), int(y)
            if xi != yi:
                return -1 if xi < yi else 1
        elif x != y:
            return -1 if x < y else 1
    return 0


def compare_evr(a: str, b: str) -> int:
    """Compare two rpm [epoch:]version-release strings: -1, 0 or 1."""
    ea, va, ra = _split_version(a)
    eb, vb, rb = _split_version(b)
    if ea != eb:
        return -1 if ea < eb else 1
    return rpmvercmp(va, vb) or rpmvercmp(ra, rb)


# ---------------------------------------------------------------------------
# Package indexes
# ---------------------------------------------------------------------------


@dataclass
class Package:
    name: str
    version: str
    arch: str
    urls: List[str]
    sha256: str
    depends: List[List[str]] = field(default_factory=list)  # clauses of alternatives
    provides: List[str] = field(default_factory=list)


def _names(field_value: str) -> List[List[str]]:
    """'a (>= 1) | b:any, c' -> [['a', 'b'], ['c']]; version constraints are dropped."""
    clauses = []
    for clause in field_value.split(","):
        alts = []
        for alt in clause.split("|"):
            name = alt.strip().split(" ", 1)[0].split("(", 1)[0].strip()
            name = name.split(":", 1)[0]
            if name:
                alts.append(name)
        if alts:
            clauses.append(alts)
    return clauses


def parse_packages(text: str, base_url: str = "") -> List[Package]:
    """Parse an apt Packages index."""
    packages = []
    for paragraph in text.split("\n\n"):
        fields: Dict[str, str] = {}
        key = None
        for line in paragraph.splitlines():
            if line.startswith((" ", "\t")) and key:
                fields[key] += "\n" + line.strip()
            elif ":" in line:
                key, _, value = line.partition(":")
                fields[key] = value.strip()
        if "Package" not in fields or "Filename" not in fields:
            continue
        depends = _names(fields.get("Pre-Depends", "")) + _names(fields.get("Depends", ""))
        packages.append(Package(
            name=fields["Package"], version=fields["Version"], arch=fields.get("Architecture", ""),
            urls=[f"{base_url.rstrip('/')}/{fields['Filename']}"], sha256=fields.get("SHA256", ""),
            depends=depends, provides=[alts[0] for alts in _names(fields.get("Provides", ""))],
        ))
    return packages


_COMMON = "{http://linux.duke.edu/metadata/common}"
_RPM = "{http://linux.duke.edu/metadata/rpm}"


def _skip_requirement(name: str) -> bool:
    # rpmlib() features are rpm's own; rich (boolean) dependencies are left out
    # of the closure rather than half-evaluated.
    return name.startswith(("rpmlib(", "("))


def koji_url(koji: str, sourcerpm: str, arch: str, filename: str) -> Optional[str]:
    """The permanent Koji URL of a binary rpm, from its source rpm's name-version-release."""
    m = re.match(r"^(.+)-([^-]+)-([^-]+)\.src\.rpm$", sourcerpm)
    if not m:
        return None
    name, version, release = m.groups()
    return f"{koji.rstrip('/')}/{name}/{version}/{release}/{arch}/{os.path.basename(filename)}"


def parse_primary(xml: bytes, base_url: str, archs: Iterable[str], koji: Optional[str] = None) -> List[Package]:
    """Parse an rpm repository's primary.xml, keeping packages for `archs` (plus noarch)."""
    wanted = set(archs) | {"noarch"}
    packages = []
    for pkg in ET.fromstring(xml).iter(f"{_COMMON}package"):
        arch = pkg.findtext(f"{_COMMON}arch")
        if arch not in wanted:
            continue
        v = pkg.find(f"{_COMMON}version")
        epoch = v.get("epoch", "0")
        version = (f"{epoch}:" if epoch not in ("", "0") else "") + f"{v.get('ver')}-{v.get('rel')}"
        href = pkg.find(f"{_COMMON}location").get("href")
        fmt = pkg.find(f"{_COMMON}format")
        provides_el, requires_el = fmt.find(f"{_RPM}provides"), fmt.find(f"{_RPM}requires")
        provides = [e.get("name") for e in provides_el] if provides_el is not None else []
        provides += [f.text for f in fmt.iter(f"{_COMMON}file") if f.text]
        requires = [e.get("name") for e in requires_el] if requires_el is not None else []
        urls = [f"{base_url.rstrip('/')}/{href}"]
        if koji:
            permanent = koji_url(koji, fmt.findtext(f"{_RPM}sourcerpm") or "", arch, href)
            if permanent:
                urls.insert(0, permanent)
        checksum = pkg.find(f"{_COMMON}checksum")
        packages.append(Package(
            name=pkg.findtext(f"{_COMMON}name"), version=version, arch=arch, urls=urls,
            sha256=checksum.text if checksum.get("type") == "sha256" else "",
            depends=[[r] for r in dict.fromkeys(requires) if not _skip_requirement(r)],
            provides=provides,
        ))
    return packages


class Index:
    """The newest version of every package across a set of indexes."""

    def __init__(self, packages: Iterable[Package], compare: Callable[[str, str], int] = compare_versions):
        self.packages: Dict[str, Package] = {}
        self.providers: Dict[str, List[str]] = {}
        for p in packages:
            old = self.packages.get(p.name)
            if old is None or compare(p.version, old.version) > 0:
                self.packages[p.name] = p
        for p in self.packages.values():
            for virtual in p.provides:
                self.providers.setdefault(virtual, []).append(p.name)

    def find(self, name: str, chosen: Dict[str, Package]) -> Optional[Package]:
        if name in self.packages:
            return self.packages[name]
        providers = sorted(set(self.providers.get(name, [])), key=lambda n: (len(n), n))
        for provider in providers:  # prefer a provider that is already in the closure
            if provider in chosen:
                return chosen[provider]
        return self.packages[providers[0]] if providers else None


def resolve(index: Index, roots: List[str]) -> Tuple[Dict[str, Package], List[str]]:
    """
    The dependency closure of `roots`. For each clause the first alternative
    the index can satisfy is taken. Returns the closure and the names that
    couldn't be found (a missing root, or a clause with no installable
    alternative).
    """
    chosen: Dict[str, Package] = {}
    missing: List[str] = []
    queue = [[r] for r in roots]
    while queue:
        alts = queue.pop(0)
        pkg = None
        for alt in alts:
            pkg = index.find(alt, chosen)
            if pkg:
                break
        if pkg is None:
            missing.append(" | ".join(alts))
            continue
        if pkg.name in chosen:
            continue
        chosen[pkg.name] = pkg
        queue.extend(pkg.depends)
    return chosen, missing


def resolved_depends(pkg: Package, closure: Dict[str, Package]) -> List[str]:
    """The closure packages that satisfy each of `pkg`'s dependency clauses."""
    providers: Dict[str, str] = {}
    for n, p in sorted(closure.items()):
        for virtual in p.provides:
            providers.setdefault(virtual, n)
    out = set()
    for alts in pkg.depends:
        for alt in alts:
            match = alt if alt in closure else providers.get(alt)
            if match:
                out.add(match)
                break
    out.discard(pkg.name)
    return sorted(out)


def render_lock(manifest: dict, closures: Dict[str, Dict[str, Package]]) -> str:
    test_packages = sorted(manifest.get("test_packages") or [])
    unknown = [p for p in test_packages if p not in manifest["packages"]]
    if unknown:
        raise ValueError(f"test_packages must also be listed in packages: {', '.join(unknown)}")
    lock = {
        "version": LOCK_VERSION,
        "format": manifest.get("format", "apt"),
        "roots": sorted(manifest["packages"]),
        # The base root filesystem tests run inside, per architecture: {"url", "sha256"}.
        "rootfs": manifest.get("rootfs") or {},
        # Packages (in `packages`) installed, with their dependency closure, on
        # top of the root filesystem for tests, e.g. the python3 that a
        # `#!/usr/bin/env python3` test starts with.
        "test_packages": test_packages,
        # The package (in `packages`) holding static qemu-user binaries, for running
        # a foreign architecture's root filesystem.
        "qemu": manifest.get("qemu", ""),
        "packages": {
            arch: {
                name: {
                    "version": p.version,
                    "urls": p.urls,
                    "sha256": p.sha256,
                    "depends": resolved_depends(p, closure),
                }
                for name, p in sorted(closure.items())
            }
            for arch, closure in sorted(closures.items())
        },
    }
    return json.dumps(lock, indent=2) + "\n"


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def _get(url: str) -> bytes:
    r = requests.get(url, timeout=600)
    r.raise_for_status()
    return r.content


def _decompress(name: str, data: bytes) -> bytes:
    if name.endswith(".zst"):
        return zstandard.ZstdDecompressor().decompressobj().decompress(data)
    if name.endswith(".xz"):
        return lzma.decompress(data)
    if name.endswith(".gz"):
        return gzip.decompress(data)
    return data


def fetch_apt(manifest: dict, arch: str) -> List[Package]:
    base = manifest["archs"][arch].format(snapshot=manifest["snapshot"])
    packages: List[Package] = []
    for suite in manifest["suites"]:
        for component in manifest["components"]:
            url = f"{base}/dists/{suite}/{component}/binary-{arch}/Packages.xz"
            packages += parse_packages(lzma.decompress(_get(url)).decode("utf-8"), base)
    return packages


def primary_href(repomd: bytes) -> str:
    root = ET.fromstring(repomd)
    for data in root.iter("{http://linux.duke.edu/metadata/repo}data"):
        if data.get("type") == "primary":
            return data.find("{http://linux.duke.edu/metadata/repo}location").get("href")
    raise ValueError("repomd.xml has no primary data")


def fetch_rpm(manifest: dict, arch: str) -> List[Package]:
    packages: List[Package] = []
    for repo in manifest["repos"]:
        base = repo["url"].format(arch=arch)
        href = primary_href(_get(f"{base}/repodata/repomd.xml"))
        packages += parse_primary(_decompress(href, _get(f"{base}/{href}")), base, [arch], repo.get("koji"))
    return packages


def python_minor(version: str) -> str:
    """'3.14.3-0ubuntu2' or '3.12.16-3.el10_3' -> '3.14' / '3.12'."""
    m = re.match(r"^(?:\d+:)?(\d+\.\d+)", version)
    return m.group(1) if m else ""


def check_python(manifest: dict, closures: Dict[str, Dict[str, Package]]) -> List[str]:
    """Problems if the manifest's `python` doesn't match the interpreter package in the lock."""
    wanted = str(manifest.get("python", ""))
    if not wanted:
        return []
    problems = []
    for arch, closure in sorted(closures.items()):
        found = next((python_minor(closure[p].version) for p in PYTHON_PACKAGES if p in closure), "")
        if found and found != wanted:
            problems.append(f"{arch}: manifest says python {wanted}, but the archive's python3 is {found}")
    return problems


def uv_binary() -> str:
    """The hermetic uv from rules_python, passed in by the py_binary (see BUILD.bazel)."""
    location = os.environ.get("UV_RLOCATION")
    if location:
        from python.runfiles import runfiles
        path = runfiles.Create().Rlocation(location)
        if path and os.path.exists(path):
            return path
    return "uv"


def uv_compile(src: Path, out: Path, python: str, command: str) -> None:
    """`uv pip compile` with hashes, for every platform, for `python` and newer."""
    subprocess.run(
        [uv_binary(), "pip", "compile", str(src), "--output-file", str(out), "--universal", "--generate-hashes",
         "--python-version", python, "--custom-compile-command", command, "--quiet"],
        check=True,
    )


def render_pip_in(packages: List[str]) -> str:
    return "".join(f"{p}\n" for p in sorted(set(packages), key=str.lower))


def lock_platform(path: Path) -> Tuple[str, List[str]]:
    manifest = yaml.safe_load(path.read_text())
    fmt = manifest.get("format", "apt")
    if fmt not in ("apt", "rpm"):
        raise ValueError(f"{path}: unknown format {fmt!r}")
    closures: Dict[str, Dict[str, Package]] = {}
    problems: List[str] = []
    for arch in sorted(manifest["archs"]):
        packages = fetch_apt(manifest, arch) if fmt == "apt" else fetch_rpm(manifest, arch)
        index = Index(packages, compare_versions if fmt == "apt" else compare_evr)
        closure, missing = resolve(index, list(manifest["packages"]))
        closures[arch] = closure
        problems += [f"{arch}: nothing provides {m}" for m in missing]
    problems += check_python(manifest, closures)
    pip_packages = manifest.get("pip_packages") or []
    pip_lock = path.with_name(path.stem + ".pip.txt")
    if pip_packages:
        if not manifest.get("python"):
            problems.append("pip_packages needs `python`")
        else:
            with tempfile.TemporaryDirectory() as d:
                src = Path(d) / f"{path.stem}.pip.in"
                src.write_text(render_pip_in(pip_packages))
                uv_compile(src, pip_lock, str(manifest["python"]), f"bazel run //tools/dev:lock_system -- {path.stem}")
    elif pip_lock.exists():
        pip_lock.unlink()
    return render_lock(manifest, closures), problems


def lock_distro(pyproject: Path, repo_root: Path) -> Path:
    """Lock a distribution's pyproject.toml into requirements.txt next to it, for every supported Python."""
    out = pyproject.with_name("requirements.txt")
    minimum = re.search(r'requires-python\s*=\s*">=\s*(\d+\.\d+)', pyproject.read_text())
    uv_compile(pyproject, out, minimum.group(1) if minimum else "3.11",
               f"bazel run //tools/dev:lock_system -- {pyproject.parent.name}")
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("sources", nargs="*",
                        help="Dependency sources and/or distributions to lock (default: all).")
    args = parser.parse_args()
    repo_root = Path(os.environ.get("BUILD_WORKSPACE_DIRECTORY", ".")).resolve()
    platforms = repo_root / PLATFORMS_DIR
    manifests = sorted(platforms.glob("*.yaml"))
    pyprojects = sorted(p for p in (repo_root / DISTROS_DIR).glob("*/pyproject.toml") if "[project]" in p.read_text())
    if args.sources:
        manifests = [m for m in manifests if m.stem in args.sources]
        pyprojects = [p for p in pyprojects if p.parent.name in args.sources]
        unknown = set(args.sources) - {m.stem for m in manifests} - {p.parent.name for p in pyprojects}
        if unknown:
            parser.error(f"{', '.join(sorted(unknown))}: neither a manifest in {platforms} nor a distribution")
    for pyproject in pyprojects:
        out = lock_distro(pyproject, repo_root)
        print(f"{pyproject.parent.name}: pip_ros -> {out.relative_to(repo_root)}")
    failed = False
    for manifest in manifests:
        text, problems = lock_platform(manifest)
        lock = manifest.with_suffix(".lock.json")
        lock.write_text(text)
        count = sum(len(v) for v in json.loads(text)["packages"].values())
        print(f"{manifest.stem}: {count} packages -> {lock.relative_to(repo_root)}")
        for p in problems:
            print(f"  {p}")
        failed |= bool(problems)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
