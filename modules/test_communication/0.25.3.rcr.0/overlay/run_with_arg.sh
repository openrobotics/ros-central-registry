#!/bin/bash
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

# custom_test(): run the executable given as $1 with the remaining arguments, asserting (as
# upstream does through RCL_ASSERT_RMW_ID_MATCHES) that it really uses the RMW implementation the
# test environment selects.
if [ -n "${RMW_IMPLEMENTATION}" ]; then
  export RCL_ASSERT_RMW_ID_MATCHES="${RMW_IMPLEMENTATION}"
fi
exec "$@"
