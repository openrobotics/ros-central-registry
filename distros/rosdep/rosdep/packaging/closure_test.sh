#!/usr/bin/env bash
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

# The test behind ros_closure_test (closure.bzl):
#   closure_test.sh <binary> <run-in-root-filesystem> [binary arguments...]
set -uo pipefail

binary=$1
runner=$2
shift 2
status=0

# 1. The ROS packages in the runfiles: each has a marker in the ament index.
found=$(find -L "${TEST_SRCDIR:-.}" -path '*/share/ament_index/resource_index/packages/*' -type f \
    -printf '%f\n' 2>/dev/null | sort -u | tr '\n' ' ')
unexpected=$(comm -13 <(tr ' ' '\n' <<<"${ROS_CLOSURE_PACKAGES:-}" | sed '/^$/d' | sort -u) \
    <(tr ' ' '\n' <<<"$found" | sed '/^$/d') | tr '\n' ' ')
missing=$(comm -23 <(tr ' ' '\n' <<<"${ROS_CLOSURE_PACKAGES:-}" | sed '/^$/d' | sort -u) \
    <(tr ' ' '\n' <<<"$found" | sed '/^$/d') | tr '\n' ' ')
if [[ -n "${unexpected// /}" || -n "${missing// /}" ]]; then
    echo "closure: the runfiles' ROS packages differ from the ones listed." >&2
    [[ -n "${unexpected// /}" ]] && echo "  not listed:  $unexpected" >&2
    [[ -n "${missing// /}" ]] && echo "  not present: $missing" >&2
    echo "  all present: $found" >&2
    status=1
fi

# 2. The binary runs with its runfiles and a C library, nothing else.
out="${TEST_TMPDIR:-/tmp}/closure_output.txt"
setsid "$runner" "$binary" "$@" >"$out" 2>&1 &
pid=$!
seconds=${ROS_CLOSURE_RUN_SECONDS:-5}
for ((i = 0; i < seconds * 10; i++)); do
    kill -0 "$pid" 2>/dev/null || break
    # Done as soon as the expected output is there.
    if [[ -n "${ROS_CLOSURE_EXPECT_OUTPUT:-}" ]] && grep -qF -- "$ROS_CLOSURE_EXPECT_OUTPUT" "$out" 2>/dev/null; then
        break
    fi
    sleep 0.1
done
if kill -0 "$pid" 2>/dev/null; then
    kill -TERM -- "-$pid" 2>/dev/null
    sleep 0.5
    kill -KILL -- "-$pid" 2>/dev/null
    wait "$pid" 2>/dev/null
else
    wait "$pid"
    code=$?
    if ((code != 0)); then
        echo "closure: $binary exited with $code in the distroless root filesystem:" >&2
        status=1
    fi
fi
if [[ -n "${ROS_CLOSURE_EXPECT_OUTPUT:-}" ]] && ! grep -qF -- "$ROS_CLOSURE_EXPECT_OUTPUT" "$out"; then
    echo "closure: $binary did not print '${ROS_CLOSURE_EXPECT_OUTPUT}':" >&2
    status=1
fi
if ((status != 0)); then
    sed 's/^/  | /' "$out" >&2
fi
exit "$status"
