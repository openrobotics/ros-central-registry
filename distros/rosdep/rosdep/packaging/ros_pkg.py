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
Turns one ROS package's install tree (the isolated-layout tarball that
ament_package's `:tar` makes, `opt/ros/<distro>/<pkg>/...`) into a binary
package for a distribution: a .deb or an .rpm that installs it merged into
/opt/ros/<distro>, like the ROS build farm's packages. Also writes the merged
tree as a plain tarball, for container image layers, and the setup.sh layer
an image sources.

Only the Python standard library is used. Debs are assembled directly (an ar
archive of debian-binary, control.tar.gz and data.tar.gz); rpms are built by a
hermetic rpmbuild, configured from rpm's own macros.in and rpmrc.in.
"""

import argparse
import gzip
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple


@dataclass
class PackageXml:
    name: str
    version: str
    description: str
    maintainer: str
    license: str
    url: str = ""


@dataclass
class Entry:
    """One member of the merged install tree."""
    name: str  # e.g. opt/ros/lyrical/lib/librcutils.so (no leading ./ or /)
    type: bytes  # tarfile.REGTYPE, DIRTYPE or SYMTYPE
    data: bytes = b""
    mode: int = 0o644
    linkname: str = ""


@dataclass
class Tree:
    prefix: str  # opt/ros/<distro>
    entries: Dict[str, Entry] = field(default_factory=dict)

    @property
    def distro(self) -> str:
        return self.prefix.rsplit("/", 1)[-1]


def parse_package_xml(text: str) -> PackageXml:
    root = ET.fromstring(text)

    def first(tag: str) -> str:
        el = root.find(tag)
        return " ".join((el.text or "").split()) if el is not None else ""

    maintainer = ""
    el = root.find("maintainer")
    if el is not None:
        name = " ".join((el.text or "").split())
        email = el.get("email", "")
        maintainer = f"{name} <{email}>" if email else name
    url = ""
    for u in root.findall("url"):
        if u.get("type", "website") == "website" and u.text:
            url = u.text.strip()
            break
    return PackageXml(
        name=first("name"),
        version=first("version"),
        description=first("description"),
        maintainer=maintainer,
        license=", ".join(" ".join((lic.text or "").split()) for lic in root.findall("license")),
        url=url,
    )


def ros_package_name(distro: str, package: str) -> str:
    """The binary package name of a ROS package: ros-<distro>-<name with dashes>."""
    return f"ros-{distro}-{package.replace('_', '-')}"


def _normalize(name: str) -> str:
    while name.startswith("./"):
        name = name[2:]
    return name.strip("/")


def _file_mode(data: bytes) -> int:
    """Executables keep the executable bits; everything else is 0644."""
    return 0o755 if data.startswith(b"\x7fELF") or data.startswith(b"#!") else 0o644


def merge_tree(tar_bytes: bytes, package: str) -> Tree:
    """
    Re-roots an isolated install tree (<prefix>/<package>/...) at <prefix>/.
    The prefix is found from the tarball: the directory holding <package>/.
    """
    tree: Optional[Tree] = None
    with tarfile.open(fileobj=io.BytesIO(tar_bytes), mode="r:*") as tf:
        members = tf.getmembers()
        for m in members:
            parts = _normalize(m.name).split("/")
            if package in parts[:-1] or (m.isdir() and parts[-1] == package):
                tree = Tree(prefix="/".join(parts[:parts.index(package)]))
                break
        if tree is None or not tree.prefix:
            raise ValueError(f"no <prefix>/{package}/ directory in the install tree")
        base = f"{tree.prefix}/{package}/"
        for m in members:
            name = _normalize(m.name)
            if not name.startswith(base):
                continue
            name = tree.prefix + "/" + name[len(base):]
            if m.isdir():
                tree.entries[name] = Entry(name, tarfile.DIRTYPE, mode=0o755)
            elif m.issym():
                tree.entries[name] = Entry(name, tarfile.SYMTYPE, linkname=m.linkname, mode=0o777)
            elif m.isfile():
                data = tf.extractfile(m).read()
                tree.entries[name] = Entry(name, tarfile.REGTYPE, data=data, mode=_file_mode(data))
    _add_parents(tree)
    return tree


def _add_parents(tree: Tree) -> None:
    for name in list(tree.entries):
        parts = name.split("/")
        for i in range(1, len(parts)):
            parent = "/".join(parts[:i])
            tree.entries.setdefault(parent, Entry(parent, tarfile.DIRTYPE, mode=0o755))


def isolated_tar_from_manifest(manifest: Dict[str, str]) -> bytes:
    """
    The isolated install tree as a tarball, from rules_pkg's
    PackageFilesInfo.dest_src_map ({"/opt/ros/<distro>/<pkg>/lib/x.so": path});
    a source may be a directory (a tree artifact), installed recursively.
    """
    out = io.BytesIO()

    def add(tf: tarfile.TarFile, path: str, arcname: str) -> None:
        # Inputs arrive as symlinks into Bazel's output tree: archive what they
        # point at. Relative links (libfoo.so -> libfoo.so.1) are kept.
        if os.path.islink(path) and not os.path.isabs(os.readlink(path)):
            tf.add(path, arcname=arcname, recursive=False)
            return
        info = tf.gettarinfo(os.path.realpath(path), arcname=arcname)
        with open(os.path.realpath(path), "rb") as f:
            tf.addfile(info, f)

    with tarfile.open(fileobj=out, mode="w") as tf:
        for dest, src in sorted(manifest.items()):
            dest = _normalize(dest)
            if os.path.isdir(src):
                for dirpath, dirnames, filenames in os.walk(src):
                    dirnames.sort()
                    rel = os.path.relpath(dirpath, src)
                    for f in sorted(filenames):
                        name = dest if rel == "." else f"{dest}/{rel}"
                        add(tf, os.path.join(dirpath, f), f"{name}/{f}")
            else:
                add(tf, src, dest)
    return out.getvalue()


def write_tar(entries: List[Entry], dot_prefix: bool) -> bytes:
    """A reproducible tar (sorted, root-owned, mtime 0) of `entries`."""
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w", format=tarfile.GNU_FORMAT) as tf:
        if dot_prefix:
            info = tarfile.TarInfo("./")
            info.type, info.mode = tarfile.DIRTYPE, 0o755
            tf.addfile(info)
        for e in sorted(entries, key=lambda e: e.name):
            info = tarfile.TarInfo(("./" if dot_prefix else "") + e.name + ("/" if e.type == tarfile.DIRTYPE else ""))
            info.type, info.mode, info.mtime = e.type, e.mode, 0
            info.uid = info.gid = 0
            info.uname = info.gname = "root"
            if e.type == tarfile.SYMTYPE:
                info.linkname = e.linkname
            if e.type == tarfile.REGTYPE:
                info.size = len(e.data)
                tf.addfile(info, io.BytesIO(e.data))
            else:
                tf.addfile(info)
    return out.getvalue()


def gzip_bytes(data: bytes) -> bytes:
    out = io.BytesIO()
    with gzip.GzipFile(fileobj=out, mode="wb", mtime=0, filename="") as gz:
        gz.write(data)
    return out.getvalue()


def ar_archive(members: List[Tuple[str, bytes]]) -> bytes:
    out = io.BytesIO()
    out.write(b"!<arch>\n")
    for name, data in members:
        header = f"{name:<16}{0:<12}{0:<6}{0:<6}{'100644':<8}{len(data):<10}`\n".encode()
        assert len(header) == 60, name
        out.write(header)
        out.write(data)
        if len(data) % 2:
            out.write(b"\n")
    return out.getvalue()


def deb_control(pkg: PackageXml, name: str, version: str, arch: str, depends: List[str], installed_kib: int) -> str:
    fields = [
        ("Package", name),
        ("Version", version),
        ("Architecture", arch),
        ("Maintainer", pkg.maintainer or "Unknown <unknown@example.com>"),
        ("Installed-Size", str(installed_kib)),
    ]
    if depends:
        fields.append(("Depends", ", ".join(depends)))
    fields += [("Section", "misc"), ("Priority", "optional")]
    if pkg.url:
        fields.append(("Homepage", pkg.url))
    fields.append(("Description", pkg.description or pkg.name))
    return "".join(f"{k}: {v}\n" for k, v in fields)


def build_deb(tree: Tree, pkg: PackageXml, release: str, arch: str, depends: List[str]) -> bytes:
    name = ros_package_name(tree.distro, pkg.name)
    files = [e for e in tree.entries.values() if e.type == tarfile.REGTYPE]
    installed = sum(len(e.data) for e in files)
    control = deb_control(pkg, name, f"{pkg.version}-{release}", arch, depends, (installed + 1023) // 1024)
    md5sums = "".join(f"{hashlib.md5(e.data).hexdigest()}  {e.name}\n" for e in sorted(files, key=lambda e: e.name))
    control_tar = write_tar([
        Entry("control", tarfile.REGTYPE, control.encode(), 0o644),
        Entry("md5sums", tarfile.REGTYPE, md5sums.encode(), 0o644),
    ], dot_prefix=True)
    data_tar = write_tar(list(tree.entries.values()), dot_prefix=True)
    return ar_archive([
        ("debian-binary", b"2.0\n"),
        ("control.tar.gz", gzip_bytes(control_tar)),
        ("data.tar.gz", gzip_bytes(data_tar)),
    ])


# Values for the @...@ placeholders of rpm's macros.in that rpmbuild needs for
# a binary-only build; tools rpm would only run for steps we don't use are
# /bin/false so that using one fails loudly.
_RPM_MACRO_VALUES = {
    "DB_BACKEND": "dummy",
    "prefix": "/usr",
    "localstatedir": "/var",
    "C_LOCALE": "C.UTF-8",
}
_RPM_HOST_TOOLS = ("MKDIR", "RM", "CHMOD", "CAT", "MV", "CP", "LN", "ID", "CHOWN", "GREP", "SED", "AWK")


def rpm_macros(macros_in: str) -> str:
    def value(m: "re.Match[str]") -> str:
        key = m.group(1)
        if key in _RPM_MACRO_VALUES:
            return _RPM_MACRO_VALUES[key]
        if key.startswith("__") and key[2:] in _RPM_HOST_TOOLS:
            return "/usr/bin/env " + key[2:].lower()
        return "/bin/false"
    return re.sub(r"@([A-Za-z_]+)@", value, macros_in)


def rpm_spec(tree: Tree, pkg: PackageXml, release: str, depends: List[str]) -> str:
    summary = pkg.description.split(". ")[0][:200] or pkg.name
    lines = [
        f"Name: {ros_package_name(tree.distro, pkg.name)}",
        f"Version: {pkg.version}",
        f"Release: {release}",
        f"Summary: {summary}",
        f"License: {pkg.license or 'Unknown'}",
    ]
    if pkg.url:
        lines.append(f"URL: {pkg.url}")
    lines += [f"Requires: {d}" for d in depends]
    lines += [
        "AutoReqProv: no",
        "",
        "%description",
        pkg.description or pkg.name,
        "",
        "%install",
        "",
        "%files",
    ]
    # Everything below the prefix, not the shared prefix directories themselves.
    top = sorted({name[len(tree.prefix) + 1:].split("/")[0] for name in tree.entries if name.startswith(tree.prefix + "/")})
    lines += [f'"/{tree.prefix}/{t}"' for t in top]
    return "\n".join(lines) + "\n"


def package_file_name(fmt: str, distro: str, pkg: PackageXml, release: str, arch: str) -> str:
    """The file name packages.ros.org uses (without the build farm's .<date>.<time> suffix)."""
    name = ros_package_name(distro, pkg.name)
    if fmt == "deb":
        return f"{name}_{pkg.version}-{release}_{arch}.deb"
    return f"{name}-{pkg.version}-{release}.{arch}.rpm"


def build_rpm(tree: Tree, pkg: PackageXml, release: str, arch: str, depends: List[str],
              rpmbuild: str, macros_in: str, rpmrc_in: str) -> bytes:
    with tempfile.TemporaryDirectory() as tmp:
        root = os.path.join(tmp, "root")
        for e in sorted(tree.entries.values(), key=lambda e: e.name):
            path = os.path.join(root, e.name)
            if e.type == tarfile.DIRTYPE:
                os.makedirs(path, exist_ok=True)
            elif e.type == tarfile.SYMTYPE:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                os.symlink(e.linkname, path)
            else:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "wb") as f:
                    f.write(e.data)
                os.chmod(path, e.mode)
        for d in ("top", "tmp", "fileattrs", "db"):
            os.makedirs(os.path.join(tmp, d))
        with open(os.path.join(tmp, "fileattrs", "none.attr"), "w") as f:
            f.write("%__none_path ^$\n")  # rpmbuild insists on at least one
        with open(os.path.join(tmp, "macros"), "w") as f:
            f.write(rpm_macros(macros_in))
        with open(os.path.join(tmp, "rpmrc"), "w") as f:
            f.write(rpmrc_in.replace("@RPM_CONFIGDIR@", tmp))
        spec = os.path.join(tmp, "package.spec")
        with open(spec, "w") as f:
            f.write(rpm_spec(tree, pkg, release, depends))
        defines = {
            "_topdir": os.path.join(tmp, "top"),
            "_tmppath": os.path.join(tmp, "tmp"),
            "_dbpath": os.path.join(tmp, "db"),
            "_fileattrsdir": os.path.join(tmp, "fileattrs"),
            "_buildhost": "bazel",
            # Keep the prepared build root: %install has nothing to do.
            "__spec_install_pre": "%{___build_pre}",
            "use_source_date_epoch_as_buildtime": "1",
            "clamp_mtime_to_source_epoch": "1",
            "_binary_payload": "w9.gzdio",
        }
        cmd = [rpmbuild, "--quiet", "--rcfile", os.path.join(tmp, "rpmrc"), "--macros", os.path.join(tmp, "macros")]
        for k, v in defines.items():
            cmd += ["--define", f"{k} {v}"]
        cmd += ["--buildroot", root, "--target", f"{arch}-linux", "-bb", spec]
        env = dict(os.environ, SOURCE_DATE_EPOCH="0", LC_ALL="C")
        proc = subprocess.run(cmd, cwd=tmp, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        if proc.returncode:
            raise RuntimeError(f"rpmbuild failed:\n{proc.stdout}")
        rpms = []
        for dirpath, _, names in os.walk(os.path.join(tmp, "top", "RPMS")):
            rpms += [os.path.join(dirpath, n) for n in names if n.endswith(".rpm")]
        if len(rpms) != 1:
            raise RuntimeError(f"expected one rpm, rpmbuild made {rpms}:\n{proc.stdout}")
        with open(rpms[0], "rb") as f:
            return f.read()


def setup_sh(prefix: str, python_version: str) -> str:
    """A minimal setup.sh for an image: the environment a merged install needs."""
    root = "/" + prefix.strip("/")
    distro = root.rsplit("/", 1)[-1]
    return f"""\
# Generated by @rosdep//packaging. Source this to use the ROS packages in {root}.
export ROS_DISTRO={distro}
export ROS_VERSION=2
export ROS_PYTHON_VERSION=3
export AMENT_PREFIX_PATH="{root}${{AMENT_PREFIX_PATH:+:$AMENT_PREFIX_PATH}}"
export CMAKE_PREFIX_PATH="{root}${{CMAKE_PREFIX_PATH:+:$CMAKE_PREFIX_PATH}}"
export LD_LIBRARY_PATH="{root}/lib${{LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}}"
export PATH="{root}/bin${{PATH:+:$PATH}}"
export PYTHONPATH="{root}/lib/python{python_version}/site-packages${{PYTHONPATH:+:$PYTHONPATH}}"
"""


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    pkg = sub.add_parser("package", help="Build a .deb or .rpm (and the merged tree) from an install tarball.")
    pkg.add_argument("--format", choices=["deb", "rpm"], required=True)
    src = pkg.add_mutually_exclusive_group(required=True)
    src.add_argument("--tar", help="An isolated-layout install tarball (ament_package's :tar)")
    src.add_argument("--files", help="JSON {destination: source path} (PackageFilesInfo.dest_src_map)")
    pkg.add_argument("--package-xml", required=True)
    pkg.add_argument("--release", required=True, help="e.g. 1resolute (deb) or 1.el10 (rpm)")
    pkg.add_argument("--arch", required=True, help="amd64/arm64 (deb) or x86_64/aarch64 (rpm)")
    pkg.add_argument("--ros-depends", action="append", default=[], help="ROS package names")
    pkg.add_argument("--system-depends", action="append", default=[], help="Distribution package names")
    pkg.add_argument("--out-dir", required=True, help="Directory to write <name>_<version>_<arch>.deb (or the .rpm) to")
    pkg.add_argument("--merged-tar", help="Also write the merged tree here (a layer)")
    pkg.add_argument("--rpmbuild")
    pkg.add_argument("--rpm-macros-in")
    pkg.add_argument("--rpm-rpmrc-in")
    setup = sub.add_parser("setup", help="Write a tarball holding <prefix>/setup.sh.")
    setup.add_argument("--prefix", required=True, help="e.g. opt/ros/lyrical")
    setup.add_argument("--python-version", required=True)
    setup.add_argument("--out", required=True)
    concat = sub.add_parser("concat", help="Merge tarballs into one (later members win).")
    concat.add_argument("--out", required=True)
    concat.add_argument("tars", nargs="*")
    args = parser.parse_args(argv)

    if args.command == "concat":
        entries: Dict[str, Entry] = {}
        for path in args.tars:
            with tarfile.open(path, mode="r:*") as tf:
                for m in tf.getmembers():
                    name = _normalize(m.name)
                    if not name:
                        continue
                    if m.isdir():
                        entries[name] = Entry(name, tarfile.DIRTYPE, mode=m.mode)
                    elif m.issym():
                        entries[name] = Entry(name, tarfile.SYMTYPE, linkname=m.linkname, mode=0o777)
                    elif m.isfile():
                        entries[name] = Entry(name, tarfile.REGTYPE, tf.extractfile(m).read(), m.mode)
        with open(args.out, "wb") as f:
            f.write(write_tar(list(entries.values()), dot_prefix=False))
        return 0

    if args.command == "setup":
        prefix = args.prefix.strip("/")
        tree = Tree(prefix=prefix)
        name = f"{prefix}/setup.sh"
        tree.entries[name] = Entry(name, tarfile.REGTYPE, setup_sh(prefix, args.python_version).encode(), 0o644)
        _add_parents(tree)
        with open(args.out, "wb") as f:
            f.write(write_tar(list(tree.entries.values()), dot_prefix=False))
        return 0

    with open(args.package_xml) as f:
        package_xml = parse_package_xml(f.read())
    if args.files:
        with open(args.files) as f:
            tree = merge_tree(isolated_tar_from_manifest(json.load(f)), package_xml.name)
    else:
        with open(args.tar, "rb") as f:
            tree = merge_tree(f.read(), package_xml.name)
    depends = sorted(set(args.system_depends) | {ros_package_name(tree.distro, d) for d in args.ros_depends})
    if args.format == "deb":
        data = build_deb(tree, package_xml, args.release, args.arch, depends)
    else:
        if not (args.rpmbuild and args.rpm_macros_in and args.rpm_rpmrc_in):
            parser.error("--format=rpm needs --rpmbuild, --rpm-macros-in and --rpm-rpmrc-in")
        with open(args.rpm_macros_in) as f:
            macros_in = f.read()
        with open(args.rpm_rpmrc_in) as f:
            rpmrc_in = f.read()
        try:
            data = build_rpm(tree, package_xml, args.release, args.arch, depends,
                             os.path.abspath(args.rpmbuild), macros_in, rpmrc_in)
        except RuntimeError as e:
            print(e, file=sys.stderr)
            return 1
    os.makedirs(args.out_dir, exist_ok=True)
    name = package_file_name(args.format, tree.distro, package_xml, args.release, args.arch)
    with open(os.path.join(args.out_dir, name), "wb") as f:
        f.write(data)
    if args.merged_tar:
        with open(args.merged_tar, "wb") as f:
            f.write(write_tar(list(tree.entries.values()), dot_prefix=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
