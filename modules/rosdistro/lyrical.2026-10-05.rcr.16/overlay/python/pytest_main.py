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

"""Entry point for py_pytest targets: run pytest on the test files passed as arguments."""

import os
import sys

import pytest

if __name__ == "__main__":
    args = sys.argv[1:]
    # Write per-test-case results to the file Bazel reads them from (XML_OUTPUT_FILE);
    # without it, Bazel writes a single test case per target.
    xml = os.environ.get("XML_OUTPUT_FILE")
    if xml and not any(a.startswith("--junitxml") for a in args):
        args = ["--junitxml=" + xml, "-o", "junit_family=xunit2"] + args
    sys.exit(pytest.main(args))
