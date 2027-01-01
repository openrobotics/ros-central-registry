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
Helpers shared by the chores that port a distro's first bootstrap
(port_overlays and port_patches).

When bootstrap_release creates a package's first version of a distro, it
copies patches/ and overlay/ from the package's newest version of another
distro, the source version. Those chores adapt the copy to the new upstream
source in workspace/vendor/<package>+/.
"""

import json
import tarfile
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from tools.ci import bootstrap_release, bzlmod_lib


def target_version(package_dir: Path, distro: str) -> str:
    """Returns the package's newest non-yanked version of distro; raises LookupError when it has none."""
    metadata = bzlmod_lib.read_metadata_json(package_dir / "metadata.json")
    version = bzlmod_lib.get_latest_non_yanked_version_of_distro(metadata, distro)
    if version is None:
        raise LookupError(f"{package_dir.name} has no {distro} version")
    return version


def source_version(package_dir: Path, distro: str) -> Optional[str]:
    """
    Returns the version bootstrap_release copied patches/ and overlay/ from
    when it created the package's first version of distro: the last of the
    other distros' versions in bootstrap_release.patch_versions. Returns None
    when the package has no such version.
    """
    others = [v for v in bootstrap_release.patch_versions(package_dir) if bzlmod_lib.get_version_distro(v) != distro]
    return others[-1] if others else None


def parse_sources(items: List[str]) -> Dict[str, str]:
    """Returns the PACKAGE=VERSION items as a mapping; raises ValueError on an item without "="."""
    pairs = [item.split("=", 1) for item in items]
    malformed = [item for item, pair in zip(items, pairs) if len(pair) != 2 or not all(pair)]
    if malformed:
        raise ValueError(f"expected PACKAGE=VERSION, got {malformed}")
    return dict(pairs)


def module_archive(repo_root: Path, package: str, version: str) -> Tuple[Path, str]:
    """Returns a module version's upstream archive, downloaded once into .cache/, and its strip_prefix."""
    source = json.loads((repo_root / "modules" / package / version / "source.json").read_text())
    archive = bootstrap_release.download_archive(source["url"], repo_root / ".cache" / f"{package}-{version}.tar.gz")
    return archive, source.get("strip_prefix", "")


def archive_files(archive: Path, strip_prefix: str) -> Set[str]:
    """Returns the paths of the regular files in archive, relative to strip_prefix."""
    with tarfile.open(archive, "r:*") as tar:
        names = [member.name for member in tar.getmembers() if member.isfile()]
    prefix = strip_prefix.rstrip("/") + "/" if strip_prefix else ""
    return {name[len(prefix):] for name in names if name.startswith(prefix)}
