# Overview

This directory is work in progress towards developer tooling that builds ROS distributions with
Bazel straight from upstream development branches. A developer (or, later, an agent in CI) sets up
a workspace for a distribution and variant, fixes Bazel files and code in place, and rolls those
fixes up into recipes that are committed alongside the upstream pins they were made against. Every
RCR commit that touches a recipe therefore records which upstream change the Bazel change
corresponds to.

This inverts how the RCR is maintained today. The dev workspace becomes the source of truth for
the Bazel files, kept in step with upstream development continuously. The registry modules in
`../modules` are then generated from it: when ros/rosdistro tags a release, the workspace is checked
out at the exact commit of each released package, fixed where needed, and rendered into new
registry module versions in a pull request (see [Releases](#releases-rendering-registry-modules)).
In short, the dev workspace is for developers, and it is what produces the registry modules for
stable releases, which are designed to be immutable releases for production.

Contents:

- [How development works](#how-development-works) and [Releasing with bloom](#releasing-with-bloom):
  background on how upstream ROS is developed and released.
- [Directory layout](#directory-layout): what lives where under `distros/`.
- [Distributions](#distributions): the layered `.repos` files that pin upstream sources.
- [Design](#design): goals, rosdep proxy modules, recipes, packaging and compact dependency chains.
- [Developer workflow](#developer-workflow): set up, fix in place, roll up, commit.
- [Releases](#releases-rendering-registry-modules): turning a rosdistro release into registry modules.
- [Agents in CI](#agents-in-ci): running the same loop unattended.
- [Tools](#tools) and [Status and roadmap](#status-and-roadmap).

# How development works

ROS development is federated. There is no single ROS repository: packages live in hundreds of
repositories owned by different people and organizations. What ties them together is
[ros/rosdistro](https://github.com/ros/rosdistro), which has one `distribution.yaml` per
distribution. For each repository, that file records where its source lives, where its
documentation is built from, and which released version belongs to the distribution.

Most development happens against `rolling`, the continuously updated development distribution. A
repository's default branch (often called `rolling`, `main` or `master`) usually targets it.

Many repositories also keep a separate branch for each stable distribution they support, such as
`humble`, `jazzy` or `lyrical`. A stable distribution promises a stable API and ABI for its
lifetime, so maintainers selectively backport changes from `rolling` to these branches. Backports are
mostly bug fixes. New features are backported only when they don't break the API or ABI.

Smaller repositories often have a single branch that serves every distribution. Some have no
public development branch at all, and only their releases are published (see
[Repositories that can't be pinned](#repositories-that-cant-be-pinned)).

# Releasing with bloom

Maintainers release packages with [bloom](https://github.com/ros-infrastructure/bloom). A release
of one repository into one distribution works like this:

1. The maintainer bumps the version in each `package.xml`, updates the changelogs, and tags the
   upstream repository with that version, for example `32.0.3`.
2. `bloom-release` imports that tag into the repository's *release repository*. For ROS 2, release
   repositories live in the [ros2-gbp](https://github.com/ros2-gbp) GitHub organization, for
   example [ros2-gbp/rclcpp-release](https://github.com/ros2-gbp/rclcpp-release). The imported
   source is tagged `upstream/<version>`.
3. bloom creates one release branch per package and per distribution. It applies any
   uses an increment to capture packaging logic changes, and tags the result
   `release/<distro>/<package>/<version>-<increment>`, for example
   `release/lyrical/rclcpp/32.0.3-1`. It also generates the Debian and RPM packaging branches the
   build farm uses.
4. bloom opens a pull request against ros/rosdistro that sets the repository's `release` version
   for that distribution to `<version>-<increment>`. Once it merges, the
   [ROS build farm](https://build.ros2.org) builds binary packages from the release repository.

The *increment* starts at 1 for each new upstream version. It goes up when the same upstream
version is released again, for example because the release patches or packaging changed.

The release repositories are currently what the ROS Central Registry builds from. Each module's
`source.json` points at a `release/<distro>/<package>/<version>-<increment>` tarball on ros2-gbp,
and the RCR adds its own suffix for its Bazel-specific patches and overlays: `32.0.3-1.rcr.1` is
the RCR's second packaging of rclcpp `32.0.3-1`.

# Directory layout

```
distros/
├── README.md                        this file
├── <distro>/                        one per distribution (lyrical, rolling)
│   ├── repos/<layer>.repos          upstream pins, one layered vcs2l file per variant (generated)
│   ├── repos/bazel.repos            repositories outside rosdistro the Bazel files need (generated)
│   ├── releases/<tag>.repos         pins for a rosdistro release, to render registry modules (planned)
│   ├── recipes/<repo>/              what makes one upstream repository build with Bazel
│   │   ├── overlay/                 new files, relative to the repository root
│   │   │   └── <package_path>/      MODULE.bazel, BUILD.bazel, ... for each package
│   │   └── patches/                 changes to upstream files (git format-patch, applied in order)
│   ├── overrides.MODULE.bazel       known-good BCR versions, include()d by the workspace MODULE.bazel
│   ├── pyproject.toml               Python requirements for the distribution (locked with uv)
│   └── cargo.toml                   Rust crates for the distribution
└── rosdep/
    ├── keys.yaml                    rosdep key -> the targets its proxy owns
    ├── rosdep/                      the `rosdep` module: where third-party dependencies come from
    │   ├── BUILD.bazel              the dep_source constraint (bcr, ubuntu-resolute, ...)
    │   ├── defs.bzl                 rosdep_system_library, for libraries from system packages
    │   ├── system_packages/         extension: repositories for the packages a lock file names
    │   └── platforms/               a platform, apt manifest and lock file per system source
    └── rosdep-<key>/                proxy Bazel module for one rosdep key
        ├── BUILD.bazel              the targets packages use, selecting on the dep source
        ├── bcr/BUILD.bazel          the library built from its BCR module
        └── <source>/BUILD.bazel     the library from <source>'s system packages (if supported)
```

# Distributions

Each `<distro>/repos/` directory holds a stack of layered [vcs2l](https://github.com/ros-infrastructure/vcs2l)
repository files, one per ROS 2 variant plus one for everything else:

| File | Extends | Adds |
|---|---|---|
| `ros_core.repos` | — | the repositories `ros_core` needs |
| `ros_base.repos` | `ros_core.repos` | what `ros_base` needs on top of `ros_core` |
| `desktop.repos` | `ros_base.repos` | what `desktop` needs on top of `ros_base` |
| `perception.repos` | `ros_base.repos` | what `perception` needs on top of `ros_base` |
| `simulation.repos` | `ros_base.repos` | what `simulation` needs on top of `ros_base` |
| `desktop_full.repos` | `desktop.repos`, `perception.repos`, `simulation.repos` | what `desktop_full` needs on top of those |
| `rosdistro.repos` | `desktop_full.repos` | every other repository in that distribution's `distribution.yaml` in [ros/rosdistro](https://github.com/ros/rosdistro) |

Each file lists only the repositories its layer adds, and names the files below it with vcs2l's
`extends` key. Importing a file imports everything it extends too, so `desktop.repos` checks out
the whole `desktop` variant and `rosdistro.repos` checks out the whole distribution. vcs2l resolves
`extends` relative to the file, so pass it with `--input` rather than on stdin:

```bash
vcs import --input distros/rolling/repos/desktop.repos src
```

Which repositories a variant needs comes from its metapackage in
[ros2/variants](https://github.com/ros2/variants): the `package.xml` on that distribution's branch
names the packages it depends on, and their dependencies are followed transitively through each
package's released `package.xml`. Every dependency type counts, test dependencies included, the
same way the RCR computes its own variants. A repository can appear in more than one of
`desktop`, `perception` and `simulation`, because neither of those builds on the others;
`desktop_full` imports all three, and the duplicate entries are identical.

Every repository is pinned to the commit at the tip of the development branch named in its
`source` entry. A repository with no `source` entry uses its `doc` entry instead. The branch name
is the trailing comment on each `version:` line.

Regenerate every distribution, or a single one:

```bash
bazel run //tools/dev:update_distros
bazel run //tools/dev:update_distros -- --distro rolling
bazel run //tools/dev:update_distros -- --distro lyrical --repo rclcpp   # only move rclcpp's pin
```

Don't edit these files by hand. The generator:

- leaves a file untouched unless at least one pin changed;
- keeps the previous pin, marked stale, if a branch can't be resolved but the repository URL is
  unchanged;
- lists repositories it can't pin as comments at the end of the layer that needs them;
- writes nothing for a distribution if it can't read every `package.xml` it needs, rather than
  writing incomplete layers.

## Repositories that can't be pinned

This is a snapshot from 2026-12-01, generated against ros/rosdistro at
[`7e3d57f`](https://github.com/ros/rosdistro/tree/7e3d57f7bad4a219d375ad3e1a23bcb20ff6eaa8).
The comment blocks at the end of each layer are always up to date.

**Legend:** ✓ pinned · **R** release-only (no development branch) · **B** the branch named in
rosdistro doesn't exist (branch name in brackets) · **G** repository deleted or private · — not
in that distribution

| Repository | humble | jazzy | lyrical | rolling |
|---|---|---|---|---|
| `ifm3d_core` | R | R | R | R |
| `libg2o` | R | R | R | R |
| `picknik_ament_copyright` | R | R | R | R |
| `radar_msgs` | R | R | R | R |
| `hebi_hardware` | B (`main`) | B (`main`) | ✓ | B (`main`) |
| `jsk_common` | — | R | ✓ | R |
| `nonpersistent_voxel_layer` | R | R | ✓ | — |
| `opencv_apps` | — | R | R | — |
| `ompl` | R | ✓ | ✓ | ✓ |
| `gazebo_ros_pkgs` | ✓ | R | — | — |
| `sick_scan_xd` | ✓ | ✓ | R | — |
| `qml_ros2_plugin` | B (`master`) | ✓ | B (`master`) | — |
| `swri_console` | B (`jazzy`) | B (`jazzy`) | ✓ | ✓ |
| `sdformat_urdf` | B (`ros2`) | ✓ | ✓ | ✓ |
| `scenario_execution` | G | ✓ | ✓ | — |
| `andino` | B (`humble`) | — | — | — |
| `schunk_svh_ros_driver` | B (`ros2-humble`) | — | — | — |
| `pcam_driver` | G | — | — | — |
| `clearpath_mecanum_drive_controller` | R | — | — | — |
| `marvelmind_ros2_msgs` | R | — | — | — |
| `topic_based_ros2_control` | R | — | — | — |
| `cm_executors` | — | B (`master`) | — | — |
| `rosbot_mavlink_bridge` | — | B (`jazzy`) | — | — |
| `beckhoff_ads_driver` | — | R | — | — |
| `rclgd` | — | R | — | — |
| `rdl` | — | R | — | — |
| **Repositories pinned** | **883** | **862** | **750** | **728** |

# Design

## Goals

1. **Third-party dependencies go through `rosdep-<key>` proxy modules**, not through the
   `rosdistro` module. Each proxy does a `bazel_dep` on the BCR module that provides the rosdep key
   and adds what ROS packages need on top: `ament_package` targets for packaging and
   `cc_shared_library` targets where one dynamic copy is required.
2. **A workspace is a set of local modules.** A repository can hold several packages, so the
   workspace root `MODULE.bazel` has one `local_path_override` per package, several of them pointing
   into the same repository. The Bazel files come from the latest version of each package in
   `../modules`; most of the work is copying and repackaging them.
3. **A workspace can be serialised to debs, rpms or `:tar` layers** above a distribution's base
   image (with [rules_img](https://github.com/bazel-contrib/rules_img)), using the techniques in
   [ros-build-infra-party](https://github.com/asymingt/ros-build-infra-party). This needs one global
   switch for every third-party dependency between a hermetic `bazel_dep` on the BCR and the
   distribution's own library: the [dependency source](#dependency-sources-and-packaging).
4. **Dependency chains are as compact as possible.** An `ament_package` target may only appear in the
   `deps` of another `ament_package` target, so intermediate targets never pull in the large bundles
   of files that packaging needs.
5. **Registry modules are generated, not hand-maintained.** The dev workspace tracks upstream
   development; a rosdistro release is built from the same recipes at the released commits and
   rendered into `../modules/<package>/<version>/` for the registry.

## What exists today

Measured on the latest version of each of the 1,811 modules in `../modules`:

- The overlays reference `@rosdistro//cc:*` about 14,000 times, across 414 distinct third-party
  targets, plus `@rosdistro//ament:*` (1,592), `@rosdistro//python:*` (292), `@rosdistro//cc/gz:*` (94)
  and `@rosdistro//rust:*` (2).
- The `rosdistro` module does four jobs at once: the ament rules (`ament_package`, `ament_index`,
  `ament_underlay` and the colcon install templates), the third-party C/C++ hub (`overlay/cc`, 323
  BCR `bazel_dep`s), the Python hub (`pip_ros`) and the Rust rules.
- `ament_package` already produces a per-package `:tar` and an `AmentPackageInfo` provider that
  `ament_underlay` combines into one tarball per variant.
- Goal 4 is mostly followed but not enforced: outside `ament_package` itself, 744 `ament_index`
  targets and 10 `launch_ros_binary` targets depend on another package's `:ament_package`.

## rosdep proxy modules

Each rosdep key a distribution uses gets a module in `rosdep/rosdep-<key>/`:

- `MODULE.bazel` has a `bazel_dep` on each BCR module the key needs.
  - **Libraries have no version** (`bazel_dep(name = "tinyxml2")`). Each distribution's
    `overrides.MODULE.bazel` pins every one with `single_version_override`, so adding another module
    to a workspace can't move a library the way minimal version selection would (it picks the highest
    version anything asks for). `generate_rosdep write` adds a pin for each new library, seeded from the
    RCR `rosdistro` module; `setup_workspace` refuses to write a workspace while one is missing.
    Pinning showed the problem was real: minimal version selection had already moved three libraries
    past the versions the proxies asked for (`abseil-cpp` 20250512.1 to 20260526.0, `sqlite3` to
    3.53.2, `tinyxml2` 10.0.0 to 11.0.0), so the pins carry the versions the workspace actually builds
    with. A seeded pin is only a starting point: check it against `bazel mod graph`.
  - **Rule sets** (`rules_cc`, `platforms`, `llvm`, ...) state a minimum version, because the
    toolchain and the rest of the workspace have to agree on them.
  - **No proxy depends on the `rosdistro` module.** The generator replaces what the copied targets
    still took from it (`clang-format` and `clang-tidy` come from `@llvm//tools`, `pybind11` from
    `pybind11_bazel`'s own extension, `.bzl` helpers and `config_setting`s are copied in) and refuses
    to write a proxy that would need it; `check_deps` fails if one does.
- `BUILD.bazel` keeps the target names packages already use, so moving a package over is a
  mechanical relabelling (`@rosdistro//cc:eigen` becomes `@rosdep-eigen//:eigen`):
  - `cc_library` facades for the key and any finer-grained targets (e.g. `boost.asio`);
  - `cc_shared_library` targets (`*_shared`) where packages need one dynamic copy;
  - `:ament_package`, which carries the library files and licence for packaging with the `bcr`
    source, and the system package names to depend on with a system source;
  - a subpackage per [dependency source](#dependency-sources-and-packaging) (`bcr/`,
    `ubuntu-resolute/`, ...) that the targets above `select()` between.

The contents are copied out of the `rosdistro` module's `overlay/cc/BUILD.bazel` and `MODULE.bazel`,
not rewritten. Which targets belong to which key is worked out by matching the rosdep keys each
package names in its `package.xml` against the `@rosdistro//cc:*` labels in its overlay, across every
module; the few that can't be matched are listed for a person to assign.

## Recipes

A recipe makes one upstream repository build with Bazel. It is the difference between the pinned
upstream commit and a working Bazel checkout of it:

- `overlay/` holds every file that doesn't exist upstream, laid out relative to the repository root,
  so a package at `rclcpp/` in the `rclcpp` repository has `overlay/rclcpp/MODULE.bazel` and
  `overlay/rclcpp/BUILD.bazel`.
- `patches/` holds changes to files that do exist upstream, as `git format-patch` output so each
  keeps its author and message (for example, a link to the upstream pull request).
- The upstream commit a recipe applies to is the repository's pin in `repos/`; it isn't repeated in
  the recipe. A recipe and the pin it was saved against change in the same commit, and CI checks
  that every recipe applies cleanly to its pin.

The first recipes are imported from the latest version of each package in `../modules`:

| From `modules/<pkg>/<latest>/` | To `<distro>/recipes/<repo>/` |
|---|---|
| `MODULE.bazel` | `overlay/<package_path>/MODULE.bazel`, with third-party `rosdistro` dependencies replaced by `rosdep-<key>` dependencies |
| `overlay/**` | `overlay/<package_path>/**`, with `@rosdistro//cc:X` relabelled to `@rosdep-<key>//:X` |
| `patches/*.patch` | `patches/`, re-rooted under `<package_path>/` and converted to `git format-patch` form |

Patches written against release tarballs don't always apply to development branches. The importer
tries each one against the pinned checkout and reports those that fail, for a developer to fix with
the [workflow](#developer-workflow) below.

## Dependency sources and packaging

The aim is to turn a dev workspace into debs, rpms and container images for ROS packages, using the
approach in [ros-build-infra-party](https://github.com/asymingt/ros-build-infra-party), and to test
them against the distribution they are for:

```
bazel build --config=desktop_full --config=ubuntu-resolute //:deb
```

The hard part is dependencies. A deb for Ubuntu must link against Ubuntu's own libraries and declare
them in `Depends:`, while a self-contained `:tar` layer or a registry module builds everything from
source. The `rosdep` module (`rosdep/rosdep/`) holds the switch between the two.

### The dependency source is part of the target platform

- **Sources.** `@rosdep//:dep_source` is a `constraint_setting` with one value per source:
  - **`bcr`** (the default): every proxy builds its library from the BCR module, as today.
  - **`ubuntu-resolute`, `debian-trixie`, `fedora-44`, `fedora-45`, `rhel-10`**: proxies use the
    headers and shared libraries from that distribution's packages.
- **Why a platform and not a flag.** Ubuntu's libraries are built with GCC against libstdc++ and the
  distribution's glibc, while the hermetic toolchain defaults to libc++ and glibc 2.34. Linking the
  two breaks as soon as a `std::string` crosses between them. The `@llvm` toolchain can target the
  same ABI: it has `@llvm//constraints/libc:gnu.<version>` and
  `@llvm//constraints/cxxstdlib:libstdcxx.<gcc version>` constraints, building libstdc++ from source.
  So each source is a platform that sets all three at once:

  ```python
  platform(
      name = "ubuntu-resolute-x86_64",
      constraint_values = [
          "@platforms//cpu:x86_64",
          "@platforms//os:linux",
          "@llvm//constraints/libc:gnu.2.43",               # resolute's libc6
          "@llvm//constraints/cxxstdlib:libstdcxx.15.2.0",  # resolute's default gcc
          "@rosdep//:ubuntu-resolute",
      ],
  )
  ```

  A constraint of the target platform also leaves tools built for the exec platform (rosidl
  generators, protoc, Rust build scripts) on the host's BCR build, which a Starlark flag wouldn't:
  those propagate into the exec configuration.
- **Architectures.** Each source has an `x86_64` and an `aarch64` platform
  (`@rosdep//platforms:<source>-<cpu>`), and each lock file has packages for both; the glibc and
  libstdc++ versions are the same on both architectures in every source so far.
- **Using it.** `setup_workspace` writes configs into the workspace's `.bazelrc`:
  `--config=<source>-x86_64` and `--config=<source>-aarch64` select a platform, and
  `--config=<source>` is the host's architecture. Each puts its platform in the output directory
  name, so sources and architectures keep their own outputs and switching doesn't rebuild. The host
  architecture's platform is also added as an execution platform after the host's, so tests (which
  need an execution platform with every target constraint) have somewhere to run while build actions
  stay on the host; a cross-compiled build can't run its tests here.
- **No sysroot from packages.** Earlier drafts built against a sysroot unpacked from the base image.
  The toolchain's glibc stubs and libstdc++ at the right versions give the same ABI without one; only
  the third-party libraries themselves come from packages.

### Toolchain: upstream hermetic-llvm

libstdc++ needs a newer [hermetic-llvm](https://github.com/hermeticbuild/hermetic-llvm) than the
RCR's patched 0.8.25: 0.8.25 only offers libstdc++ as a dynamic runtime, and Bazel picks the static
runtime for every default `cc_binary`, `cc_test` and `cc_shared_library`. So
`<distro>/overrides.MODULE.bazel` points the dev workspace's `llvm` at a commit on upstream main
with an `archive_override`, without the RCR's llvm patches. Three things follow, handled in the
`.bazelrc` `setup_workspace` writes:

- Upstream enables `supports_dynamic_linker` on Linux, so every `cc_library` would also link its own
  `lib<name>.so`, colliding with the recipes' `cc_shared_library` targets of the same file name. The
  workspace disables the feature (0.8.25 didn't have it).
- Upstream's header search paths are relative to the execroot, which cargo build scripts (cc-rs,
  run from `CARGO_MANIFEST_DIR`) can't resolve; the RCR patched this. The workspace symlinks the
  execroot into build script directories instead, as it already did on macOS.
- **Known gap:** upstream links libstdc++ (and libc++) statically into every shared library, while a
  system library such as Ubuntu's `libtinyxml2.so.11` uses the distribution's `libstdc++.so.6`. A
  process can then hold several copies of the C++ runtime. That works for the interfaces tested so
  far, but is the problem the RCR's `shared_cxx_runtime.patch` solved for libc++ (one runtime per
  process, as shared libraries). Porting that to libstdc++, ideally upstream, is the next toolchain
  step; it also matters for the `bcr` source, which loses that patch under the override.

### System packages are locked, not resolved at build time

There are five system sources so far, each a manifest and a lock file in `rosdep/rosdep/platforms/`:

| Source | Archive | glibc | libstdc++ (runtime → toolchain) |
|---|---|---|---|
| `ubuntu-resolute` | `snapshot.ubuntu.com`, main + universe | 2.43 | 16 pre-release → 15.2.0 |
| `debian-trixie` | `snapshot.debian.org`, main | 2.41 | 14.2.0 → 14.2.0 |
| `fedora-44` | release repository, Koji URLs | 2.43 | 16.0.1 pre-release → 15.2.0 |
| `fedora-45` | release repository, Koji URLs | 2.44 | 16.2.1 → 16.1.0 |
| `rhel-10` | UBI 10 + EPEL 10, Koji URLs for EPEL | 2.39 | 14.4.1 → 14.3.0 |

The toolchain's libstdc++ is the newest `@llvm` offers that isn't newer than the distribution's
runtime: an older libstdc++ is always compatible with a newer runtime, never the other way round.

- **Manifests** (`<source>.yaml`) name the archive, the architectures and the development packages
  the proxies use. Two formats:
  - `apt`: a snapshot timestamp, suites and components. Snapshots never change.
  - `rpm`: repository URLs. Fedora has no snapshot service and its updates repositories drop old
    builds, so manifests use the frozen release repositories and the lock records each package's
    [Koji](https://koji.fedoraproject.org) URL first: Koji keeps every build at a fixed path, so a
    lock keeps working after a release moves to the archive. UBI packages only have repository URLs,
    so a `rhel-10` lock can need refreshing when Red Hat prunes old builds.
- **`bazel run //tools/dev:lock_system -- <source>`** resolves the dependency closure (Debian
  `Depends`/`Provides`, or rpm capabilities such as `libc.so.6()(64bit)` and file paths; rpm's rich
  boolean dependencies are left out) and writes `<source>.lock.json`: every package per architecture
  with its version, URLs and sha256. Moving to a newer archive is a reviewable change to these two
  files, like a `.repos` pin bump.
- **The module's `system_packages` extension** (`@rosdep//system_packages:extensions.bzl`) reads each lock file and creates a
  repository per package. Debs are unpacked with Bazel's own `.deb` and `.tar.*` support; rpms with
  the same pinned `bsdtar` binary `tar.bzl` uses, since Bazel can't read rpm payloads. A hub
  repository per source selects the architecture: `@rosdep_fedora_44//tinyxml2-devel:hdrs`. Each
  package exposes `:hdrs`, `:libs`, `:files` and `:data` (the deb's data tarball or the rpm, for image
  layers).
- **Licensing:** only redistributable archives belong in a manifest. `rhel-10` uses Red Hat's freely
  redistributable UBI repositories plus EPEL, never subscription content; the resulting rpms install
  on RHEL with EPEL enabled, as ROS's own RHEL packages always have. Never list proprietary SDKs.

We use our own small extension rather than [rules_distroless](https://github.com/bazel-contrib/rules_distroless)'
`apt` for building against packages: its C/C++ import reads `data.tar.xz` with the host's `tar`,
while Ubuntu has shipped `data.tar.zst` since 21.10, it has no rpm support, and it links whole
dependency closures (including `libc6`) where we only want the library itself. rules_distroless
remains the right tool for assembling Debian and Ubuntu base images (below).

### Scaling to hundreds of keys

- **Only what is used is fetched.** Every package in a lock file becomes a repository, but Bazel
  only downloads and unpacks the ones a target references: in practice each used library's
  development and runtime package, not the whole closure. Reading a lock file costs milliseconds.
- **Each package is downloaded once per machine.** The repository cache is keyed by sha256, so a
  package is shared across workspaces, branches, and between builds and image layers.
- **Each package is unpacked once per machine.** The package repositories are marked reproducible,
  so Bazel's repository contents cache shares the unpacked trees across workspaces instead of each
  workspace keeping its own copy under `external/`.
- **Analysis is cheap:** a system library is one small rule with no compile actions, far less than
  the BCR source targets it replaces. Large development packages (Boost, Qt, OpenCV) still stage
  many headers into each compile's sandbox, exactly as their BCR builds do today; Bazel reuses
  sandbox directories between actions, which keeps that in check.
- **One system layer per source.** Each hub has `//:all_data`, every package's payload for the
  architecture, so images can put all system dependencies in one layer that is identical for every
  variant and for the test image, and so is stored and pulled once.

### Proxy shape

A proxy keeps the labels packages already use and moves each source into its own package, so
library file names don't change:

```
rosdep-tinyxml2/
├── BUILD.bazel               :tinyxml2 and :tinyxml2_library, select()ing on @rosdep//:dep_source
├── bcr/BUILD.bazel           cc_shared_library over @tinyxml2//:tinyxml2
├── debian-trixie/BUILD.bazel rosdep_system_library over libtinyxml2-dev and libtinyxml2-11
├── fedora-44/BUILD.bazel     ... over tinyxml2-devel and tinyxml2
├── fedora-45/BUILD.bazel
├── rhel-10/BUILD.bazel
└── ubuntu-resolute/BUILD.bazel
```

`rosdep_system_library` (in `@rosdep//:defs.bzl`) provides:

- `CcInfo` with the package's headers (as system includes) and its shared library, linked by
  soname (`libtinyxml2.so.11`), so `DT_NEEDED` matches what the runtime package installs;
- `CcSharedLibraryInfo`, so the same target stands in for the proxy's `cc_shared_library` in
  `dynamic_deps` and nothing builds a second copy;
- `RosdepSystemInfo`, the runtime packages (`libtinyxml2-11`) for packaging to turn into `Depends:`.

A proxy without a branch for a source fails to build for it; the generator (`generate_rosdep`) will
add branches from rosdep's own resolution of each key to apt and dnf names (the
[extended rosdistro cache](https://tfoote.github.io/rosdistro/) already records them, with versions).

### Only rosdep keys come from the system

Packages released through rosdistro, including `fastcdr`, `fastdds`, `cyclonedds` and `zenoh` that
have proxies today, are always built from our recipes, in every source. That keeps the ROS ABI under
our control and avoids mixing `packages.ros.org` debs into a build. Ubuntu does ship
`libfastcdr-dev`, for example, but not necessarily at the version a distribution's `fastdds`
expects. A per-key opt-in in `keys.yaml` can be added later if one is ever needed.

Version skew is expected: resolute has tinyxml2 11.0.0, the BCR 10.0.0. Recipes that hit API
differences fix them upstream or `select()` on the source, and CI builds both.

### From ament_package targets to debs, rpms and images

- **The package graph is the deb graph.** Because an `ament_package` may only depend on other
  `ament_package` targets ([compact chains](#compact-dependency-chains)), walking them from a
  variant's root packages visits exactly the `package.xml` dependency graph. Each `ament_package`
  will return a provider with its name and version, an install-tree `pkg_files` under
  `/opt/ros/<distro>` (`lib/`, `include/`, `share/<pkg>/`, `lib/python3.X/site-packages`), its direct
  ROS dependencies and, in a system source, the runtime packages its proxies need.
- **One deb per ROS package,** named as bloom names them (`ros-lyrical-rcutils`), with
  `Depends: ros-lyrical-<dep> (= <version>)` for ROS dependencies (exact, because the ABI is only
  guaranteed for one build) plus the system runtime packages. `//:deb` collects them for the
  selected variant; one deb for everything would throw the dependency information away. Versions
  follow the package.xml version plus `-1<codename>.<snapshot timestamp>`. rpms are the same with
  `Requires:` and dnf names.
- **One tar per package feeds everything.** The deb's `data.tar`, the rpm payload and the image
  layers contain the same bytes, so what is tested in the image is what ships.
- **Images merge layers.** Docker and overlayfs allow about 127 layers and `desktop_full` has around
  400 packages, so images stack a few merged layers (per variant layer: `ros_core`, `ros_base`, ...)
  rather than one per package. The base is the distribution's own image pulled by digest with
  [rules_img](https://github.com/bazel-contrib/rules_img), plus a rules_distroless layer with the
  runtime packages from the lock file and their dpkg status entries, so apt still knows what is
  installed. A distroless base without apt or dpkg couldn't check that the debs install.
- **Relocatable install trees.** Installed binaries can't rely on Bazel runfiles: `ament_package`
  needs `$ORIGIN`-relative rpaths into `/opt/ros/<distro>/lib`, the ament index under
  `share/ament_index`, and the environment (`AMENT_PREFIX_PATH`, `PYTHONPATH`, `LD_LIBRARY_PATH`) set
  in the image or by a `setup.sh`. This is the largest piece of work in the ament rules.
- **Python** is its own dependency problem: in a system source, C extensions (rclpy, typesupport) must
  build against the distribution's `python3` ABI (3.14 on resolute) rather than the hermetic
  interpreter, and pip requirements map to `python3-*` packages through rosdep's Python keys. That
  needs a system Python toolchain in the platform, and Python proxies.

### Testing against the distribution

| Level | What it checks | How |
|---|---|---|
| Full test suite | Code built against the distribution's libraries and ABI | `bazel test --config=desktop_full --config=ubuntu-resolute //...`, on an execution platform whose `container-image` is the base image (docker sandbox locally, remote execution in CI). On a host whose glibc and libstdc++ are at least as new, tests also run directly. |
| Package smoke tests | That the debs and images work once installed | A few tests in the assembled image: `ros2 pkg list`, `python3 -c "import rclpy"`, talker and listener; optionally `apt install ./*.deb` on the plain base to check every `Depends:` resolves. |

rules_img builds and pushes images but doesn't run tests; it provides the image both levels run in.

## Compact dependency chains

- **The rule:** an `:ament_package` target may only appear in the `deps` of another `ament_package`.
- **Enforcement:** a check over a generated workspace fails if any other rule depends on an
  `:ament_package`.
- **Existing violations** are listed in `<distro>/compactness_baseline.txt`, which `check_deps`
  tolerates while failing on any new one. They are `ament_index` targets that need other packages'
  index entries at runtime (for example `rmw_implementation` finding the RMW implementations), and
  most packages only offer `:ament_package` to depend on. The fix belongs in the ament rules:
  `ament_package` should also produce a light per-package `:ament_index` with just the runtime index
  entries and libraries, so these can be relabelled and the baseline deleted.

## Decisions taken for the first version

These can be revisited; each is the smallest step that keeps the goals reachable.

1. **The ament, Python and Rust rules stay in the RCR `rosdistro` module** for now, used from the
   registry, while third-party C/C++ dependencies move to rosdep proxies. Splitting the rules into
   their own module under `distros/` is a later step.
2. **Python dependencies keep using the `pip_ros` hub** that `rosdistro` provides. Python rosdep
   proxies (`rosdep-python3-numpy`) will wrap one shared hub per distribution, generated from
   `pyproject.toml` and a checked-in `uv.lock`.
3. **A system source is a target platform** that pins the toolchain's glibc and libstdc++ to the
   distribution's, with the third-party libraries from a locked archive snapshot; nothing comes from
   the host, so system builds are reproducible and match what the debs and rpms run on.
4. **The first milestone is lyrical `ros_core`**: proxies, recipes and a workspace that builds, before
   widening to larger variants.

# Developer workflow

The tooling is built around one loop: set up a workspace, fix the code in place, roll the fixes back
into recipes, and commit the recipe changes together with the `.repos` pin they were made against.

## Setting up a workspace

```bash
bazel run //tools/dev:setup_workspace -- --distro lyrical --variant ros_core
cd workspace_dev
bazel build --config=ros_core
```

This checks out `<distro>/repos/<variant>.repos` with vcs2l into `workspace_dev/src/`, applies each
repository's recipe, and writes the workspace files (`MODULE.bazel`, `.bazelrc`, platforms, variant
target files). The result is used the same way as the workspace `//tools/ci:setup_workspace` creates.

## The recipe is a git branch while you work on it

Each checkout under `src/<repo>/` is a git clone. `setup_workspace` turns the recipe into commits on a
local `rcr/<distro>` branch on top of the pinned upstream commit:

```
<pin>                       upstream, from repos/<variant>.repos
└── rcr: add Bazel files    one commit: everything in recipes/<repo>/overlay/
    └── <patch 0001>        one commit per file in recipes/<repo>/patches/ (git am, so each
        └── <patch 0002>    keeps its author and message)
```

You work with ordinary git in each clone: edit, `bazel build` and `bazel test` from the workspace
root, and commit.

## Rolling changes back into recipes

```bash
bazel run //tools/dev:save_recipes -- --workspace workspace_dev [--repo rclcpp ...]
```

For each clone (or only the named ones), this writes:

- `overlay/`: every file in the working tree that doesn't exist at the pin, as it is now, including
  uncommitted edits;
- `patches/`: `git format-patch` of the commits after the overlay commit, limited to files that exist
  at the pin, so a patch only ever touches upstream code. Uncommitted changes to upstream files are
  refused unless `--message` is given, in which case they become one new commit and patch.

Review `git diff distros/` and commit in the RCR repository.

## Moving a repository to a newer upstream commit

1. `bazel run //tools/dev:update_distros -- --distro lyrical --repo rclcpp` re-pins one repository
   (or every repository, without `--repo`).
2. `bazel run //tools/dev:setup_workspace -- --distro lyrical --variant ros_core --rebase` fetches the
   new pins and rebases each clone's `rcr/<distro>` branch onto them. Patches that still apply move
   without help; a conflict stops in that clone for you to resolve with `git rebase`. Overlay files
   can't conflict, but new or removed upstream files may need BUILD changes, which you make in place.
3. `save_recipes` writes the rebased recipes.
4. One RCR commit contains both the `.repos` pin change and the matching recipe change.

## Guard rails

- **No lost work.** `setup_workspace` refuses to reset or rebase a clone with uncommitted changes, or
  with commits that haven't been saved to its recipe, unless given `--force`.
- **Pins and recipes move together.** `//tools/dev:check_recipes` (run in CI) fails if a recipe
  doesn't apply cleanly to its repository's pin, for example because a pin moved without the recipe
  being rebased and saved against it.
- **Files that live in this repository are edited in place.** The `rosdep-*` proxies are
  `local_path_override`s pointing straight into `distros/rosdep/`, so there is nothing to roll up for
  them.

# Releases: rendering registry modules

The recipes track upstream development branches. The registry needs modules for exactly what a
rosdistro release contains. The release workflow connects the two, and runs in a pull request:

1. **Pin the release.** When ros/rosdistro tags a release (for example `lyrical/2026-10-05`),
   `update_distros --release lyrical/2026-10-05` writes a release pin set: for each repository, the
   upstream commit of the version that release names (the `<version>` tag bloom made upstream, from the
   repository's `release` entry in that commit of `distribution.yaml`). Release pins live next to the
   tracking ones (`<distro>/releases/<tag>.repos`) and never replace them.
2. **Check out the release.** `setup_workspace --release lyrical/2026-10-05` sets up a workspace at
   those commits and rebases each recipe onto them, the same way `--rebase` moves to a newer commit.
   Release commits are usually a little behind the tracking pins, so most patches move cleanly; a
   conflict stops in that clone, as usual.
3. **Fix what the release needs.** Build and test in place. A fix that the development branch needs
   too is also saved to the tracking recipe; one that only the release needs stays in the release
   workspace.
4. **Render the modules.** `render_modules` turns each released package's part of the release
   workspace into a new registry module version, the reverse of `import_recipes`:
   - `source.json` points at the package's ros2-gbp release tarball
     (`release/<distro>/<package>/<version>-<increment>`), with its integrity hash;
   - `overlay/` holds the package's new files with the `<package_path>/` prefix removed;
   - `patches/` holds the package's part of each patch, re-rooted to the package;
   - `MODULE.bazel` takes the package's `bazel_dep`s at the versions the release renders.

   It then checks that the rendered patches apply to the release tarball (which bloom can differ from
   the upstream tag by a release patch), and writes the next free `.rcr.N` for each package, following
   the same immutability rules as `create_patch`.
5. **Open the pull request.** The rendered module versions, plus the top-level `ros` module for the
   release, go through the usual registry checks (`check_pr_modules`, the distribution builds and
   tests).

Release workspaces are disposable: the registry modules they produce are the record of the release,
and the tracking recipes stay on the development branches. This replaces both the hand-written
module patches and, eventually, the bare module versions the nightly bootstrap creates today.

# Agents in CI

A CI job will eventually run an agent through the same loop: re-pin, rebase, fix the Bazel files,
test, and open a pull request. The tools are designed so that works unattended:

- **No prompts and clear exit codes.** A rebase conflict leaves that clone conflicted and exits
  non-zero, naming the clone and the files, instead of waiting for input.
- **Machine-readable reports.** `setup_workspace`, `save_recipes` and `check_recipes` take
  `--report <file>` and write JSON: for each repository, the old and new pin, the patches that moved
  cleanly or conflicted, and the packages with no Bazel files.
- **Small, reviewable changes.** `--repo` on `update_distros` and `setup_workspace` lets a job open
  one pull request per upstream repository, each holding a pin change and its recipe change.
- **Scoped testing.** Testing only the re-pinned packages and everything that depends on them
  (`bazel query rdeps`) keeps a pull request's tests short.
- **One set of instructions.** A skill in `.agent/skills/` describes the loop, the guard rails and
  the recipe rules, so a person and an agent follow the same steps.
- **The same checks.** `check_recipes` runs on every pull request, so an agent's change can't merge
  with a recipe that doesn't apply at its pin.

# Tools

All under `tools/dev/`, following the `tools/ci` convention of `<name>.py`, `<name>_test.py` and a
`py_library`/`py_binary`/`py_test` triple.

| Tool | What it does |
|---|---|
| `update_distros` | Pins every repository and writes the layered `<distro>/repos/*.repos` files; `--repo` re-pins selected repositories |
| `generate_rosdep` | Writes `rosdep/rosdep-<key>/` proxies by copying target definitions and `bazel_dep`s out of the `rosdistro` module (without depending on it), pins their libraries in each `overrides.MODULE.bazel`, and lists targets it couldn't assign to a key |
| `lock_system` | Resolves each system dependency source's packages (apt or rpm) into `rosdep/rosdep/platforms/<source>.lock.json` |
| `import_recipes` | Converts the latest `../modules` versions into `<distro>/recipes/<repo>/`, relabels third-party targets to the proxies, fixes compactness violations, and reports patches that don't apply at the pin |
| `setup_workspace` | Checks out a variant with vcs2l, turns each recipe into a branch, rebases onto new pins with `--rebase`, and writes the workspace files |
| `save_recipes` | Rolls each clone's branch back into its recipe's `overlay/` and `patches/` |
| `check_recipes` | Fails if a recipe doesn't apply cleanly to its repository's pin in `repos/` |
| `check_deps` | Fails if anything other than an `ament_package` depends on an `:ament_package`, or if a rosdep proxy depends on the `rosdistro` module |
| `update_distros --release` *(planned)* | Pins every repository to the commit a rosdistro release names, in `<distro>/releases/<tag>.repos` |
| `setup_workspace --release` *(planned)* | Sets up a workspace at a release's commits, with the recipes rebased onto them |
| `render_modules` *(planned)* | Renders a release workspace into new module versions under `../modules`, for a registry pull request |

# Status and roadmap

## Done

- **Layered pins:** `update_distros` writes `<distro>/repos/*.repos` for lyrical and rolling, with
  `--repo` to move selected pins.
- **rosdep proxies:** `generate_rosdep` writes a proxy per key in `rosdep/keys.yaml`. The 27
  proxies there cover every third-party target lyrical `ros_core` uses, none of them depending on
  the `rosdistro` module, with every library pinned per distribution.
- **Recipes:** `import_recipes` seeded recipes for 81 lyrical repositories from `../modules`. Of the
  230 patches involved, 13 didn't apply to the development branches and were left for
  porting by hand (listed by the importer).
- **Workspaces:** `setup_workspace`, `save_recipes`, `check_recipes` and `check_deps` implement the
  [workflow](#developer-workflow) above, with JSON reports for CI. A workspace also checks out the
  repositories its Bazel files need beyond the variant (for example `rosidl_typesupport_protobuf`,
  which isn't in rosdistro and is pinned in `repos/bazel.repos`), and leaves out of the variant target
  files any package that would still depend on a registry module.
- **lyrical `ros_core` builds** in a dev workspace (200 packages, plus the 30 from `demos`,
  `example_interfaces` and `rosidl_typesupport_protobuf` its Bazel files need). Building and testing
  it surfaced three upstream changes the RCR modules predate (a libc++ include in rclcpp, and a new
  C++ source and Python module in rclpy), all fixed with the loop and saved as recipe changes;
  rclpy's 58 tests then pass. A second workspace set up from the saved recipes alone has
  byte-identical sources and also builds.
- **Compact chains:** `check_deps` lists 7 existing violations in the lyrical recipes (in
  `compactness_baseline.txt`) and fails on any new one.
- **Hints:** `setup_workspace` lists source files that upstream builds but no BUILD file mentions,
  which is how upstream additions show up (52 in lyrical `ros_core`, mostly new tests).
- **Formatting:** the tools run buildifier (from `$BUILDIFIER` or `PATH`) on the Bazel files they
  write, so recipes and proxies pass CI's lint.
- **Agents:** `.agent/skills/update-dev-workspace/` describes the loop for people and agents.

- **Dependency sources:** the `rosdep` module, `lock_system` (apt and rpm), and five system sources
  (`ubuntu-resolute`, `debian-trixie`, `fedora-44`, `fedora-45`, `rhel-10`), proven on `tinyxml2`:
  `pluginlib` builds against each distribution's own `libtinyxml2` (and cross-compiles for aarch64)
  and its tests pass on `ubuntu-resolute` and `rhel-10` (on this host, whose glibc 2.43 is new enough; `fedora-45` needs
  glibc 2.44, so its tests need the container execution platform). This uses upstream hermetic-llvm
  main, with the known gap described under [Toolchain](#toolchain-upstream-hermetic-llvm).

## Next

1. Port the 13 patches that didn't apply, port the upstream tests the hints list, and run the full
   `ros_core` test suite in the dev workspace.
2. Widen to `ros_base`, `desktop` and `desktop_full`: extend `rosdep/keys.yaml` (`generate_rosdep
   propose` drafts it), import the remaining recipes, and fix what the importer can't infer.
3. Give every package a light `:ament_index` in the ament rules, fix the compactness violations it
   unblocks and delete the baselines, then add the packaging targets (see
   [Dependency sources and packaging](#dependency-sources-and-packaging) for the order).
4. Dependency sources: one C++ runtime per process with libstdc++ (port `shared_cxx_runtime.patch`,
   ideally upstream) and rebase the remaining RCR llvm patches onto upstream main; container execution
   platforms built with rules_img from each lock file; teach `generate_rosdep` to write the source
   subpackages from rosdep's own key resolution.
5. Bring in rolling, starting from lyrical's recipes.
6. Move the ament, Python and Rust rules out of `rosdistro`, and add
   Python proxies over a shared hub.
7. Run `check_recipes` and `check_deps` in CI, then the agent job that re-pins, rebases, fixes,
   tests and opens pull requests.
8. Add the release workflow (`update_distros --release`, `setup_workspace --release`,
   `render_modules`), prove it by rendering lyrical `ros_core` for an existing release and comparing
   the result with the modules already in `../modules`, then retire the hand-maintained module
   patches and hand the nightly bootstrap over to it.
