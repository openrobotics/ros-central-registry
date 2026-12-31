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
Fetch and parse upstream ros/rosdistro release data directly -- no
rosdep/rosdistro/rosinstall_generator dependency. Those libraries exist
mainly to resolve historical dated releases through a distribution-cache
mechanism that has a known caching bug for exactly this use case; reading
distribution.yaml straight from the tag sidesteps it entirely (see
docs/source/design_choices.rst).

distribution.yaml supplies each released repository, its release version
and its upstream source URL; the packages themselves are found by scanning
the repository's source archive for package.xml markers.
"""

import io
import os
import posixpath
import re
import subprocess
import tarfile
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Set, Tuple
from xml.etree import ElementTree

import requests
import yaml

# Packages that get "<distro>.<date>" as their version instead of their real
# upstream release version, so users can import them by release date.
DATE_VERSIONED_PACKAGES = {
    "rosdistro", "ros", "ros_core", "ros_base", "desktop", "desktop_full",
    "simulation", "perception",
}

# ROS packages whose name masks a BCR package.
IGNORED_PACKAGES = {"cyclonedds", "fastcdr", "fastdds"}

# Dependency names that can't be resolved to a ROS package or a Bazel dep
# and are skipped entirely (ported from the legacy rosdep-based pipeline's
# hand-tuned skip-list -- these are apt/system package names or packages
# with no Bazel equivalent, not something derivable from distribution.yaml).
FORBIDDEN_DEPS = {
    "python3-catkin-pkg-modules", "python3-vcstool", "python3-rospkg-modules",
    "python3-rosdistro-modules", "ros_ign_bridge", "ros_ign_gazebo",
    "action_tutorials_interfaces", "gazebo_ros_pkgs", "pybind11_json_vendor",
    "actionlib_msgs",
}

# Extra dependencies hand-added to make the IDL generator pipeline work in Bazel.
EXTRA_PACKAGE_DEPS = {
    "rosidl_generator_c": {"rosidl_runtime_c"},
    "rosidl_typesupport_cpp": {"rosidl_generator_cpp"},
    # The generated C++ FastRTPS typesupport calls the generated C FastRTPS
    # typesupport's has_buffer_fields_*() helper for the same interface.
    # Upstream CMake gets that target implicitly from the same
    # rosidl_generate_interfaces() call; our aspect needs the module visible.
    "rosidl_typesupport_fastrtps_cpp": {"rosidl_typesupport_fastrtps_c"},
    "rosidl_core_generators": {
        "rosidl_adapter", "rosidl_adapter_proto",
        "rosidl_generator_type_description",
        "rosidl_typesupport_protobuf_c", "rosidl_typesupport_protobuf_cpp",
    },
}

_PROTOBUF_TARBALL_URL = (
    "https://github.com/eclipse-ecal/rosidl_typesupport_protobuf/archive/"
    "e3de421144f1dd080f234a8a03a2de90bf31314f.tar.gz"
)


@dataclass
class PackageSource:
    """A hand-pinned package that isn't part of any rosdistro release."""
    version: str
    url: str
    dependencies: Optional[Set[str]] = None


# The e-cal/rosidl_typesupport_protobuf project isn't part of any rosdistro
# release -- it enables ROS-message-to-.proto conversion and is hand-pinned
# to a specific upstream commit, with hand-specified dependencies (its
# package.xml files aren't fetched/parsed the way regular packages are).
EXTRA_PACKAGES: Dict[str, PackageSource] = {
    "rosidl_adapter_proto": PackageSource(
        version="1.0.0", url=_PROTOBUF_TARBALL_URL,
        dependencies={
            "ament_cmake_pytest", "ament_cmake", "rosidl_cli", "rosidl_cmake",
            "rosidl_parser", "rosidl_pycommon",
        },
    ),
    "rosidl_typesupport_protobuf": PackageSource(
        version="1.0.0", url=_PROTOBUF_TARBALL_URL,
        dependencies={
            "ament_cmake", "rosidl_generator_c", "rosidl_pycommon",
            "rosidl_runtime_c",
        },
    ),
    "rosidl_typesupport_protobuf_c": PackageSource(
        version="1.0.0", url=_PROTOBUF_TARBALL_URL,
        dependencies={
            "ament_cmake_gtest", "ament_cmake", "rmw", "rosidl_adapter_proto",
            "rosidl_cmake", "rosidl_generator_cpp", "rosidl_parser",
            "rosidl_pycommon", "rosidl_runtime_c", "rosidl_runtime_cpp",
            "rosidl_typesupport_interface", "rosidl_typesupport_protobuf",
            "rosidl_typesupport_introspection_cpp",
        },
    ),
    "rosidl_typesupport_protobuf_cpp": PackageSource(
        version="1.0.0", url=_PROTOBUF_TARBALL_URL,
        dependencies={
            "ament_cmake_gtest", "ament_cmake", "rmw", "rosidl_adapter_proto",
            "rosidl_cmake", "rosidl_generator_cpp", "rosidl_parser",
            "rosidl_pycommon", "rosidl_runtime_cpp",
            "rosidl_typesupport_interface", "rosidl_typesupport_protobuf",
        },
    ),
}


def fetch_distribution_yaml(distro: str, date: str) -> dict:
    """
    Fetch and parse distribution.yaml for a specific dated tag directly
    from the official ros/rosdistro repo -- no rosdistro/rosinstall_generator
    library, no distribution-cache indirection.
    """
    url = f"https://raw.githubusercontent.com/ros/rosdistro/{distro}/{date}/{distro}/distribution.yaml"
    response = requests.get(url, timeout=60)
    response.raise_for_status()
    return yaml.safe_load(response.text)


# Every dependency tag defined by REP 149 (package.xml format 3), plus the
# legacy format-1 run_depend. doc_depend is included too, so the deps
# needed to eventually build package documentation from Bazel are declared
# up front. Dropping any of these silently produces a MODULE.bazel missing
# bazel_deps the package's BUILD files load -- e.g. every interface package
# declares rosidl_default_generators (and ament_cmake) as a
# buildtool_depend, not a build_depend.
PACKAGE_XML_DEPEND_TAGS = frozenset({
    "build_depend",
    "build_export_depend",
    "buildtool_depend",
    "buildtool_export_depend",
    "depend",
    "doc_depend",
    "exec_depend",
    "run_depend",
    "test_depend",
})


def parse_package_xml_dependencies(package_xml: str) -> Set[str]:
    """
    Returns every dependency name declared in a package.xml document via
    any of PACKAGE_XML_DEPEND_TAGS whose `condition` attribute (REP 149)
    holds for a ROS 2 / Python 3 build (see evaluate_condition). Names are
    expected to be filtered by the caller against the set of
    actually-resolved ROS packages.
    """
    root = ElementTree.fromstring(package_xml)
    return {
        el.text.strip() for el in root
        if el.tag in PACKAGE_XML_DEPEND_TAGS and el.text and evaluate_condition(el.get("condition"))
    }


# The REP 149 condition variables a bootstrap knows the value of.
CONDITION_VARIABLES = {"ROS_VERSION": "2", "ROS_PYTHON_VERSION": "3"}

_CONDITION_TOKEN_RE = re.compile(r"\s*(==|!=|>=|<=|>|<|\(|\)|[^\s()=!<>]+)")


def evaluate_condition(condition: Optional[str], variables: Optional[Dict[str, str]] = None) -> bool:
    """
    Evaluate a package.xml `condition` attribute (REP 149: comparisons of
    $VARIABLES and literals joined by `and`/`or`, with parentheses). An
    absent condition, an unknown variable, or an expression that can't be
    parsed counts as true, so a dependency is only ever dropped when the
    condition definitely excludes ROS 2.
    """
    if not condition or not condition.strip():
        return True
    values = dict(CONDITION_VARIABLES if variables is None else variables)
    tokens = _CONDITION_TOKEN_RE.findall(condition)
    if "".join(tokens) != re.sub(r"\s+", "", condition):
        return True
    pos = 0

    class _Unknown(Exception):
        pass

    def peek() -> Optional[str]:
        return tokens[pos] if pos < len(tokens) else None

    def take() -> str:
        nonlocal pos
        if pos >= len(tokens):
            raise ValueError("unexpected end")
        pos += 1
        return tokens[pos - 1]

    def operand() -> str:
        token = take()
        if token.startswith("$"):
            if token[1:] not in values:
                raise _Unknown()
            return values[token[1:]]
        return token

    def comparison() -> bool:
        if peek() == "(":
            take()
            result = disjunction()
            if take() != ")":
                raise ValueError("expected )")
            return result
        left, op, right = operand(), take(), operand()
        if op == "==":
            return left == right
        if op == "!=":
            return left != right
        if op not in (">", ">=", "<", "<="):
            raise ValueError(f"bad operator {op}")
        try:
            a, b = float(left), float(right)
        except ValueError:
            a, b = left, right  # type: ignore[assignment]
        return {">": a > b, ">=": a >= b, "<": a < b, "<=": a <= b}[op]

    def conjunction() -> bool:
        result = comparison()
        while peek() == "and":
            take()
            right = comparison()
            result = result and right
        return result

    def disjunction() -> bool:
        result = conjunction()
        while peek() == "or":
            take()
            right = conjunction()
            result = result or right
        return result

    try:
        result = disjunction()
        if pos != len(tokens):
            return True
        return result
    except (_Unknown, ValueError):
        return True


@dataclass
class PackageXml:
    """The fields of a package.xml the bootstrap needs."""
    name: str
    version: str
    dependencies: Set[str]


def parse_package_xml(package_xml: str) -> PackageXml:
    """Parse a package.xml document's <name>, <version> and dependencies."""
    root = ElementTree.fromstring(package_xml)
    name = (root.findtext("name") or "").strip()
    version = (root.findtext("version") or "").strip()
    if not name or not version:
        raise ValueError("package.xml has no <name> or <version>")
    return PackageXml(name=name, version=version, dependencies=parse_package_xml_dependencies(package_xml))


### Discovering packages by scanning source archives

# A directory containing any of these files is skipped, along with
# everything below it -- the same markers colcon and catkin honour.
IGNORE_MARKERS = frozenset({"COLCON_IGNORE", "AMENT_IGNORE", "CATKIN_IGNORE"})


@dataclass
class ScannedPackage:
    """A package found in a source archive."""
    name: str
    version: str
    dependencies: Set[str]
    # Directory holding package.xml, relative to the archive's top-level
    # directory ("" for a package at the repository root).
    path: str


@dataclass
class ScannedArchive:
    """Everything bootstrap needs from one downloaded source archive."""
    top_dir: str
    packages: List[ScannedPackage]
    # package.xml files that were skipped, with the reason (for reporting).
    skipped: List[Tuple[str, str]] = field(default_factory=list)


def select_package_dirs(
    package_xml_dirs: Iterable[str], ignored_dirs: Iterable[str]
) -> Tuple[List[str], List[Tuple[str, str]]]:
    """
    Decide which directories holding a package.xml are packages.

    Paths are POSIX, relative to the archive's top-level directory ("" for
    its root). A package.xml is skipped when its directory or any ancestor
    holds an ignore marker, or when an ancestor directory is itself a
    package -- a package.xml nested inside another package is a test
    fixture or example, not a package of its own. Returns (kept, skipped),
    where skipped pairs each dropped directory with the reason.
    """
    def ancestors(path: str) -> List[str]:
        result = []
        while path:
            path = posixpath.dirname(path)
            result.append(path)
        return result

    ignored = set(ignored_dirs)
    candidates = sorted(set(package_xml_dirs))
    not_ignored, skipped = [], []
    for path in candidates:
        if path in ignored or any(a in ignored for a in ancestors(path)):
            skipped.append((path, "ignore marker"))
        else:
            not_ignored.append(path)
    packages = set(not_ignored)
    kept = []
    for path in not_ignored:
        if any(a in packages for a in ancestors(path)):
            skipped.append((path, "nested inside another package"))
        else:
            kept.append(path)
    return kept, skipped


def scan_source_archive(archive_bytes: bytes) -> ScannedArchive:
    """
    List the packages in a source archive (a .tar.gz with one top-level
    directory, as GitHub produces) by finding package.xml markers, applying
    select_package_dirs' ignore and nesting rules.
    """
    with tarfile.open(fileobj=io.BytesIO(archive_bytes), mode="r:*") as tar:
        members = [m for m in tar.getmembers() if m.isfile()]
        top_dirs = {m.name.split("/", 1)[0] for m in tar.getmembers() if m.name}
        if len(top_dirs) != 1:
            raise ValueError(f"expected one top-level directory, found {sorted(top_dirs)[:5]}")
        top_dir = top_dirs.pop()

        def rel_dir(member_name: str) -> str:
            rel = member_name[len(top_dir) + 1:] if member_name.startswith(top_dir + "/") else ""
            return posixpath.dirname(rel)

        xml_members: Dict[str, tarfile.TarInfo] = {}
        ignored_dirs = set()
        for m in members:
            base = posixpath.basename(m.name)
            if base == "package.xml":
                xml_members[rel_dir(m.name)] = m
            elif base in IGNORE_MARKERS:
                ignored_dirs.add(rel_dir(m.name))
        kept, skipped = select_package_dirs(xml_members, ignored_dirs)

        packages = []
        for path in kept:
            fileobj = tar.extractfile(xml_members[path])
            try:
                parsed = parse_package_xml(fileobj.read().decode("utf-8"))
            except (ElementTree.ParseError, ValueError, UnicodeDecodeError) as exc:
                skipped.append((path, f"unparseable package.xml: {exc}"))
                continue
            packages.append(ScannedPackage(parsed.name, parsed.version, parsed.dependencies, path))
    return ScannedArchive(top_dir=top_dir, packages=packages, skipped=skipped)


### Resolving each released repository's source archive

_GITMODULES_PATH_RE = re.compile(r"^\s*path\s*=\s*(.+?)\s*$", re.MULTILINE)


def missing_submodules(archive_bytes: bytes, package_paths: Iterable[str]) -> List[str]:
    """
    The git submodules (per the archive's top-level .gitmodules) that live
    inside one of `package_paths` (repo-relative; "" is the repo root) but
    have no files in the archive -- GitHub's tag archives never include
    submodule contents, while ros2-gbp's snapshots do.
    """
    with tarfile.open(fileobj=io.BytesIO(archive_bytes), mode="r:*") as tar:
        members = tar.getmembers()
        top_dirs = {m.name.split("/", 1)[0] for m in members if m.name}
        if len(top_dirs) != 1:
            return []
        top_dir = top_dirs.pop()
        try:
            handle = tar.extractfile(f"{top_dir}/.gitmodules")
        except KeyError:
            return []
        if handle is None:
            return []
        paths = [p.strip("/") for p in _GITMODULES_PATH_RE.findall(handle.read().decode("utf-8", "replace"))]
        files = [m.name[len(top_dir) + 1:] for m in members if m.isfile() and m.name.startswith(top_dir + "/")]
    package_paths = list(package_paths)
    missing = []
    for path in paths:
        inside = any(not pkg or path == pkg or path.startswith(pkg + "/") for pkg in package_paths)
        if inside and not any(f.startswith(path + "/") for f in files):
            missing.append(path)
    return sorted(missing)


def archive_has_files_under(archive_bytes: bytes, paths: Iterable[str]) -> bool:
    """Whether every one of `paths` (relative to the archive's top directory) has at least one file."""
    with tarfile.open(fileobj=io.BytesIO(archive_bytes), mode="r:*") as tar:
        files = [m.name.split("/", 1)[1] for m in tar.getmembers() if m.isfile() and "/" in m.name]
    return all(any(f.startswith(p + "/") for f in files) for p in paths)


@dataclass
class RepoRelease:
    """One released repository in distribution.yaml."""
    name: str
    release_version: str  # e.g. "32.0.7-1" (with the Debian increment)
    release_url: str  # the ros2-gbp release repository
    release_tag_template: str
    released_packages: List[str]
    source_url: Optional[str] = None

    @property
    def upstream_version(self) -> str:
        """The release version without its Debian increment, e.g. "32.0.7"."""
        return strip_debian_increment(self.release_version)


def strip_debian_increment(release_version: str) -> str:
    """ "32.0.7-1" -> "32.0.7"; a version with no "-<n>" suffix is returned as is."""
    head, sep, tail = release_version.rpartition("-")
    return head if sep and tail.isdigit() else release_version


def resolve_repositories(distribution: dict) -> Dict[str, RepoRelease]:
    """Every repository in distribution.yaml that has a usable release entry."""
    repos: Dict[str, RepoRelease] = {}
    for repo_name, repo_info in (distribution.get("repositories") or {}).items():
        release = repo_info.get("release") or {}
        url = release.get("url")
        version = release.get("version")
        tag_template = (release.get("tags") or {}).get("release")
        if not url or not version or not tag_template:
            continue
        source = repo_info.get("source") or {}
        source_url = source.get("url") if source.get("type", "git") == "git" else None
        repos[repo_name] = RepoRelease(
            name=repo_name,
            release_version=version,
            release_url=url,
            release_tag_template=tag_template,
            released_packages=list(release.get("packages") or [repo_name]),
            source_url=source_url,
        )
    return repos


def candidate_source_tags(repo: RepoRelease) -> List[str]:
    """Tag names upstream projects commonly use for a release, most likely first."""
    v = repo.upstream_version
    candidates = [v, f"v{v}", f"{repo.name}-{v}", f"{repo.name}_{v}", f"release/{v}", f"{repo.name}/{v}"]
    for pkg in repo.released_packages:
        candidates += [f"{pkg}-{v}", f"{pkg}_{v}"]
    seen, ordered = set(), []
    for tag in candidates:
        if tag not in seen:
            seen.add(tag)
            ordered.append(tag)
    return ordered


def github_owner_repo(url: str) -> Optional[Tuple[str, str]]:
    """("owner", "repo") for a https://github.com/owner/repo[.git] URL, else None."""
    m = re.match(r"^https?://github\.com/([^/]+)/([^/]+?)(?:\.git)?/?$", url or "")
    return (m.group(1), m.group(2)) if m else None


def list_remote_tags(git_url: str, timeout: int = 120) -> Set[str]:
    """Tag names of a remote git repository (via `git ls-remote --tags`)."""
    result = subprocess.run(
        ["git", "ls-remote", "--tags", "--refs", git_url],
        check=True, capture_output=True, text=True, timeout=timeout,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
    )
    tags = set()
    for line in result.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) == 2 and parts[1].startswith("refs/tags/"):
            tags.add(parts[1][len("refs/tags/"):])
    return tags


@dataclass
class SourceArchive:
    """Where a repository's sources for this release come from."""
    url: str
    # "source" (upstream repository) or "gbp" (ros2-gbp upstream snapshot)
    kind: str
    tag: str


def github_archive_url(owner: str, repo: str, tag: str) -> str:
    return f"https://github.com/{owner}/{repo}/archive/refs/tags/{tag}.tar.gz"


# Repositories whose upstream version tag is not the tree ros2-gbp released
# (e.g. the tag was cut on a different branch than the one rosdistro
# releases from), so bootstrap must use the ros2-gbp snapshot instead.
PREFER_GBP_SNAPSHOT: Dict[str, str] = {
    "gtsam": "tag 4.3.0 is on develop; lyrical releases the ros2 branch, which differs",
    "ouster-ros": "tag 0.14.2 lacks the launch files the released ros2 branch has",
}

# Repositories whose buildable source is an upstream release asset rather
# than the tag archive ({version} is the upstream version), e.g. because the
# asset carries generated sources the tag doesn't have.
SOURCE_ARCHIVE_OVERRIDES: Dict[str, str] = {
    # The Source tarball adds the pre-generated SWIG wrappers (generated_src/)
    # that upstream's CMake uses instead of running SWIG at build time.
    "robotraconteur": (
        "https://github.com/robotraconteur/robotraconteur/releases/download/"
        "v{version}/RobotRaconteur-{version}-Source.tar.gz"
    ),
}

# Dependencies only ROS 1 packages have: a source tag whose released packages
# depend on these is a ROS 1 tag that happens to share the version number.
ROS1_ONLY_DEPENDENCIES = frozenset({"catkin", "roscpp", "rospy", "rosbuild"})


def choose_source_archive(
    repo: RepoRelease, source_tags: Optional[Set[str]], gbp_tags: Optional[Set[str]]
) -> Optional[SourceArchive]:
    """
    Prefer the upstream source repository at the release's version tag; fall
    back to the snapshot of the released upstream tree bloom keeps in the
    ros2-gbp release repository (tag "upstream/<version>"). Returns None if
    neither is available. `source_tags`/`gbp_tags` are the tag names of each
    remote (None when unavailable).
    """
    if repo.name in SOURCE_ARCHIVE_OVERRIDES:
        url = SOURCE_ARCHIVE_OVERRIDES[repo.name].format(version=repo.upstream_version)
        return SourceArchive(url, "source", f"release asset {url.rsplit('/', 1)[-1]}")
    source = github_owner_repo(repo.source_url) if repo.source_url else None
    if repo.name in PREFER_GBP_SNAPSHOT:
        source = None
    if source and source_tags:
        for tag in candidate_source_tags(repo):
            if tag in source_tags:
                return SourceArchive(github_archive_url(*source, tag), "source", tag)
    gbp = github_owner_repo(repo.release_url)
    gbp_tag = f"upstream/{repo.upstream_version}"
    if gbp and gbp_tags and gbp_tag in gbp_tags:
        return SourceArchive(github_archive_url(*gbp, gbp_tag), "gbp", gbp_tag)
    return None


def list_new_tags(distro: str, already_bootstrapped: Set[str]) -> List[str]:
    """
    Returns dates (sorted oldest-first) for every "<distro>/<date>" tag on
    ros/rosdistro strictly newer than the latest already-bootstrapped date
    for this distro (already_bootstrapped is a set of "<distro>.<date>"
    strings, matching modules/ros/ directory names; ISO dates sort
    correctly as plain strings). Deliberately NOT "any date not already
    bootstrapped" -- a distro's history can have older tags that were
    intentionally skipped when it was first bootstrapped (e.g. this repo
    has never bootstrapped lyrical/2026-05-22, going straight to
    lyrical/2026-06-08), and re-processing those out of chronological
    order would create a confusing, superseded-on-arrival release row.
    """
    own_dates = [d.split(".", 1)[1] for d in already_bootstrapped if d.startswith(f"{distro}.")]
    latest_bootstrapped = max(own_dates) if own_dates else None

    result = subprocess.run(
        ["gh", "api", "repos/ros/rosdistro/tags", "--paginate", "-q", ".[].name"],
        check=True, capture_output=True, text=True,
    )
    pattern = re.compile(rf"^{re.escape(distro)}/(\d{{4}}-\d{{2}}-\d{{2}})$")
    dates = []
    for line in result.stdout.splitlines():
        match = pattern.match(line.strip())
        if match:
            date = match.group(1)
            if latest_bootstrapped is None or date > latest_bootstrapped:
                dates.append(date)
    dates.sort()
    return dates
