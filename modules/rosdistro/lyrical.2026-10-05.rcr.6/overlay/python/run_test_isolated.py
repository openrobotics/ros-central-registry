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

"""Run a test under a ROS_DOMAIN_ID that no other concurrently running test is using.

Intended as a Bazel ``--run_under`` wrapper (see the ``test`` options of the
generated ``.bazelrc``). Bazel's sandboxes on macOS (darwin-sandbox) and on
Linux hosts without user namespaces (processwrapper-sandbox) share the host
loopback interface, so two tests running at the same time on the default
ROS_DOMAIN_ID would discover each other's nodes. Giving every test its own
domain keeps them apart without having to run them one at a time.

The lease protocol is the one used by the ``domain_coordinator`` ROS package
(ament_cmake_ros): a domain ID in 1..100 is considered taken while any process
holds a TCP socket bound to port ``32768 + domain_id``. Re-implementing those
few lines here, rather than depending on ``domain_coordinator``, avoids a
dependency cycle (that package depends on ``rosdistro``) while staying
interoperable with tools that still use it in-process (e.g. ``ros2 test``).

An explicitly set ROS_DOMAIN_ID in the test's environment is left alone.
"""

import os
import random
import socket
import sys

# Keep in sync with domain_coordinator/impl.py.
PORT_BASE = 32768
NUM_DOMAINS = 100


def lease_domain_id():
    """Return (socket, domain_id) with the socket holding the lease for domain_id."""
    start = random.randrange(NUM_DOMAINS)
    for offset in range(NUM_DOMAINS):
        domain_id = (start + offset) % NUM_DOMAINS + 1
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.bind(("", PORT_BASE + domain_id))
        except OSError:
            sock.close()
            continue
        return sock, domain_id
    raise RuntimeError("run_test_isolated: no free ROS_DOMAIN_ID in 1..%d" % NUM_DOMAINS)


def resolve_test_binary(path):
    """Locate the test binary Bazel names by its runfiles path.

    Bazel passes the test as a path relative to the test's runfiles tree
    (``pkg/test`` in the main repository, ``../repo/pkg/test`` in others). On
    Windows that tree is usually not materialised (manifest-only runfiles), so
    look the path up in the runfiles manifest, as Bazel's own test wrapper does.
    """
    if os.path.isabs(path) or os.path.exists(path):
        return path
    key = path.replace("\\", "/")
    if key.startswith("../"):
        key = key[len("../"):]
    else:
        key = "%s/%s" % (os.environ.get("TEST_WORKSPACE", "_main"), key)
    manifest = os.environ.get("RUNFILES_MANIFEST_FILE")
    if manifest and os.path.isfile(manifest):
        with open(manifest, encoding="utf-8") as f:
            for line in f:
                name, _, target = line.rstrip("\n").partition(" ")
                if name == key and target:
                    return target
    return path


def short_path(path):
    """CreateProcess cannot start executables with paths of MAX_PATH or more.

    Bazel's own Windows test runner works around this the same way: by
    falling back to the file's 8.3 short name.
    """
    path = os.path.abspath(path)
    if len(path) < 260:
        return path
    import ctypes

    buf = ctypes.create_unicode_buffer(32768)
    if ctypes.windll.kernel32.GetShortPathNameW("\\\\?\\" + path, buf, len(buf)):
        return buf.value[4:] if buf.value.startswith("\\\\?\\") else buf.value
    return path


def main(argv):
    if not argv:
        print("usage: run_test_isolated <command> [args...]", file=sys.stderr)
        return 2
    if "ROS_DOMAIN_ID" not in os.environ:
        sock, domain_id = lease_domain_id()
        # The test process inherits the bound socket and so keeps the lease
        # for exactly as long as it (and anything it spawns) lives.
        sock.set_inheritable(True)
        os.environ["ROS_DOMAIN_ID"] = str(domain_id)
    print("run_test_isolated: ROS_DOMAIN_ID=%s" % os.environ["ROS_DOMAIN_ID"], file=sys.stderr, flush=True)
    if os.name == "nt":
        # Windows has no exec(): os.execvp() starts a new process and exits
        # this one immediately, which would end the lease and hand the test
        # runner a premature exit code. Run the test as a child instead,
        # holding the lease (sock) until it finishes.
        import subprocess

        # The Windows counterpart of LD_LIBRARY_PATH=lib (see .bazelrc):
        # DLLs that are loaded by name at run time (RMW implementations,
        # plugins, ...) are found via PATH, here the runfiles' lib directory.
        lib = os.path.abspath("lib")
        if os.path.isdir(lib):
            os.environ["PATH"] = lib + os.pathsep + os.environ.get("PATH", "")
        # Bazel's test encyclopedia gives tests HOME=$TEST_TMPDIR, but native
        # Windows code looks the home directory up via USERPROFILE and treats
        # HOME as a user override (e.g. rcutils_get_home_dir()). Translate the
        # former into the latter so tests see a Windows-shaped environment.
        home = os.environ.pop("HOME", None) or os.environ.get("TEST_TMPDIR")
        if home:
            os.environ["USERPROFILE"] = home
        # Run the real binary rather than its runfiles symlink: the loader
        # searches the executable's own directory for DLLs, and Bazel copies
        # the test's DLL dependencies next to the real binary only.
        binary = os.path.realpath(resolve_test_binary(argv[0]))
        argv = [short_path(binary)] + argv[1:]
        rc = subprocess.call(argv)
        # Crashes surface as unsigned NTSTATUS codes (e.g. 0xC0000005), which
        # overflow sys.exit()'s C long; map them back to the signed 32-bit
        # value the process actually exited with.
        return rc - (1 << 32) if rc > 0x7FFFFFFF else rc
    os.execvp(argv[0], argv)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

