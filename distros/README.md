# ROS Central Registry — Development Workspaces (`distros/`)

This directory implements the next-generation Bazel developer and packaging workflow for ROS 2 (`lyrical` and `rolling`). It is completely decoupled from `modules/`, `tools/ci/`, and `tools/chores/`.

**Guiding principle: build once, deploy everywhere.** From a single set of upstream git pins, a single set of recipes, and one hermetic compiler (`hermetic-llvm`), with zero system ROS install:

- **Third-party proxy modules (`rosdep-*`) multiplex across dependency sources** — `bcr` (built from source on glibc 2.34 + shared `libc++`) and five digest-locked Linux distributions (`ubuntu-resolute`, `debian-trixie`, `fedora-44`, `fedora-45`, `rhel-10`).
- **One build graph produces every deployment target:** portable `bcr` tarballs and `distroless/cc` container images, closure-only `cc_binary` images, native `.deb` and `.rpm` packages (`-runtime` and `-dev`), and installable `/opt/ros/<distro>` developer underlays.

---

## How This Departs from the `origin/main` Workflow

| Aspect | Existing Workflow (`modules/` + `tools/ci/`) | New Workflow (`distros/` + `tools/dev/`) |
| --- | --- | --- |
| **Source model** | Immutable release tarballs under `modules/<pkg>/<ver>/`; weekly rollup stitches patches into `ros`. | Real upstream git branches pinned in layered `.repos` files; edits live as normal git commits rolled up into `recipes/<repo>/{overlay,patches}`. |
| **Third-party deps** | Monolithic `rosdistro` module owns all BCR C/C++ deps, `pip_ros`, rules, and flags. | `rosdistro` is dissolved: third-party deps live in distro-neutral `rosdep-*` proxy modules; rules and flags move to their upstream-owning ROS packages. |
| **Dependency sources** | BCR source only (static C++ runtime per `.so`). | 6 hermetic sources selectable via `--config=`: `bcr` (glibc 2.34 + shared `libc++`) and 5 Linux OS distros (native glibc + shared `libstdc++`). |
| **Package discovery** | Static `rosdistro` package lists. | Automatic `package.xml` scan per repo (picks up extra in-repo modules such as `rosidl_dds` and `system_tests`). |
| **Runtime vs. install** | Targets often depend on `@pkg//:ament_package`, pulling in install-time files and large subgraphs. | `:ament_runtime` (`ament_index`) carries all runtime files independently; `:ament_package` depends on `:ament_runtime` and returns no files (enforced by `check_deps`). |
| **Packaging** | Isolated Bazel underlay tarballs only. | Disjoint `-runtime` and `-dev` packages in `.deb`, `.rpm`, and `bcr` `.tar` + `.manifest.json`, plus OCI `:image` across all 6 sources, hermetic `patchelf`, and `:install_test`. |

---

## Directory Layout

```text
distros/
├── lyrical/
│   ├── overrides.MODULE.bazel   # Centralized BCR module version pins for lyrical
│   ├── pyproject.toml           # Python deps for bcr wheels (locked to requirements.txt)
│   ├── repos/                   # Layered git pins (bazel, ros_core, ros_base, desktop,
│   │                            #   perception, simulation, desktop_full, ci, rosdistro)
│   └── recipes/<repo>/          # overlay/ (new files) + patches/ (git format-patch)
├── rolling/                     # Same layout for ROS 2 Rolling
└── rosdep/
    ├── rosdep/                  # Core @rosdep module: platforms, system_packages locks,
    │   ├── container/           #   bwrap rootfs runners & OCI base images (incl. distroless-cc)
    │   ├── packaging/           #   ros_package_archive, ros_package_set, ros_package_image,
    │   │                        #   ros_package_install_test, ros_pkg.py, closure_test
    │   └── platforms/           #   Digest-locked OS/distroless manifests & platform definitions
    ├── rosdep-<key>/            # 206 OS-split (incl. 11 Qt6) + 5 hand-managed proxy modules
    ├── shims/                   # 46 generated rosdep-shim-* modules intercepting transitive BCR deps
    ├── vendored/                # Minimal upstream patches & overrides for 20 vendored BCR modules
    ├── vendored.yaml            # Vendored BCR module pins (Gazebo, sdformat, dartsim, ogre, ...)
    └── os_overrides.yaml        # Per-OS library/include/package metadata for split_rosdep_os
```

---

## Core Features

### 1. Real Git Branches & Layered `.repos` Pins
Each distribution defines non-overlapping layered `.repos` files (`bazel` → `ros_core` → `ros_base` → `desktop` / `perception` / `simulation` → `desktop_full` → `ci` → `rosdistro`). `setup_workspace` clones the requested variant, initializes git submodules recursively, discovers packages by scanning for `package.xml`, and applies each repo's `overlay/` and `patches/` onto a `rcr/<distro>` branch. Updating to newer upstream commits is `update_distros` + `setup_workspace --rebase`; patches merged upstream drop out cleanly.

### 2. Dissolved `rosdistro` Hub & Platform-Multiplexed `rosdep-*` Proxies
- **Rules and build flags live in their owning packages:**
  - `ament_index`, `ament_package`, `ament_underlay` → `@ament_cmake_core`
  - `ros_local_defines`, `ros_exports_header` → `@ament_cmake_ros_core`
  - `generate_version_h` → `@ament_cmake_gen_version_h`
  - `googletest`, `bazel_test_helper` → `@ament_cmake_gtest`; `py_pytest` → `@ament_cmake_pytest`
  - Flags: `@rmw_implementation//:rmw`, `@tracetools//:tracing_enabled_linux`, `@ros_workspace//:install_prefix`, `@rosdep//:linkage` (`--config=portable`).
- **Versionless proxies:** `rosdep-<key>/MODULE.bazel` files carry no version pins; all BCR versions live centrally in `distros/<distro>/overrides.MODULE.bazel` and `distros/rosdep/vendored.yaml`.
- **No silent BCR fallback on OS builds:** Each OS source (`ubuntu-resolute`, `debian-trixie`, `fedora-44`, `fedora-45`, `rhel-10`) links strictly against its digest-locked system packages (including Qt6 via 11 `rosdep-qt6-*` proxies and per-OS locked `moc`/`uic`/`rcc` toolchains) and native `glibc` + `libstdc++`. Under `bcr`, Qt 6.10.2 is compiled from source via upstream BCR `rules_qt@0.1.1` (`qt.compile`), completely decoupled from the legacy `bcr_staging` `qt*` modules. Missing OS C/C++ libraries (e.g. `fcl` on Fedora 45 / RHEL 10) mark affected targets `@platforms//:incompatible`; Python packages fall back to `pip` only where upstream `rosdep` specifies `pip:`.

### 3. Transitive BCR Interception (`vendored.yaml` + `shims/`)
Vendored BCR modules (Gazebo `gz-*`, `sdformat`, `dartsim`, `ode`, `opencv`, `vtk`, `wxwidgets`, `webots`, etc.) often declare direct `bazel_dep()` calls on libraries like `eigen`, `protobuf`, `tinyxml2`, `curl`, `fcl`, or `qtbase`. `//tools/dev:vendor_shims` generates 46 `rosdep-shim-*` modules and wires `local_path_override` so those transitive `bazel_dep()` calls route through `cc_dynamic_facade` to our single `@rosdep-<key>` proxy — guaranteeing one shared library per dependency across the entire DAG on both `bcr` and OS builds.

### 4. One Shared C++ Runtime & Hermetic OS Test Execution
- **Shared C++ runtime (`llvm.shared-cxx-runtime.patch`):** Under `bcr`, every binary and shared library dynamically links a single shared `libc++.so.1` + `libc++abi.so.1` + `libunwind.so.1`. Under OS sources, targets link the distro's `libstdc++.so.6` + `libgcc_s.so.1` via versioned stubs. `--config=portable` (`--dynamic_mode=off`) keeps static archives.
- **Hermetic OS tests (`bwrap`):** `bazel test --config=<os>` executes tests inside a minimal `bwrap` rootfs assembled from that distro's locked base image and runtime packages — no Docker daemon or host OS install required.
- **Closure verification:** `//closure:talker` runs `@demo_nodes_cpp//:talker` inside `gcr.io/distroless/cc-debian12` using only its Bazel runfiles closure and asserts the exact set of ROS packages present.

### 5. Packaging: `-runtime` / `-dev` Split, `patchelf`, `:install_test`, & OCI Images
Every ROS package and workspace layer supports disjoint `-runtime` (`ros-<distro>-<pkg>`) and `-dev` (`ros-<distro>-<pkg>-dev`) packaging with exact-version `-dev` → `-runtime` pinning and automatic OS `-dev` dependency propagation:

| Source | Package Format | Container Base (`:image` / `:image_load`) |
| --- | --- | --- |
| **`bcr`** (glibc 2.34 + `libc++`) | `.tar` + `.manifest.json` | `gcr.io/distroless/cc-debian12` + deduplicated `bcr` deps layer |
| **`ubuntu-resolute`**, **`debian-trixie`** | `.deb` | Ubuntu 26.04 rootfs tarball / Debian 13 base image |
| **`fedora-44`**, **`fedora-45`**, **`rhel-10`** | `.rpm` (hermetic `rpmbuild`) | Fedora 44 / 45 / Rocky Linux 10 base images |

Under `bcr`:
- **Tier 1 + Tier 2 transitive bundling:** `_package_deps_aspect` harvests transitive `CcSharedLibraryInfo`/`CcInfo` `.so` libraries (Tier 1) and explicit `RosdepBcrBundleInfo` FHS assets (Tier 2) alongside `@llvm//runtimes/cxxstdlib:cxx_runtime` into a single deduplicated third-party deps layer (excluding `.so`s already shipped by ROS layers).
- **Hermetic `patchelf` (`0.19.1`):** Rewrites ELF `DT_RUNPATH` to `$ORIGIN`-relative paths (`$ORIGIN`, `$ORIGIN:$ORIGIN/../lib`, etc.) across all `bcr` ROS tarballs and third-party deps layers.
- **Install verification (`:pkg_install_test` & `//:<variant>_install_test`):** Inspects every ELF binary and `.so` across a package or entire ROS stack (`ros_core`, `desktop_full`) to verify zero unresolved `DT_NEEDED` symbols outside the glibc/distroless-cc floor and zero non-`$ORIGIN` `RUNPATH` entries.

---

## Developer Quickstart

```bash
# 1. Refresh upstream .repos pins (optional)
bazel run //tools/dev:update_distros -- --distro lyrical

# 2. Generate a workspace for a distribution and variant
bazel run //tools/dev:setup_workspace -- --distro lyrical --variant desktop_full --workspace workspace_dev

# 3. Build and test against any of the 6 dependency sources
cd workspace_dev
bazel test --config=desktop_full                                   # bcr (glibc 2.34 + libc++)
bazel test --config=desktop_full --config=ubuntu-resolute          # Ubuntu 26.04 in bwrap
bazel test --config=ci --config=fedora-44                          # ROS CI subset on Fedora 44
bazel build --config=rosdistro --config=rhel-10                    # Full rosdistro on Rocky 10

# 4. Package (.deb / .rpm / bcr .tar), verify ELF closure, and build OCI images
bazel build //:desktop_full_pkgs //:desktop_full_pkgs_dev          # bcr runtime + dev tars
bazel build --config=ubuntu-resolute //:ros_core_pkgs              # Ubuntu .deb packages
bazel build --config=fedora-44 //:ros_core_pkgs                    # Fedora .rpm packages
bazel test //:desktop_full_install_test                            # Verify all bcr ELFs
bazel build @rcutils//:image                                       # bcr distroless/cc image
bazel run --config=ubuntu-resolute @rcutils//:image_load           # Load into Docker/Podman

# 5. Roll local edits in workspace_dev/src/ back into recipes and validate
cd ..
bazel run //tools/dev:save_recipes -- --distro lyrical --workspace workspace_dev --message "Fix foo"
bazel run //tools/dev:check_deps -- --distro lyrical
bazel test //tools/dev/... //tools/ci/... //tools/chores/...
```

---

## Current Status

| Check | `lyrical` | `rolling` |
| --- | --- | --- |
| **`--config=rosdistro` build (all 6 sources)** | **27,614 / 27,614** (6/6 green) | **23,985 / 23,985** (6/6 green) |
| **`--config=desktop_full` tests (all 6 sources, 0 retries)** | **1,286** (`bcr`) / **1,281** (5 OSes) | **1,254** (`bcr`) / **1,249** (5 OSes) |
| **`--config=ci` (`ci.repos`) tests (all 6 sources)** | **80 / 80** (6/6 green) | **79 / 79** (6/6 green) |
| **`//closure:talker` (`distroless/cc-debian12`)** | **PASS** | **PASS** |
| **`check_deps` (violations / `rosdistro` refs)** | **0 / 0** (644 recipes) | **0 / 0** (612 recipes) |
| **`bcr` `//:ros_core_install_test` & `//:desktop_full_install_test`** | **PASS** (181 & 374 tars + 58 `.so`s) | wired via `workspace_templates.py` |
| **Tooling unit tests, `buildifier`, `ruff==0.15.22`** | **27 / 27 PASS**, lint **PASS** | **27 / 27 PASS**, lint **PASS** |

*Note: On `fedora-45` and `rhel-10`, ~187 Gazebo targets (`gz_physics_vendor`, `gz_sim_vendor`, `ros_gz_sim*`) are cleanly marked `@platforms//:incompatible` because those distros do not package `fcl`.*

---

## Remaining Work

1. **Windows, macOS, and `aarch64`:** 46 of 47 Windows ROS package deltas are imported, but Windows host builds await staged BCR/MinGW pins and Windows pip hashes; macOS and `aarch64` (platform locks already present) are not yet exercised.
2. **CI & release publishing:** Wire `check_recipes` / `check_deps` and multi-source build/test jobs into GitHub Actions, add `qemu` support for cross-arch RPM tests, and implement `--release` / `render_modules` for publishing releases.
