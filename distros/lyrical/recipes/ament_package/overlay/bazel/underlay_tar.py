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

"""Build a runtime-only or dev-only isolated-layout ROS underlay tarball.

Uses the exact same path classification as @rosdep//packaging:ros_pkg.py so
that the runtime and dev underlays are strictly disjoint and their union equals
the full underlay.
"""

import argparse
import gzip
import json
import os
import stat
import sys
import tarfile
from typing import Dict, Iterable, Set


def _normalize(name: str) -> str:
    while name.startswith("./"):
        name = name[2:]
    return name.strip("/")


def _has_versioned_so_sibling(rel_path: str, all_rel_paths: Set[str]) -> bool:
    if not rel_path.endswith(".so"):
        return False
    prefix = rel_path + "."
    return any(p.startswith(prefix) for p in all_rel_paths)


def is_dev_path(rel_path: str, all_rel_paths: Iterable[str] = ()) -> bool:
    """Classify a package-relative install path as development-only vs runtime."""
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


def expand_manifest(dest_src: Dict[str, str]) -> Dict[str, str]:
    """Expand any tree-artifact directories in dest_src into flat file mappings."""
    expanded: Dict[str, str] = {}
    for dest, src in dest_src.items():
        dest_norm = _normalize(dest)
        if os.path.isdir(src):
            for root, _, filenames in os.walk(src):
                for fn in sorted(filenames):
                    full = os.path.join(root, fn)
                    rel = os.path.relpath(full, src).replace(os.sep, "/")
                    expanded[f"{dest_norm}/{rel}" if dest_norm else rel] = full
        else:
            expanded[dest_norm] = src
    return expanded


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True, help="JSON {dest_path: src_path} map")
    parser.add_argument("--variant", choices=["runtime", "dev"], required=True)
    parser.add_argument("--out", required=True, help="Output .tar.gz path")
    args = parser.parse_args(argv)

    with open(args.manifest) as f:
        raw_manifest = json.load(f)

    expanded = expand_manifest(raw_manifest)

    # Group package-relative paths by top-level package directory so sibling
    # versioned .so detection works within each package.
    pkg_rels: Dict[str, Set[str]] = {}
    for dest in expanded:
        if "/" in dest:
            pkg, rel = dest.split("/", 1)
            pkg_rels.setdefault(pkg, set()).add(rel)

    selected: Dict[str, str] = {}
    for dest, src in expanded.items():
        if "/" not in dest:
            # Top-level underlay files (setup.*, local_setup.*, .colcon_install_layout, COLCON_IGNORE)
            # belong to runtime so runtime + dev are strictly disjoint.
            dev = False
        else:
            pkg, rel = dest.split("/", 1)
            dev = is_dev_path(rel, pkg_rels.get(pkg, set()))
        if (args.variant == "dev") == dev:
            selected[dest] = src

    # Write deterministic gzip-compressed tarball (mtime=0, uid/gid=0).
    with open(args.out, "wb") as raw_out:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw_out, mtime=0) as gz:
            with tarfile.open(fileobj=gz, mode="w", format=tarfile.GNU_FORMAT) as tf:
                for dest in sorted(selected):
                    src = selected[dest]
                    st = os.stat(src)
                    info = tarfile.TarInfo(name=dest)
                    info.size = st.st_size
                    info.mode = 0o755 if (st.st_mode & stat.S_IXUSR) else 0o644
                    info.mtime = 0
                    info.uid = 0
                    info.gid = 0
                    info.uname = ""
                    info.gname = ""
                    with open(src, "rb") as sf:
                        tf.addfile(info, sf)
    return 0


if __name__ == "__main__":
    sys.exit(main())
