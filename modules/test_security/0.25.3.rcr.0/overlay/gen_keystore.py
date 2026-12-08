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

"""sros_artifacts.cmake: generate the enclaves, then break two of them on purpose."""

import os
import pathlib
import shutil
import sys


# ament_index_python only falls back to the runfiles tree inside a test; this runs as a build
# action, so point it there explicitly (the ament_index data lands in the main repo's root).
if not os.environ.get('AMENT_PREFIX_PATH'):
    os.environ['AMENT_PREFIX_PATH'] = os.path.join(os.environ['RUNFILES_DIR'], '_main')

from sros2.api import _artifact_generation  # noqa: E402
import sros2.errors  # noqa: E402

# The permissions are granted for the domain in ROS_DOMAIN_ID; pin it (upstream generates the
# keystore in the environment the tests then run in). The tests using it set ROS_DOMAIN_ID=0.
os.environ['ROS_DOMAIN_ID'] = '0'

keystore, invalid_cert = sys.argv[1:3]
enclaves = ['/publisher', '/subscriber', '/publisher_missing_key', '/publisher_invalid_cert']

# What `ros2 security generate_artifacts -k <keystore> -e <enclaves>` does (the ros2 CLI
# itself is not needed, and ros2cli.color wants colorama).
try:
    _artifact_generation.generate_artifacts(pathlib.Path(keystore), enclaves, [])
except sros2.errors.SROS2Error as e:
    print(f'Unable to generate artifacts: {e}', file=sys.stderr)
    sys.exit(1)

os.remove(os.path.join(keystore, 'enclaves', 'publisher_missing_key', 'key.pem'))
shutil.copy(invalid_cert, os.path.join(keystore, 'enclaves', 'publisher_invalid_cert', 'cert.pem'))
