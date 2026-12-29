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

# Tests that embed Python (e.g. rclpy's test_python_allocator) ask for a
# PYTHONHOME through this variable rather than through PYTHONHOME itself:
# Bazel gives the --run_under command the test's environment too, and this
# wrapper's own interpreter (the system's python3 on Linux and macOS) fails to
# start with PYTHONHOME pointing at a different runtime.
PYTHONHOME_VAR = "RUN_TEST_ISOLATED_PYTHONHOME"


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


def short_name(path):
    """The 8.3 short name of an existing path, or the path itself."""
    import ctypes

    path = os.path.abspath(path)
    buf = ctypes.create_unicode_buffer(32768)
    if ctypes.windll.kernel32.GetShortPathNameW("\\\\?\\" + path, buf, len(buf)):
        return buf.value[4:] if buf.value.startswith("\\\\?\\") else buf.value
    return path


def short_path(path):
    """CreateProcess cannot start executables with paths of MAX_PATH or more.

    Bazel's own Windows test runner works around this the same way: by
    falling back to the file's 8.3 short name.
    """
    path = os.path.abspath(path)
    return path if len(path) < 260 else short_name(path)


def export_python_home():
    """Set the test's PYTHONHOME from RUN_TEST_ISOLATED_PYTHONHOME.

    The value is relative to the interpreter (e.g. "<python>/bin/python3/../..").
    CPython does not normalize PYTHONHOME, and a path through a regular file does
    not resolve, so it is made absolute here. Returns the directory, or None.
    """
    value = os.environ.pop(PYTHONHOME_VAR, None)
    if not value:
        return None
    python_home = os.path.abspath(value)
    if not os.path.isdir(python_home):
        return None
    os.environ["PYTHONHOME"] = python_home
    return python_home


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
        # Programs that embed Python get a PYTHONHOME for the hermetic runtime
        # (see export_python_home). Their pythonXY.dll is an import of the
        # runtime's (system_provided) interface library, so Bazel does not
        # copy it next to the program: it lives in the runtime's root
        # directory, which is PYTHONHOME.
        python_home = export_python_home()
        if python_home:
            os.environ["PATH"] = python_home + os.pathsep + os.environ.get("PATH", "")
        # Bazel's test encyclopedia gives tests HOME=$TEST_TMPDIR, but native
        # Windows code looks the home directory up via USERPROFILE and treats
        # HOME as a user override (e.g. rcutils_get_home_dir()). Translate the
        # former into the latter so tests see a Windows-shaped environment.
        home = os.environ.pop("HOME", None) or os.environ.get("TEST_TMPDIR")
        if home:
            os.environ["USERPROFILE"] = home
        # .bazelrc gives tests a relative ROS_HOME (".ros"), which only holds
        # while every process stays in the test's working directory. Windows
        # tools do not: e.g. the ros2cli daemon detaches into %SYSTEMROOT%, so
        # its logging would try to write under C:\Windows\.ros and rclpy.init()
        # fails. Anchor the variables to the test's working directory instead.
        # Tests run Qt on its offscreen platform (QT_QPA_PLATFORM, see
        # .bazelrc), whose FreeType font database only looks in Qt's own
        # lib/fonts (shipped by neither Qt build) unless QT_QPA_FONTDIR says
        # otherwise. Without fonts every glyph is drawn as an empty box, which
        # breaks text metrics (e.g. qt_dotgraph's label size test). Linux
        # offscreen Qt finds the system's fonts via fontconfig instead.
        system_root = os.environ.get("SystemRoot")
        if system_root and "QT_QPA_FONTDIR" not in os.environ:
            fonts = os.path.join(system_root, "Fonts")
            if os.path.isdir(fonts):
                os.environ["QT_QPA_FONTDIR"] = fonts
        for var in ("ROS_HOME", "ROS_LOG_DIR"):
            value = os.environ.get(var)
            if value and not os.path.isabs(value):
                os.environ[var] = os.path.abspath(value)
        # Run the real binary rather than its runfiles symlink: the loader
        # searches the executable's own directory for DLLs, and Bazel copies
        # the test's DLL dependencies next to the real binary only.
        binary = os.path.realpath(resolve_test_binary(argv[0]))
        argv = [short_path(binary)] + argv[1:]
        # Paths into the runfiles tree easily exceed MAX_PATH (the tree sits
        # under bazel-out/<config>/bin/external/<repo>/<pkg>/<test>.runfiles
        # and holds repositories such as rules_python++pip+<long wheel name>),
        # and the DLL loader still fails on those even with long path support
        # enabled when it resolves an extension module's dependencies (e.g.
        # PySide6's .pyd files loading shiboken6.abi3.dll). Address the tree,
        # and the working directory inside it, by its 8.3 short name instead:
        # Python's bootstrap derives sys.path from RUNFILES_DIR.
        cwd = None
        runfiles = binary + ".runfiles"
        if os.path.isdir(runfiles):
            os.environ["RUNFILES_DIR"] = short_name(runfiles)
            here = os.getcwd()
            if os.path.normcase(here).startswith(os.path.normcase(runfiles) + os.sep):
                cwd = short_name(here)
        rc = subprocess.call(argv, cwd=cwd)
        # Crashes surface as unsigned NTSTATUS codes (e.g. 0xC0000005), which
        # overflow sys.exit()'s C long; map them back to the signed 32-bit
        # value the process actually exited with.
        return rc - (1 << 32) if rc > 0x7FFFFFFF else rc
    # .bazelrc gives tests a relative LD_LIBRARY_PATH/DYLD_LIBRARY_PATH
    # ("lib"), which only holds while every process stays in the test's
    # working directory. Tools that do not (e.g. ros2 pkg create, run from a
    # temporary directory) then fail to dlopen libraries loaded by name, such
    # as the RMW implementation. Anchor the entries to the working directory,
    # as the Windows branch above does for PATH.
    for var in ("LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH"):
        value = os.environ.get(var)
        if value:
            os.environ[var] = os.pathsep.join(os.path.abspath(p) if p else p for p in value.split(os.pathsep))
    export_python_home()
    os.execvp(argv[0], argv)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

