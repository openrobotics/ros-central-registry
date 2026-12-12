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
What the dev tooling reads from ros/rosdistro: a distribution.yaml at any ref,
and a package.xml's dependencies. A dev-owned copy of the parts of
//tools/ci:rosdistro_lib it used, so the dev workflow doesn't depend on
//tools/ci.
"""

from typing import Set
from xml.etree import ElementTree

import requests
import yaml


def fetch_distribution_yaml_at_ref(distro: str, ref: str) -> dict:
    """
    Fetch and parse <distro>/distribution.yaml from ros/rosdistro at any git
    ref (a dated release tag, a branch, or a commit SHA).
    """
    url = f"https://raw.githubusercontent.com/ros/rosdistro/{ref}/{distro}/distribution.yaml"
    response = requests.get(url, timeout=60)
    response.raise_for_status()
    return yaml.safe_load(response.text)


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
    any of PACKAGE_XML_DEPEND_TAGS. Conditions (`condition="..."`
    attributes) are not evaluated -- a conditional dependency is kept, and
    like every other name here is expected to be filtered by the caller
    against the set of actually-resolved ROS packages.
    """
    root = ElementTree.fromstring(package_xml)
    return {el.text.strip() for el in root if el.tag in PACKAGE_XML_DEPEND_TAGS and el.text}
