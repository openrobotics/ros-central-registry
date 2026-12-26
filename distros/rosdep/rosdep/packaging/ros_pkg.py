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
import shutil
import subprocess
import sys
import tarfile
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Set, Tuple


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


def ros_package_name(distro: str, package: str, variant: str = "runtime") -> str:
    """The binary package name of a ROS package: ros-<distro>-<name with dashes>[-dev]."""
    base = f"ros-{distro}-{package.replace('_', '-')}"
    if variant == "dev" and not base.endswith("-dev"):
        return f"{base}-dev"
    return base


def _has_versioned_so_sibling(rel_path: str, all_rel_paths: Set[str]) -> bool:
    """True if `rel_path` is `.../libfoo.so` and a sibling `.../libfoo.so.<ver>` exists."""
    if not rel_path.endswith(".so"):
        return False
    prefix = rel_path + "."
    return any(p.startswith(prefix) for p in all_rel_paths)


def is_dev_path(rel_path: str, all_rel_paths: Iterable[str] = ()) -> bool:
    """Classify an install path (relative to <prefix>/) as development-only vs runtime.

    Dev files: headers (include/), CMake configs (share/<pkg>/cmake/, lib/cmake/),
    pkg-config files (lib/pkgconfig/, share/pkgconfig/), static archives (*.a),
    vendor dev trees (opt/<vendor>/{include,lib/cmake,lib/pkgconfig}/), and
    unversioned linker symlinks (libfoo.so when libfoo.so.<N> exists alongside).
    Everything else is runtime.
    """
    p = _normalize(rel_path)
    parts = p.split("/")
    if not parts or not parts[0]:
        return False
    if parts[0] == "include":
        return True
    if len(parts) >= 2 and parts[0] in ("lib", "share") and parts[1] in ("cmake", "pkgconfig"):
        return True
    if len(parts) >= 3 and parts[0] == "share" and parts[2] == "cmake":
        return True
    if parts[0] == "opt" and len(parts) >= 3:
        sub = parts[2:]
        if sub[0] == "include":
            return True
        if len(sub) >= 2 and sub[0] in ("lib", "share") and sub[1] in ("cmake", "pkgconfig"):
            return True
        if len(sub) >= 3 and sub[0] == "share" and sub[2] == "cmake":
            return True
    if p.endswith(".a"):
        return True
    if p.endswith(".so"):
        path_set = all_rel_paths if isinstance(all_rel_paths, set) else set(all_rel_paths)
        if _has_versioned_so_sibling(p, path_set):
            return True
    return False


def split_tree(tree: Tree) -> Tuple[Tree, Tree]:
    """Split a merged install Tree into disjoint (runtime_tree, dev_tree)."""
    prefix_slash = tree.prefix + "/"
    rel_entries: Dict[str, Entry] = {}
    for name, entry in tree.entries.items():
        if entry.type == tarfile.DIRTYPE:
            continue
        if name.startswith(prefix_slash):
            rel_entries[name[len(prefix_slash):]] = entry
    all_rels = set(rel_entries.keys())

    runtime = Tree(prefix=tree.prefix)
    dev = Tree(prefix=tree.prefix)
    for rel, entry in rel_entries.items():
        target = dev if is_dev_path(rel, all_rels) else runtime
        target.entries[entry.name] = entry
    _add_parents(runtime)
    _add_parents(dev)
    return runtime, dev


def _normalize(name: str) -> str:
    while name.startswith("./"):
        name = name[2:]
    return name.strip("/")


def _file_mode(data: bytes) -> int:
    """Executables keep the executable bits; everything else is 0644."""
    return 0o755 if data.startswith(b"\x7fELF") or data.startswith(b"#!") else 0o644


def is_elf(data: bytes) -> bool:
    """True if `data` starts with the ELF magic header."""
    return data.startswith(b"\x7fELF")


# Shared libraries provided by the glibc 2.34 / distroless-cc base image, plus
# host GPU/GLVND driver libraries (linked via libglvnd@1.7.0.bcr.1 link-time
# stubs so the host's GPU runtime supplies them).
ALLOWED_BASE_SYSTEM_LIBS: Set[str] = {
    "ld-linux-aarch64.so.1",
    "ld-linux-x86-64.so.2",
    "libEGL.so.1",
    "libGL.so.1",
    "libGLESv2.so.2",
    "libGLX.so.0",
    "libOpenGL.so.0",
    "libc.so.6",
    "libdl.so.2",
    "libgcc_s.so.1",
    "libm.so.6",
    "libpthread.so.0",
    "libresolv.so.2",
    "librt.so.1",
    "libutil.so.1",
    "linux-vdso.so.1",
}


def rpath_for_entry(prefix: str, entry_name: str) -> str:
    """Compute a relocatable $ORIGIN-based DT_RUNPATH pointing to <prefix>/lib."""
    p = _normalize(prefix)
    e = _normalize(entry_name)
    rel = e[len(p) + 1:] if e.startswith(p + "/") else e
    rel_dir = os.path.dirname(rel) or "."
    to_lib = os.path.relpath("lib", rel_dir)
    if to_lib == ".":
        return "$ORIGIN"
    return f"$ORIGIN:$ORIGIN/{to_lib}"


def _run_patchelf(patchelf: str, args: List[str]) -> str:
    proc = subprocess.run(
        [patchelf] + args,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"patchelf {' '.join(args)} failed:\n{proc.stderr}")
    return proc.stdout


def patch_elf_runpath(tree: Tree, patchelf: str) -> None:
    """Rewrite DT_RUNPATH on all ELF binaries and shared libraries in `tree`."""
    elf_entries = [
        e for e in tree.entries.values()
        if e.type == tarfile.REGTYPE and is_elf(e.data)
    ]
    if not elf_entries:
        return
    with tempfile.TemporaryDirectory() as tmp:
        for i, entry in enumerate(elf_entries):
            rpath = rpath_for_entry(tree.prefix, entry.name)
            path = os.path.join(tmp, f"elf_{i}")
            with open(path, "wb") as f:
                f.write(entry.data)
            os.chmod(path, 0o755)
            _run_patchelf(patchelf, ["--set-rpath", rpath, path])
            with open(path, "rb") as f:
                entry.data = f.read()


def build_bcr_deps_tree(
    prefix: str,
    libs: Iterable[str],
    bundle_files: Iterable[Tuple[str, str]],
    patchelf: Optional[str] = None,
    exclude_basenames: Optional[Set[str]] = None,
) -> Tree:
    """Build a deduplicated bcr third-party install Tree from Tier 1 .so libs and Tier 2 FHS assets."""
    norm_prefix = _normalize(prefix)
    tree = Tree(prefix=norm_prefix)
    seen_sonames: Set[str] = set(exclude_basenames or ())

    for lib_path in sorted(libs):
        real_path = os.path.realpath(lib_path)
        if not os.path.isfile(real_path):
            continue
        with open(real_path, "rb") as f:
            data = f.read()
        if not is_elf(data):
            continue
        soname = ""
        if patchelf:
            try:
                soname = _run_patchelf(patchelf, ["--print-soname", real_path]).strip()
            except RuntimeError:
                soname = ""
        base = os.path.basename(lib_path)
        target_name = soname or base
        if target_name in seen_sonames:
            continue
        seen_sonames.add(target_name)
        dest = f"{norm_prefix}/lib/{target_name}"
        tree.entries[dest] = Entry(dest, tarfile.REGTYPE, data=data, mode=0o755)
        # If the linker recorded the filename (e.g. libfoo.so) and it differs
        # from the SONAME (e.g. libfoo.so.1), also add a relative symlink.
        if base != target_name:
            link_dest = f"{norm_prefix}/lib/{base}"
            tree.entries.setdefault(
                link_dest, Entry(link_dest, tarfile.SYMTYPE, linkname=target_name, mode=0o777)
            )

    for dest_rel, src_path in sorted(bundle_files):
        rel = _normalize(dest_rel)
        if not rel:
            continue
        real_src = os.path.realpath(src_path)
        if os.path.isdir(real_src):
            for dirpath, dirnames, filenames in os.walk(real_src):
                dirnames.sort()
                sub = os.path.relpath(dirpath, real_src)
                for fn in sorted(filenames):
                    full = os.path.join(dirpath, fn)
                    rel_file = f"{rel}/{fn}" if sub == "." else f"{rel}/{sub}/{fn}"
                    dest = f"{norm_prefix}/{rel_file}"
                    with open(full, "rb") as f:
                        data = f.read()
                    tree.entries[dest] = Entry(dest, tarfile.REGTYPE, data=data, mode=_file_mode(data))
        elif os.path.isfile(real_src):
            dest = f"{norm_prefix}/{rel}"
            with open(real_src, "rb") as f:
                data = f.read()
            tree.entries[dest] = Entry(dest, tarfile.REGTYPE, data=data, mode=_file_mode(data))

    _add_parents(tree)
    if patchelf:
        patch_elf_runpath(tree, patchelf)
    return tree


def _expand_tar_paths(paths: Iterable[str]) -> List[str]:
    """Expand a list of .tar files and/or directories containing .tar files (ignoring .manifest.json)."""
    out: List[str] = []
    for p in paths:
        if os.path.isdir(p):
            for dirpath, dirnames, filenames in os.walk(p):
                dirnames.sort()
                for fn in sorted(filenames):
                    if fn.endswith((".tar", ".tar.gz", ".tgz")):
                        out.append(os.path.join(dirpath, fn))
        elif p.endswith((".tar", ".tar.gz", ".tgz")):
            out.append(p)
    return out


def verify_install_tars(
    tar_paths: Iterable[str],
    patchelf: str,
    allowed_system_libs: Optional[Set[str]] = None,
) -> List[str]:
    """Verify every ELF in the merged install tars has valid $ORIGIN RUNPATH and resolved DT_NEEDED."""
    allowed = ALLOWED_BASE_SYSTEM_LIBS if allowed_system_libs is None else allowed_system_libs
    provided: Set[str] = set()
    elf_files: List[Tuple[str, bytes]] = []

    for tar_path in _expand_tar_paths(tar_paths):
        with tarfile.open(tar_path, mode="r:*") as tf:
            for m in tf.getmembers():
                name = _normalize(m.name)
                if not name or m.isdir():
                    continue
                base = os.path.basename(name)
                if ".so" in base:
                    provided.add(base)
                if m.isfile():
                    data = tf.extractfile(m).read()
                    if is_elf(data):
                        elf_files.append((name, data))

    errors: List[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        for i, (name, data) in enumerate(elf_files):
            path = os.path.join(tmp, f"verify_{i}")
            with open(path, "wb") as f:
                f.write(data)
            os.chmod(path, 0o755)
            try:
                soname = _run_patchelf(patchelf, ["--print-soname", path]).strip()
                if soname:
                    provided.add(soname)
            except RuntimeError:
                pass

        for i, (name, _) in enumerate(elf_files):
            path = os.path.join(tmp, f"verify_{i}")
            needed = [
                line.strip()
                for line in _run_patchelf(patchelf, ["--print-needed", path]).splitlines()
                if line.strip()
            ]
            rpath = _run_patchelf(patchelf, ["--print-rpath", path]).strip()
            if rpath:
                for entry in rpath.split(":"):
                    if not entry.startswith("$ORIGIN"):
                        errors.append(f"{name}: non-relocatable RUNPATH entry '{entry}'")
            else:
                # Non-trivial ELFs that depend on non-system libs must have a $ORIGIN RUNPATH.
                if any(lib not in allowed for lib in needed):
                    errors.append(f"{name}: missing $ORIGIN RUNPATH (needs {needed})")
            for lib in needed:
                if lib not in provided and lib not in allowed:
                    errors.append(f"{name}: unresolved DT_NEEDED '{lib}'")
    return errors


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


def build_deb(tree: Tree, pkg: PackageXml, release: str, arch: str, depends: List[str],
              variant: str = "runtime") -> bytes:
    name = ros_package_name(tree.distro, pkg.name, variant=variant)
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


def rpm_spec(tree: Tree, pkg: PackageXml, release: str, depends: List[str],
             variant: str = "runtime") -> str:
    summary = pkg.description.split(". ")[0][:200] or pkg.name
    if variant == "dev":
        summary = f"{summary} (development files)"
    lines = [
        f"Name: {ros_package_name(tree.distro, pkg.name, variant=variant)}",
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


def package_file_name(fmt: str, distro: str, pkg: PackageXml, release: str, arch: str,
                      variant: str = "runtime") -> str:
    """The file name packages.ros.org uses (without the build farm's .<date>.<time> suffix)."""
    name = ros_package_name(distro, pkg.name, variant=variant)
    if fmt == "deb":
        return f"{name}_{pkg.version}-{release}_{arch}.deb"
    if fmt == "tar":
        return f"{name}_{pkg.version}_{arch}.tar"
    return f"{name}-{pkg.version}-{release}.{arch}.rpm"


def build_tar_manifest(tree: Tree, pkg: PackageXml, arch: str, variant: str,
                       ros_depends: List[str], vendored_depends: List[str]) -> Dict[str, object]:
    """Metadata manifest written alongside a bcr tar archive."""
    return {
        "name": ros_package_name(tree.distro, pkg.name, variant=variant),
        "ros_name": pkg.name,
        "distro": tree.distro,
        "variant": variant,
        "version": pkg.version,
        "arch": arch,
        "format": "tar",
        "prefix": "/" + tree.prefix.strip("/"),
        "license": pkg.license,
        "ros_depends": sorted(set(ros_depends)),
        "vendored_depends": sorted(set(vendored_depends)),
        "files": sorted(e.name for e in tree.entries.values() if e.type != tarfile.DIRTYPE),
    }


def build_rpm(tree: Tree, pkg: PackageXml, release: str, arch: str, depends: List[str],
              rpmbuild: str, macros_in: str, rpmrc_in: str, variant: str = "runtime") -> bytes:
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
            f.write(rpm_spec(tree, pkg, release, depends, variant=variant))
        defines = {
            "_topdir": os.path.join(tmp, "top"),
            "_tmppath": os.path.join(tmp, "tmp"),
            "_dbpath": os.path.join(tmp, "db"),
            "_fileattrsdir": os.path.join(tmp, "fileattrs"),
            "_buildhost": "bazel",
            # Keep the prepared build root: %install has nothing to do.
            "__spec_install_pre": "%{___build_pre}",
            "__check_files": "%{nil}",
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


def setup_bash(prefix: str) -> str:
    """A minimal setup.bash sourcing setup.sh."""
    root = "/" + prefix.strip("/")
    return f"""\
# Generated by @rosdep//packaging.
source "{root}/setup.sh"
"""


def ros_entrypoint_sh(prefix: str) -> str:
    """Container entrypoint: sources /opt/ros/<distro>/setup.bash then execs "$@"."""
    root = "/" + prefix.strip("/")
    return f"""\
#!/bin/bash
set -e
source "{root}/setup.bash"
exec "$@"
"""


def _merge_usr_dirs(root: str) -> None:
    """Move top-level bin/sbin/lib/lib64 into usr/ so the layer never clobbers usr-merge symlinks."""
    for name in ("bin", "sbin", "lib", "lib64"):
        src_dir = os.path.join(root, name)
        if not os.path.isdir(src_dir) or os.path.islink(src_dir):
            continue
        dst_dir = os.path.join(root, "usr", name)
        os.makedirs(dst_dir, exist_ok=True)
        for dirpath, dirnames, filenames in os.walk(src_dir):
            rel = os.path.relpath(dirpath, src_dir)
            target_dir = dst_dir if rel == "." else os.path.join(dst_dir, rel)
            os.makedirs(target_dir, exist_ok=True)
            for d in list(dirnames):
                s = os.path.join(dirpath, d)
                t = os.path.join(target_dir, d)
                if os.path.islink(s):
                    if os.path.lexists(t):
                        os.unlink(t)
                    os.symlink(os.readlink(s), t)
                    dirnames.remove(d)
            for f in filenames:
                s = os.path.join(dirpath, f)
                t = os.path.join(target_dir, f)
                if os.path.lexists(t):
                    if os.path.isdir(t) and not os.path.islink(t):
                        shutil.rmtree(t)
                    else:
                        os.unlink(t)
                shutil.move(s, t)
        shutil.rmtree(src_dir)


def _fix_alternatives_symlinks(root: str) -> None:
    """Create Debian/Ubuntu update-alternatives soname symlinks (blas/lapack/openblas).

    Unpacking .deb payloads directly skips dpkg postinst scripts, which normally
    install symlinks like /usr/lib/<triplet>/libblas.so.3 -> openblas-pthread/libblas.so.3.
    """
    usr_lib = os.path.join(root, "usr", "lib")
    if not os.path.isdir(usr_lib):
        return
    provider_dirs = ("openblas-pthread", "openblas-openmp", "openblas-serial", "blas", "lapack")
    sonames = ("libblas.so.3", "liblapack.so.3", "libopenblas.so.0")
    for entry in sorted(os.listdir(usr_lib)):
        triplet_dir = os.path.join(usr_lib, entry)
        if not os.path.isdir(triplet_dir) or os.path.islink(triplet_dir):
            continue
        for soname in sonames:
            dst = os.path.join(triplet_dir, soname)
            if os.path.lexists(dst):
                continue
            for pdir in provider_dirs:
                candidate = os.path.join(triplet_dir, pdir, soname)
                if os.path.lexists(candidate):
                    os.symlink(os.path.join(pdir, soname), dst)
                    break


def build_os_deps_layer(bsdtar: str, payloads: List[str], out_tar: str) -> None:
    """Extract OS runtime package payloads (data.tar.* / .rpm) into one usr-merged tar layer."""
    with tempfile.TemporaryDirectory() as tmp:
        root = os.path.join(tmp, "root")
        os.makedirs(root)
        excludes = [
            "--exclude", "./usr/share/doc/*",
            "--exclude", "usr/share/doc/*",
            "--exclude", "./usr/share/man/*",
            "--exclude", "usr/share/man/*",
            "--exclude", "./usr/share/lintian/*",
            "--exclude", "usr/share/lintian/*",
        ]
        for payload in payloads:
            # Make any previously-extracted read-only dirs writable before overlaying.
            proc = subprocess.run(
                [bsdtar, "-xf", payload, "-C", root, "--no-same-owner"] + excludes,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
            if proc.returncode:
                raise RuntimeError(f"bsdtar extract of {payload} failed:\n{proc.stdout}")
            for dirpath, dirnames, _ in os.walk(root):
                try:
                    st = os.lstat(dirpath)
                    if not (st.st_mode & 0o200):
                        os.chmod(dirpath, (st.st_mode & 0o777) | 0o700)
                except OSError:
                    pass
        _merge_usr_dirs(root)
        _fix_alternatives_symlinks(root)
        proc = subprocess.run(
            [
                bsdtar, "-cf", os.path.abspath(out_tar),
                "--format=gnutar",
                "--uid=0", "--gid=0", "--uname=root", "--gname=root",
                "-C", root, ".",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        if proc.returncode:
            raise RuntimeError(f"bsdtar pack failed:\n{proc.stdout}")


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    pkg = sub.add_parser("package", help="Build a .deb, .rpm, or bcr .tar (and the merged tree) from an install tarball.")
    pkg.add_argument("--format", choices=["deb", "rpm", "tar"], required=True)
    pkg.add_argument("--variant", choices=["all", "runtime", "dev"], default="all",
                     help="Which half of the install tree to package (default: all).")
    src = pkg.add_mutually_exclusive_group(required=True)
    src.add_argument("--tar", help="An isolated-layout install tarball (ament_package's :tar)")
    src.add_argument("--files", help="JSON {destination: source path} (PackageFilesInfo.dest_src_map)")
    pkg.add_argument("--package-xml", required=True)
    pkg.add_argument("--release", default="", help="e.g. 1resolute (deb) or 1.el10 (rpm); unused for tar")
    pkg.add_argument("--arch", required=True, help="amd64/arm64 (deb/tar) or x86_64/aarch64 (rpm)")
    pkg.add_argument("--ros-depends", action="append", default=[], help="ROS package names")
    pkg.add_argument("--system-depends", action="append", default=[], help="Distribution package names")
    pkg.add_argument("--vendored-depends", action="append", default=[], help="Vendored rosdep-* package names (bcr)")
    pkg.add_argument("--out-dir", required=True, help="Directory to write <name>_<version>_<arch>.{deb,tar} (or .rpm) to")
    pkg.add_argument("--merged-tar", help="Also write the merged tree here (a layer)")
    pkg.add_argument("--rpmbuild")
    pkg.add_argument("--rpm-macros-in")
    pkg.add_argument("--rpm-rpmrc-in")
    pkg.add_argument("--patchelf", help="Path to patchelf binary to rewrite ELF RUNPATH to $ORIGIN")
    setup = sub.add_parser("setup", help="Write a tarball holding <prefix>/setup.sh.")
    setup.add_argument("--prefix", required=True, help="e.g. opt/ros/lyrical")
    setup.add_argument("--python-version", required=True)
    setup.add_argument("--out", required=True)
    concat = sub.add_parser("concat", help="Merge tarballs into one (later members win).")
    concat.add_argument("--out", required=True)
    concat.add_argument("tars", nargs="*")
    bdeps = sub.add_parser("bundle-deps", help="Build a deduplicated bcr third-party deps tarball layer.")
    bdeps.add_argument("--prefix", required=True, help="e.g. opt/ros/lyrical")
    bdeps.add_argument("--lib", action="append", default=[], help="Tier 1 .so shared library file path")
    bdeps.add_argument("--exclude-tar", action="append", default=[], help="ROS merged tarballs whose .so files are excluded")
    bdeps.add_argument("--bundle-manifest", help="JSON list of [dest_relpath, src_path] pairs (Tier 2)")
    bdeps.add_argument("--patchelf", help="Path to patchelf binary")
    bdeps.add_argument("--out", required=True)
    verify = sub.add_parser("verify", help="Verify ELF DT_NEEDED resolution and $ORIGIN RUNPATH in merged tarballs.")
    verify.add_argument("--patchelf", required=True, help="Path to patchelf binary")
    verify.add_argument("tars", nargs="+")
    osdeps = sub.add_parser("os-deps", help="Unpack OS runtime package payloads (data.tar.* / .rpm) into one image layer.")
    osdeps.add_argument("--bsdtar", required=True, help="Path to bsdtar binary")
    osdeps.add_argument("--out", required=True)
    osdeps.add_argument("payloads", nargs="*")
    args = parser.parse_args(argv)

    if args.command == "os-deps":
        build_os_deps_layer(args.bsdtar, args.payloads, args.out)
        return 0

    if args.command == "bundle-deps":
        bundle_pairs: List[Tuple[str, str]] = []
        if args.bundle_manifest:
            with open(args.bundle_manifest) as f:
                bundle_pairs = [(d, s) for d, s in json.load(f)]
        exclude_names: Set[str] = set()
        for tar_path in _expand_tar_paths(args.exclude_tar):
            with tarfile.open(tar_path, mode="r:*") as tf:
                for m in tf.getmembers():
                    base = os.path.basename(_normalize(m.name))
                    if ".so" in base:
                        exclude_names.add(base)
        tree = build_bcr_deps_tree(
            args.prefix,
            args.lib,
            bundle_pairs,
            patchelf=os.path.abspath(args.patchelf) if args.patchelf else None,
            exclude_basenames=exclude_names,
        )
        with open(args.out, "wb") as f:
            f.write(write_tar(list(tree.entries.values()), dot_prefix=False))
        return 0

    if args.command == "verify":
        tars = _expand_tar_paths(args.tars)
        errors = verify_install_tars(tars, os.path.abspath(args.patchelf))
        if errors:
            for err in errors:
                print(f"INSTALL_TEST FAIL: {err}", file=sys.stderr)
            return 1
        print(f"INSTALL_TEST PASS: verified {len(tars)} tarball(s)")
        return 0

    if args.command == "concat":
        entries: Dict[str, Entry] = {}
        for path in _expand_tar_paths(args.tars):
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
        bash_name = f"{prefix}/setup.bash"
        tree.entries[bash_name] = Entry(bash_name, tarfile.REGTYPE, setup_bash(prefix).encode(), 0o644)
        tree.entries["ros_entrypoint.sh"] = Entry(
            "ros_entrypoint.sh", tarfile.REGTYPE, ros_entrypoint_sh(prefix).encode(), 0o755
        )
        _add_parents(tree)
        with open(args.out, "wb") as f:
            f.write(write_tar(list(tree.entries.values()), dot_prefix=False))
        return 0

    with open(args.package_xml) as f:
        package_xml = parse_package_xml(f.read())
    if args.files:
        with open(args.files) as f:
            full_tree = merge_tree(isolated_tar_from_manifest(json.load(f)), package_xml.name)
    else:
        with open(args.tar, "rb") as f:
            full_tree = merge_tree(f.read(), package_xml.name)

    if args.variant == "all":
        tree = full_tree
    else:
        runtime_tree, dev_tree = split_tree(full_tree)
        tree = runtime_tree if args.variant == "runtime" else dev_tree

    if args.patchelf and args.variant != "dev":
        patch_elf_runpath(tree, os.path.abspath(args.patchelf))

    dep_variant = "dev" if args.variant == "dev" else "runtime"
    ros_dep_names = [ros_package_name(tree.distro, d, variant=dep_variant) for d in args.ros_depends]
    if args.variant == "dev":
        rt_name = ros_package_name(tree.distro, package_xml.name, variant="runtime")
        if args.format == "deb":
            ros_dep_names.append(f"{rt_name} (= {package_xml.version}-{args.release})")
        elif args.format == "rpm":
            ros_dep_names.append(f"{rt_name} = {package_xml.version}-{args.release}")
        else:
            ros_dep_names.append(rt_name)
    depends = sorted(set(args.system_depends) | set(ros_dep_names))

    os.makedirs(args.out_dir, exist_ok=True)
    name = package_file_name(args.format, tree.distro, package_xml, args.release, args.arch, variant=args.variant)
    if args.format == "tar":
        data = write_tar(list(tree.entries.values()), dot_prefix=False)
        manifest = build_tar_manifest(
            tree, package_xml, args.arch, args.variant,
            ros_depends=ros_dep_names,
            vendored_depends=[ros_package_name(tree.distro, v, variant=dep_variant) for v in args.vendored_depends],
        )
        manifest_name = name[:-len(".tar")] + ".manifest.json"
        with open(os.path.join(args.out_dir, manifest_name), "w") as f:
            json.dump(manifest, f, indent=2, sort_keys=True)
            f.write("\n")
    elif args.format == "deb":
        if not args.release:
            parser.error("--format=deb needs --release")
        data = build_deb(tree, package_xml, args.release, args.arch, depends, variant=args.variant)
    else:
        if not args.release:
            parser.error("--format=rpm needs --release")
        if not (args.rpmbuild and args.rpm_macros_in and args.rpm_rpmrc_in):
            parser.error("--format=rpm needs --rpmbuild, --rpm-macros-in and --rpm-rpmrc-in")
        with open(args.rpm_macros_in) as f:
            macros_in = f.read()
        with open(args.rpm_rpmrc_in) as f:
            rpmrc_in = f.read()
        try:
            data = build_rpm(tree, package_xml, args.release, args.arch, depends,
                             os.path.abspath(args.rpmbuild), macros_in, rpmrc_in, variant=args.variant)
        except RuntimeError as e:
            print(e, file=sys.stderr)
            return 1
    with open(os.path.join(args.out_dir, name), "wb") as f:
        f.write(data)
    if args.merged_tar:
        with open(args.merged_tar, "wb") as f:
            f.write(write_tar(list(tree.entries.values()), dot_prefix=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
