# ROS Central Registry: New Developer Workflow Summary

This document gives a plain-English overview of how the developer workflow on `origin/main` compares to the new workflow under `distros/` and `tools/dev/` (branch `asymingt/new-dev-workflow`), how transitive BCR modules and packaging (`.deb`, `.rpm`, `bcr` tarball underlays, container images, and `-runtime`/`-dev` splits) are handled, and our current progress.

### The Core Idea: Build Once, Deploy Everywhere

Everything in the new workflow serves one guiding principle: **build once, deploy everywhere** — from a single set of upstream git pins, a single set of recipes, and a single hermetic compiler (`hermetic-llvm`), with zero system ROS install:

- **Third-party proxy modules (`rosdep-*`) multiplex across dependency sources:** Every third-party C/C++ and Python dependency sits behind a `rosdep-*` proxy module (e.g. `rosdep-tinyxml2`, `rosdep-python3-yaml`) that multiplexes between sources — **`bcr`** (built from source) and digest-locked OS distributions (**`ubuntu-resolute`**, **`debian-trixie`**, **`fedora-44`**, **`fedora-45`**, **`rhel-10`**). This allows the exact same Bazel build graph to compile, link, and test **hermetically** against each target context and release native **`.deb`** and **`.rpm`** packages (as well as portable `bcr` tarballs and container images) directly as build artifacts.
- **One portable build (`bcr`):** Building against the `bcr` source compiles ROS and all transitive third-party dependencies from source against a **glibc 2.34 + shared libc++** baseline. Because glibc 2.34 is the common floor across modern Linux (Ubuntu 22.04+, Debian 12+, RHEL 9+, Fedora, and `gcr.io/distroless/cc`), a single `bcr` build produces self-contained runtime layers and developer underlays that deploy to *any* modern Linux host or robot container without rebuilding per distro — and the exact same BCR source graph is designed to extend to Windows and macOS.
- **Native distro outputs on demand (OS sources):** Passing `--config=ubuntu-resolute`, `debian-trixie`, `fedora-44`, `fedora-45`, or `rhel-10` switches the proxies to that distro's digest-locked libraries, tests hermetically inside a minimal `bwrap` rootfs, and emits upstream-named `.deb` / `.rpm` packages and distro-matched container images that interoperate cleanly with `apt` and `dnf`.
- **Same graph, every deployment target:** Whether shipping a minimal `distroless/cc` container to a robot (`-runtime`), a closure-only `cc_binary` image, an installable `/opt/ros/<distro>` underlay for developers (`-runtime` + `-dev`), or native `.deb`/`.rpm` packages, every target comes from one build graph and one install model.

For the full technical specification and decision log (Decisions 1–34), see [`distros/README.md`](./README.md).

---

## 1. How `origin/main` Works Today

On `origin/main`, the ROS Central Registry is built around **immutable, release-tarball Bazel modules** under `modules/<package>/<version>/`:

- **One monolithic hub (`rosdistro`):** A single `rosdistro` Bazel module owns everything shared across ROS: every third-party C/C++ library from the BCR, the Python `pip_ros` hub, the ament build and packaging rules, `py_pytest`, gtest wrappers, and global build settings (`@rosdistro//:rmw`, tracing, install prefix, etc.).
- **Archive-and-patch loop:** To fix a package, a developer generates a throwaway `workspace/` for a dated release, runs `vendor-module` to unpack a release tarball, edits files in place, and runs `create-patch` to mint a brand-new immutable version directory (e.g. `modules/rclcpp/32.0.0-1.rcr.2/`). A weekly rollup job stitches merged per-package patches into a new top-level `ros` module.
- **Single build mode (BCR source only):** Everything builds from BCR source with static C++ runtimes embedded in each shared library. There is no way to build against Ubuntu, Debian, Fedora, or RHEL system libraries, so you cannot produce native `.deb` or `.rpm` packages that integrate cleanly with `apt` or `dnf`.
- **`ament_package` as a catch-all:** Targets often depended on `@other_pkg//:ament_package` because it happened to work, quietly pulling huge unused subgraphs into builds and coupling runtime files to install-prefix rules.
- **Hardcoded file lists:** Every `BUILD.bazel` enumerates every `.cpp`, `.h`, and `.py` file by hand, so moving to a newer upstream commit breaks dozens of build files at once.

---

## 2. What the New Developer Workflow Does Instead

The new workflow lives under `distros/` and `tools/dev/` (completely decoupled from `tools/ci/` and `tools/chores/`, leaving `modules/` untouched). It shifts the model from *"patch immutable release tarballs against a monolithic hub"* to *"develop on real upstream git branches against modular, platform-aware proxies"*:

### Real Git Repositories + Recipes

- **Layered `.repos` pins:** Each ROS distribution (`lyrical`, `rolling`) has layered pin files (`bazel`, `ros_core`, `ros_base`, `desktop`, `perception`, `simulation`, `desktop_full`, `ci`, `rosdistro`) pointing at real upstream git commits with no duplicate pins across layers.
- **Git-branch editing loop:**
  1. `bazel run //tools/dev:update_distros` updates `.repos` pins from upstream branches.
  2. `bazel run //tools/dev:setup_workspace -- --distro <distro> --variant <variant>` clones the repositories, initializes git submodules, discovers packages by scanning for `package.xml` (automatically picking up in-repo extra modules such as `system_tests`), and applies each repo's **recipe** (`distros/<distro>/recipes/<repo>/{overlay,patches}`) as real git commits on a working branch (`rcr/<distro>`).
  3. Developers edit code or `BUILD.bazel` files with normal `git` commits and iterate with `bazel build` / `bazel test`.
  4. `bazel run //tools/dev:save_recipes` rolls working-branch commits back into `overlay/` + `patches/`.
  5. Moving to a newer upstream commit is `update_distros` + `setup_workspace --rebase`; patches merged upstream drop out cleanly.

### Dissolving the `rosdistro` Module

- **Third-party dependencies → `rosdep-*` proxy modules:** Every C/C++ and Python third-party dependency moves into a distro-neutral proxy under `distros/rosdep/` (e.g. `rosdep-tinyxml2`, `rosdep-python3-yaml`). Proxy `MODULE.bazel` files stay versionless; BCR pins live centrally in `distros/<distro>/overrides.MODULE.bazel` and `distros/rosdep/vendored.yaml`.
- **Rules and settings → their upstream-owning ROS packages:**
  - `ament_index`, `ament_package`, `ament_underlay` → `ament_cmake_core`
  - `ros_local_defines`, `ros_exports_header` → `ament_cmake_ros_core`
  - `ros_version_header`, `generate_version_h` → `ament_cmake_gen_version_h`
  - `googletest`, `bazel_test_helper` → `ament_cmake_gtest`
  - `py_pytest` → `ament_cmake_pytest`
  - `rmw` flag → `@rmw_implementation//:rmw` (orthogonal to target platforms)
  - tracing flag → `@tracetools//:tracing_enabled_linux`
  - install prefix → `@ros_workspace//:install_prefix`
  - `collect_transitive_dynamic_deps` and `--config=portable` (`--@rosdep//:linkage=static`) → `@rosdep`

### Six Dependency Sources from One Workspace

Switching `--config=` selects both the target platform and the dependency source, always compiled with **hermetic-llvm**:

- **`bcr` (default):** Builds all third-party dependencies from BCR source targeting **glibc 2.34 + libc++** (musl was dropped). Designed for closure-only `distroless/cc` containers and self-contained developer underlays.
- **`ubuntu-resolute`, `debian-trixie`, `fedora-44`, `fedora-45`, `rhel-10` (Rocky Linux 10 + EPEL 10):** Builds with **glibc + libstdc++** against digest-locked OS packages, executes tests inside a minimal `bwrap` rootfs, and produces upstream-named `.deb` / `.rpm` packages and runnable Docker images.
- **No silent `bcr` fallback on OS builds:** If an OS lacks a C/C++ library (such as `fcl` on Fedora 45 / RHEL 10), affected targets are cleanly marked `@platforms//:incompatible`. Python packages may fall back to `pip` where upstream `rosdep` specifies `pip:`.

### One Shared C++ Runtime per Process

Via a staged patch to `llvm` (`distros/rosdep/patches/llvm.shared-cxx-runtime.patch`):

- Under **`bcr`**, every binary and `cc_shared_library` dynamically links a single shared `libc++.so.1` + `libc++abi.so.1` + `libunwind.so.1` per process.
- Under **OS sources**, binaries and shared libraries dynamically link the distro's `libstdc++.so.6` + `libgcc_s.so.1` (via versioned interface stubs that record `DT_NEEDED` without shipping duplicates or mixing LLVM's `libunwind` with GCC's `libgcc_s`).
- Under **`--config=portable`** (`--dynamic_mode=off` / `--@rosdep//:linkage=static`), fully static links keep the static archives.

### Runtime (`:ament_runtime`) vs Install (`:ament_package`) & Closure Testing

- **Runtime completeness independent of `ament_package`:** All runtime files (executables at `lib/<pkg>/`, programs at `bin/`, shared libraries, plugins, components, share data) live on `:ament_runtime` (an `ament_index` target). `ament_package` depends on `:ament_runtime` and returns no files; `//tools/dev:check_deps` enforces that nothing except another `ament_package` may depend on `:ament_package`, and that `ament_package` never declares runtime attributes directly.
- **Closure verification:** `//closure:talker` runs `@demo_nodes_cpp//:talker` inside a digest-locked `gcr.io/distroless/cc-debian12` rootfs using *only* its Bazel runfiles closure and asserts the exact set of ROS packages present in the ament index.
- **Globs & stable test concurrency:** Recipes replace brittle hardcoded header/source lists with `glob(...)`, and workspaces default to `test --local_test_jobs=HOST_CPUS*.25` so multi-process launch tests do not oversubscribe the host CPU.

---

## 3. Handling Transitive BCR Modules (Shims & Patches)

The trickiest third-party dependencies are **vendored C++ modules** fetched from the BCR themselves — such as Gazebo (`gz-math`, `gz-msgs`, `gz-sim`, `sdformat`), `dartsim`, `ode`, `ogre`, `bullet`, `fastdds`, `cyclonedds`, `zenoh-cpp`, and `llvm`:

- **The problem:** If a BCR module like `gz-physics` declares `bazel_dep(name = "eigen")` and `bazel_dep(name = "protobuf")` directly, then on an `ubuntu-resolute` build Gazebo would link **BCR Eigen + BCR protobuf** beside **Ubuntu Eigen + Ubuntu protobuf** in ROS — causing layering-check failures, ABI clashes, and ODR violations.
- **The solution (`vendored.yaml` + `vendor_shims`):**
  - `distros/rosdep/vendored.yaml` pins **20 vendored modules**.
  - `//tools/dev:vendor_shims` generates **34 lightweight shim modules** (`rosdep-shim-*`) plus `MODULE.bazel` patches that remap those vendored modules' BCR dependencies (`eigen`, `protobuf`, `tinyxml2`, `curl`, `assimp`, `fcl`, `octomap`, etc.) onto our `rosdep-*` proxies.
  - Because every proxy switches on the target platform, vendored modules automatically consume **BCR libraries** under `bcr` and **OS libraries** under Linux distro configs from one unified build graph.
- **Targeted upstream patches (`distros/rosdep/patches/`):** Attached via `archive_override` in `vendored.yaml` until upstreamed:
  - `llvm.shared-cxx-runtime.patch`: single shared C++ runtime (`libc++` on `bcr`, system `libstdc++` + `libgcc_s` on OS builds) and exec-config `cc_shared_library` support.
  - `gz-msgs.protoc-from-toolchain.patch`: makes `gz_proto_library` use the active OS `protoc` toolchain instead of hardcoding BCR `protoc`.
  - `ode.private-libccd.patch`: keeps ODE's bundled `libccd` private (`implementation_deps`) so it does not shadow OS `ccd.h` in `fcl`.
  - `qtbase.libstdcxx-16-unordered.patch`: fixes Qt 6.10.2 compilation against Fedora 45's libstdc++ 16.

*(Open item: Qt itself still comes from the BCR on OS builds; moving Qt behind OS proxies is on the roadmap.)*

---

## 4. Packaging: `.deb`, `.rpm`, and `bcr` Tarball Underlays & Images

Packaging is where **"build once, deploy everywhere"** becomes concrete. The architecture uses **one unified install model** (`RosInstallInfo`) with **three output formats** — a portable `bcr` build that runs on any glibc 2.34+ Linux host or `distroless/cc` container without per-distro rebuilds, plus native `.deb` and `.rpm` outputs from the exact same recipes when integrating with a distro's package manager. Module and directory names stay distro-neutral (`rclcpp`, `rosdep-tinyxml2`), while installable package names always include the distribution (`ros-lyrical-rclcpp`, `ros-lyrical-rosdep-tinyxml2`):

| Source | What `rosdep-*` proxies contribute | `:pkg` output | `:image` / Underlay |
|---|---|---|---|
| **Debian / Ubuntu** (`ubuntu-resolute`, `debian-trixie`) | OS package names (`Depends: libtinyxml2-11` / `libtinyxml2-dev`) | Upstream-named `.deb` (`ros-lyrical-rcutils_...deb`) | Base rootfs + locked OS runtime `.deb`s + ROS `.deb`s + `setup.sh` (compatible with `apt` and Docker `:image_load`) |
| **Fedora / RHEL** (`fedora-44`, `fedora-45`, `rhel-10`) | OS package names (`Requires: tinyxml2` / `tinyxml2-devel`) | Upstream-named `.rpm` (`ros-lyrical-rcutils-...rpm`) | Base rootfs + locked OS runtime `.rpm`s + ROS `.rpm`s + `setup.sh` (compatible with `dnf` and Docker `:image_load`) |
| **`bcr`** (glibc 2.34 + libc++) | **Their own installed files** into `/opt/ros/<distro>/{lib,include,share}` + licenses & BCR `source.json` | **Tar layer + JSON manifest** (recording exact ROS + `rosdep-*` transitive deps & versions) | `distroless/cc` base + `ros-lyrical-rosdep-cxx-runtime` + one cached layer per vendored proxy + ROS layers + `setup.sh` |

### Why `bcr` Installs Transitive Third-Party Libraries Separately

- Unlike Ubuntu or Fedora, a `distroless/cc` base image provides nothing beyond glibc.
- Statically linking BCR third-party libraries (`tinyxml2`, `yaml-cpp`, `opencv`, `zstd`, etc.) into ROS shared libraries would cause **ODR violations** at runtime and **LGPL compliance issues**.
- Under `bcr`, each `rosdep-*` proxy's `bcr` branch exposes a shared library (`cc_shared_library`) installed into `/opt/ros/<distro>/lib/` under its own installable package (`ros-lyrical-rosdep-<key>`), alongside `ros-lyrical-rosdep-cxx-runtime` for `libc++.so.1` / `libc++abi.so.1` / `libunwind.so.1`.
- **Relocatable, self-verifying installs:** Shared libraries get stable upstream SONAMEs at link time; the install step rewrites `RUNPATH` with hermetic `patchelf` (`$ORIGIN` for `lib/*.so`, `$ORIGIN/../lib` for `bin/*`, `$ORIGIN/../../lib` for `lib/<pkg>/*`); and a planned `:install_test` per package verifies that every `DT_NEEDED` resolves within the install set and that no vendored dependency's symbols were statically absorbed.

---

## 5. `-runtime` vs `-dev` Variants

One packaging mechanism serves **two distinct use cases**:
1. **Lean robot deployment containers** (runtime only — no headers, CMake files, or static archives).
2. **Developer underlays** that can be extracted or mounted at `/opt/ros/<distro>` to build downstream colcon, CMake, or Bazel workspaces on top of.

`RosInstallInfo` therefore splits every package (both ROS packages and `bcr` `rosdep-*` proxies) into two halves:

- **`-runtime`** (`ros-lyrical-rclcpp`, `ros-lyrical-rosdep-tinyxml2`):
  - Versioned shared libraries (`lib/libfoo.so.N`)
  - Executables (`bin/`, `lib/<pkg>/`)
  - Python packages
  - Runtime `share/<pkg>/` files (launch files, parameter configs, `package.xml`, `.msg`/`.srv`/`.action` definitions read by `ros2 interface show`, environment hooks)
  - `share/ament_index/`
  - Licenses (`share/licenses/<name>/`) and BCR `source.json` (archive URL + sha256 as the source offer)
- **`-dev`** (`ros-lyrical-rclcpp-dev`, `ros-lyrical-rosdep-tinyxml2-dev`):
  - Depends on the exact matching `-runtime` package
  - Headers (`include/`)
  - CMake config/export files (`share/<pkg>/cmake/`) and `lib/pkgconfig/`
  - Unversioned `libfoo.so` linker symlinks and any static archives

Under `bcr`:
- **Robot container (`:image`):** Resolves the JSON manifests transitively and layers `distroless/cc` + `ros-lyrical-rosdep-cxx-runtime` + one layer per vendored `-runtime` proxy (stored once across images on registries and robots) + ROS `-runtime` layers + `setup.sh`.
- **Developer underlay (`:underlay` / `:pkg_dev`):** Layers the matching `-dev` tarballs (both ROS `-dev` and `rosdep-*-dev`) on top of the runtime stack to produce a complete `/opt/ros/<distro>` development prefix.

---

## 6. Current Progress

### Done & Verified Green

- **Tooling (`tools/dev/`):** `update_distros`, `generate_rosdep`, `split_rosdep_os`, `lock_system`, `import_recipes` (full `@rosdistro` dissolution + `:ament_runtime` migration), `setup_workspace` (with automatic submodule init), `save_recipes`, `check_recipes`, `check_deps`, and `propose_change`. All **27/27** unit tests (`//tools/dev/... //tools/ci/... //tools/chores/...`), `buildifier`, and `ruff==0.15.22` pass. `tools/ci/` and `tools/chores/` are untouched.
- **Lyrical `desktop_full` (449 packages) — 100% green across all 6 sources** (`--cache_test_results=no`, single attempt, 0 retries, 0 failures — 7,691 consecutive test runs):
  - `bcr` (glibc 2.34 + libc++): **1286/1286 pass** (23 skipped, 1076s)
  - `ubuntu-resolute`, `debian-trixie`, `fedora-44`, `fedora-45`, `rhel-10`: **1281/1281 pass** each (28 skipped, 957–1021s)
- **Lyrical `--config=ci` (104 repos including `rosidl_dds` + all 7 `system_tests` packages) — 100% green across all 6 sources:**
  - `bcr --config=ci`: **1279/1279 pass** (23 skipped)
  - All 8 `ci.repos` packages: **80/80 pass** across all 6 sources.
- **Rolling `desktop_full` (446 packages) & `--config=ci` (7 `ci.repos` packages) — 100% green across all 6 sources:**
  - `bcr` (glibc 2.34 + libc++): **1254/1254 pass** (23 skipped); `ci.repos`: **79/79 pass**.
  - `ubuntu-resolute`, `debian-trixie`, `fedora-44`, `fedora-45`, `rhel-10`: **1249/1249 pass** each (28 skipped); `ci.repos`: **79/79 pass** each.
  - Includes fixes for rolling upstream changes (`rmw_fastrtps` consolidation, `rclpy` GIL-less `PyErr_WarnFormat` segfault, `rosidl_parser` grammar cache, `mcap` 2.2.0) and ELF symbol isolation (`fastdds.map` hiding `sqlite3*`, `mcap.map` hiding `ZSTD*`/`LZ4*`).
- **Closure & compactness guard rails:** `//closure:talker` passes on `gcr.io/distroless/cc-debian12` for both `lyrical` and `rolling`; `check_deps` reports **0 violations** and **0 rosdep proxy files using `rosdistro`** across all **644 lyrical** and **141 rolling** recipes.
- **Packaging & `-runtime`/`-dev` split:** `.deb`, `.rpm`, `bcr` `.tar` + `.manifest.json`, `:image`, `:image_load`, and runtime/dev underlays (`//:<layer>_runtime`, `//:<layer>_dev`, `//:<layer>_pkgs`, `//:<layer>_pkgs_dev`) work across `bcr` and OS sources with upstream `ros-<distro>-<pkg>[-dev]` naming, automatic OS `-dev` dependency propagation, exact-version `-dev` → runtime pinning, and verified 0-overlap / 0-missing disjointness across 26,555 `desktop` files (318 runtime + 318 dev packages built on `bcr` and `ubuntu-resolute`; 178 runtime + 178 dev `ros_core` RPMs on `fedora-44`; runtime-only `@rcutils//:image_load` verified via `docker run`).
- **Lyrical `--config=rosdistro` (~1,800 packages, 644 recipes, 195 OS-split `rosdep-*` proxies) — 100% green across all 5 OS targets:**
  - `ubuntu-resolute`, `debian-trixie`, `fedora-44`, `fedora-45`, `rhel-10`: **27,614 / 27,614 targets (100% green)** each, exit code 0; all recipe overlays and upstream patches saved back to `distros/lyrical/recipes/` (`check_deps` 0 violations, `buildifier` & `ruff` pass, 27/27 unit tests pass).
- **Windows changes imported:** 46 of 47 ROS package deltas plus runner/toolchain updates imported from `origin/asymingt/add-windows-support-finally` (untested on a Windows host; blocked on staged BCR versions and Windows pip hashes).

### In Progress

- **Lyrical `--config=rosdistro` on `bcr`:** All recipe and `bcr/BUILD.bazel` alias fixes are in place; only `gstjpegparser` in BCR `@gstreamer` (for `gstreamer_ros_babel_fish`) remains before a final cached `bcr` verification pass.
- **Rolling `--config=rosdistro`:** Ready to seed the remaining ~500 `rosdistro.repos` recipes from `distros/lyrical/recipes/` and build `--config=rosdistro` on `bcr` and OS sources.

### Remaining Roadmap

1. Finish the final `bcr` `--config=rosdistro` pass on `lyrical` (`gstjpegparser` in `@gstreamer`) and seed/build `rolling` `--config=rosdistro`.
2. Add hermetic `patchelf` `RUNPATH` rewriting, `:install_test`, and `bcr` distroless container images layered from the JSON manifests.
3. Move Qt behind OS proxies on OS builds and audit `fedora-44`'s GCC 15/16 toolchain headers.
4. Complete Windows host verification once staged BCR/MinGW pins and Windows pip hashes land.
5. Wire `check_recipes`/`check_deps` into CI and add `--release` / `render_modules` for publishing releases.
