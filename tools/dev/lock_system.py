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

Either format may name the root filesystem tests run inside and images start
from: `rootfs` (a tarball per architecture, `url` and `sha256`) or
`base_image` (`registry`, `repository`, `tag`: a multi-architecture image,
locked to its digest and each architecture's layers). `test_packages` (also in
`packages`) are installed on top of it for tests.
"""

import argparse
import gzip
import hashlib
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


def _parse_rpm_requirement(name: str) -> Optional[str]:
    """
    The capability a `Requires` entry names, or None for one that is left out
    of the closure: rpm's own rpmlib() features, and rich (boolean)
    dependencies other than a version range. Fedora and RHEL write a range as
    `(python3.14dist(pluggy) < 2~~ with python3.14dist(pluggy) >= 1.5)`: both
    sides name one capability, which is what has to be installed. Conditional
    forms (`if`, `unless`, `or`, `without`) are not evaluated.
    """
    if name.startswith("rpmlib("):
        return None
    if not name.startswith("("):
        return name
    if not name.endswith(")"):
        return None
    sides = name[1:-1].split(" with ")
    if len(sides) < 2:
        return None
    capabilities = set()
    for side in sides:
        tokens = side.split()
        # `capability` or `capability <op> <version>`, nothing else.
        if len(tokens) not in (1, 3) or tokens[0].startswith("(") or (len(tokens) == 3 and not re.fullmatch(r"[<>=]+", tokens[1])):
            return None
        capabilities.add(tokens[0])
    return capabilities.pop() if len(capabilities) == 1 else None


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
        parsed_requires = [r for raw in requires if (r := _parse_rpm_requirement(raw))]
        packages.append(Package(
            name=pkg.findtext(f"{_COMMON}name"), version=version, arch=arch, urls=urls,
            sha256=checksum.text if checksum.get("type") == "sha256" else "",
            depends=[[r] for r in dict.fromkeys(parsed_requires)],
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


def render_lock(manifest: dict, closures: Dict[str, Dict[str, Package]],
                base_image: Optional[dict] = None, rootfs: Optional[Dict[str, dict]] = None,
                protoc: Optional[dict] = None) -> str:
    test_packages = sorted(manifest.get("test_packages") or [])
    unknown = [p for p in test_packages if p not in manifest["packages"]]
    if unknown:
        raise ValueError(f"test_packages must also be listed in packages: {', '.join(unknown)}")
    resolved_roots: Dict[str, str] = {}
    for closure in closures.values():
        providers: Dict[str, str] = {}
        for n, p in sorted(closure.items()):
            for virtual in p.provides:
                providers.setdefault(virtual, n)
        for r in manifest["packages"]:
            if r not in closure and r in providers:
                resolved_roots[r] = providers[r]

    lock = {
        "version": LOCK_VERSION,
        "format": manifest.get("format", "apt"),
        "roots": sorted(manifest["packages"]),
        "resolved_roots": dict(sorted(resolved_roots.items())),
        # The base root filesystem tests run inside, per architecture: a
        # tarball ({"url", "sha256"}) or a base image's layers ({"layers": [...]}).
        "rootfs": rootfs if rootfs is not None else (manifest.get("rootfs") or {}),
        # The registry image (pinned by digest) that images build on, if any;
        # without one they start from the rootfs tarball.
        "base_image": base_image or {},
        # Packages (in `packages`) installed, with their dependency closure, on
        # top of the root filesystem for tests, e.g. the python3 that a
        # `#!/usr/bin/env python3` test starts with.
        "test_packages": test_packages,
        # The package (in `packages`) holding static qemu-user binaries, for running
        # a foreign architecture's root filesystem.
        "qemu": manifest.get("qemu", ""),
        # The prebuilt protoc matching the source's libprotobuf ({"version",
        # "archives": {cpu: {"url", "sha256"}}}), if the source locks protobuf.
        "protoc": protoc or {},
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


# ---------------------------------------------------------------------------
# protoc: generated protobuf C++ has to match the libprotobuf it links, so each
# source gets the upstream prebuilt protoc of its own protobuf version.
# ---------------------------------------------------------------------------

PROTOBUF_DEV_PACKAGES = ("libprotobuf-dev", "protobuf-devel")
PROTOC_RELEASES = "https://github.com/protocolbuffers/protobuf/releases/download"
# Bazel CPU name -> the architecture in protoc's release archive names.
PROTOC_ARCHS = {"x86_64": "x86_64", "aarch64": "aarch_64"}


def protoc_release(package_version: str) -> str:
    """
    The protoc release for a distribution's libprotobuf package version.
    Protobuf dropped the leading major from protoc at 3.20 (3.21.12 is protoc
    21.12, 6.33.5 is protoc 33.5); 3.19.6 and older are released under the
    full version.
    """
    upstream = _split_version(package_version)[1]
    m = re.match(r"(\d+)\.(\d+)(?:\.(\d+))?", upstream)
    if not m:
        raise ValueError(f"can't read a protobuf version from {package_version!r}")
    major, minor, patch = int(m.group(1)), int(m.group(2)), m.group(3)
    if major == 3 and minor < 20:
        return ".".join(x for x in (str(major), str(minor), patch) if x is not None)
    return ".".join(x for x in (str(minor), patch) if x is not None)


def protobuf_version(closures: Dict[str, Dict[str, "Package"]]) -> Optional[str]:
    """The libprotobuf development package's version, if the source locks one."""
    versions = {p.version for closure in closures.values() for n, p in closure.items() if n in PROTOBUF_DEV_PACKAGES}
    if len(versions) > 1:
        raise ValueError(f"architectures disagree on the protobuf version: {sorted(versions)}")
    return versions.pop() if versions else None


def lock_protoc(package_version: str, fetch: Callable[[str], bytes]) -> dict:
    release = protoc_release(package_version)
    archives = {}
    for cpu, arch in sorted(PROTOC_ARCHS.items()):
        url = f"{PROTOC_RELEASES}/v{release}/protoc-{release}-linux-{arch}.zip"
        archives[cpu] = {"url": url, "sha256": hashlib.sha256(fetch(url)).hexdigest()}
    return {"version": release, "archives": archives}


# ---------------------------------------------------------------------------
# Base images: a source's `base_image` (a registry image, by tag) is locked to
# its index digest and, per architecture, the layer blobs that make up its
# root filesystem (which tests run inside; images build on the image itself).

_INDEX_TYPES = (
    "application/vnd.oci.image.index.v1+json",
    "application/vnd.docker.distribution.manifest.list.v2+json",
)
_MANIFEST_TYPES = (
    "application/vnd.oci.image.manifest.v1+json",
    "application/vnd.docker.distribution.manifest.v2+json",
)
# Lock architecture names (Debian's or rpm's) -> OCI architecture.
_OCI_ARCH = {"amd64": "amd64", "x86_64": "amd64", "arm64": "arm64", "aarch64": "arm64"}


def registry_host(registry: str) -> str:
    """The host serving a registry's API (Docker Hub's isn't docker.io)."""
    return "registry-1.docker.io" if registry in ("docker.io", "index.docker.io") else registry


def parse_bearer_challenge(header: str) -> Optional[Dict[str, str]]:
    """{realm, service, scope} from a `WWW-Authenticate: Bearer ...` header, or None."""
    if not header.lower().startswith("bearer "):
        return None
    return dict(re.findall(r'(\w+)="([^"]*)"', header))


class Registry:
    """Just enough of the OCI distribution API for anonymous pulls."""

    def __init__(self, registry: str, repository: str):
        self.host = registry_host(registry)
        self.repository = repository
        self.auth: Optional[Dict[str, str]] = None
        self._token: Optional[str] = None

    def url(self, kind: str, ref: str) -> str:
        return f"https://{self.host}/v2/{self.repository}/{kind}/{ref}"

    def get(self, kind: str, ref: str, accept: Iterable[str] = ()) -> requests.Response:
        headers = {"Accept": ", ".join(accept)} if accept else {}
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        r = requests.get(self.url(kind, ref), headers=headers, timeout=600)
        if r.status_code == 401 and not self._token:
            self.auth = parse_bearer_challenge(r.headers.get("WWW-Authenticate", ""))
            if not self.auth:
                r.raise_for_status()
            params = {k: v for k, v in self.auth.items() if k in ("service", "scope")}
            t = requests.get(self.auth["realm"], params=params, timeout=600)
            t.raise_for_status()
            body = t.json()
            self._token = body.get("token") or body.get("access_token")
            return self.get(kind, ref, accept)
        r.raise_for_status()
        return r


def lock_base_image(spec: dict, archs: Iterable[str]) -> Tuple[dict, Dict[str, dict]]:
    """
    Locks `base_image` ({registry, repository, tag}) to its index digest, and
    each of `archs` to the layers of that architecture's image. Returns the
    locked image ({registry, repository, tag, digest[, auth]}) and the root
    filesystem per architecture ({"layers": [{urls, sha256, media_type}]}).
    """
    reg = Registry(spec["registry"], spec["repository"])
    r = reg.get("manifests", str(spec.get("tag", "latest")), _INDEX_TYPES + _MANIFEST_TYPES)
    digest = "sha256:" + hashlib.sha256(r.content).hexdigest()
    index = r.json()
    if index.get("mediaType", r.headers.get("Content-Type", "")).split(";")[0] not in _INDEX_TYPES:
        raise ValueError(f"{spec['repository']}:{spec.get('tag')} is not a multi-architecture image index")
    rootfs = {}
    for arch in archs:
        want = _OCI_ARCH[arch]
        entries = [m for m in index["manifests"]
                   if m.get("platform", {}).get("os") == "linux" and m.get("platform", {}).get("architecture") == want]
        if not entries:
            raise ValueError(f"{spec['repository']}@{digest} has no linux/{want} image")
        manifest = reg.get("manifests", entries[0]["digest"], _MANIFEST_TYPES).json()
        rootfs[arch] = {"layers": [
            {
                "urls": [reg.url("blobs", layer["digest"])],
                "sha256": layer["digest"].split(":", 1)[1],
                "media_type": layer["mediaType"],
            }
            for layer in manifest["layers"]
        ]}
    image = {k: spec[k] for k in ("registry", "repository") if k in spec}
    image["tag"] = str(spec.get("tag", "latest"))
    image["digest"] = digest
    if reg.auth:
        image["auth"] = {k: reg.auth[k] for k in ("realm", "service", "scope") if k in reg.auth}
    return image, rootfs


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
        if not manifest.get("packages"):
            # A root filesystem only (a base image to run closures in).
            closures[arch] = {}
            continue
        packages = fetch_apt(manifest, arch) if fmt == "apt" else fetch_rpm(manifest, arch)
        index = Index(packages, compare_versions if fmt == "apt" else compare_evr)
        closure, missing = resolve(index, list(manifest["packages"]))
        closures[arch] = closure
        problems += [f"{arch}: nothing provides {m}" for m in missing]
    problems += check_python(manifest, closures)
    base_image, rootfs = None, None
    if manifest.get("base_image"):
        if manifest.get("rootfs"):
            raise ValueError(f"{path}: set `rootfs` or `base_image`, not both")
        base_image, rootfs = lock_base_image(manifest["base_image"], sorted(manifest["archs"]))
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
    protobuf = protobuf_version(closures)
    protoc = lock_protoc(protobuf, _get) if protobuf else None
    return render_lock(manifest, closures, base_image, rootfs, protoc), problems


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
