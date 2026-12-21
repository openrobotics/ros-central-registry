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

Where this is heading:

- **No `rosdistro` module.** Third-party C/C++ and Python dependencies come from `rosdep-<key>`
  proxy modules, one per rosdep key. Build settings that live in `rosdistro` today move to the
  package that owns them: `@rosdistro//:rmw` becomes `@rmw_implementation//:rmw`, for example.
- **One proxy, several dependency sources.** A proxy builds its library from the BCR (the `bcr`
  source), or uses a distribution's own packages (`ubuntu-resolute`, `debian-trixie`, `fedora-44`,
  `fedora-45`, `rhel-10`). The hermetic-llvm toolchain compiles everything, configured by the target
  platform: glibc 2.34 and libc++ for `bcr`, the distribution's glibc and libstdc++ otherwise.
- **Build, test and package for each source.** Tests for a distribution run inside that
  distribution's own root filesystem (under qemu for a foreign architecture). Packages become debs,
  rpms or tar layers, split into runtime and development halves, and container images are built from
  them. That serves two uses: images to deploy to robots, and underlays developers install and
  build on.
- **Small dependency chains.** Packages depend on the least they need from each other, usually an
  `ament_index` or a library target. Only `ament_package` rules (and packaging rules) may depend on
  an `ament_package`, and that is enforced.
- **Globs in build files** instead of long hand-maintained `srcs` and `hdrs` lists.

Contents:

- [How development works](#how-development-works) and [Releasing with bloom](#releasing-with-bloom):
  background on how upstream ROS is developed and released.
- [Directory layout](#directory-layout): what lives where under `distros/`.
- [Distributions](#distributions): the layered `.repos` files that pin upstream sources.
- [Design](#design): goals, rosdep proxy modules, recipes, dependency sources, testing, packaging
  and compact dependency chains.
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
    │   ├── BUILD.bazel              the dep_source constraint (bcr, ubuntu-resolute, ...) and
    │   │                            the linkage setting (shared, or static with --config=portable)
    │   ├── defs.bzl                 rosdep_system_library and rosdep_system_py_library
    │   ├── cc/defs.bzl              collect_transitive_dynamic_deps, honouring the linkage setting
    │   ├── system_packages/         extension: package, root filesystem and base image repositories
    │   ├── platforms/               per system source: a platform, a manifest (<source>.yaml),
    │   │                            its lock (<source>.lock.json) and pip lock (<source>.pip.txt)
    │   ├── container/               runs tests inside a source's root filesystem (--run_under)
    │   └── packaging/               :pkg (deb, rpm or tar) and :image rules, and their tool
    ├── rosdep-<key>/                proxy Bazel module for one rosdep key (C/C++ or tools)
    │   ├── BUILD.bazel              the targets packages use, selecting on the dep source
    │   ├── bcr/BUILD.bazel          the library built from its BCR module
    │   └── <source>/BUILD.bazel     the library from <source>'s system packages (if supported)
    └── rosdep-python3-<key>/        proxy for a Python rosdep key: pip (bcr) or python3-* packages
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

1. **Third-party dependencies go through `rosdep-<key>` proxy modules,** and the `rosdistro` module
   goes away. Each proxy wraps the BCR module that provides the rosdep key, or a distribution's
   packages, behind the labels ROS packages use. Build settings that live in `rosdistro` today
   (`@rosdistro//:rmw`, ...) move to the package that owns them (`@rmw_implementation//:rmw`).
2. **A workspace is a set of local modules.** A repository can hold several packages, so the
   workspace root `MODULE.bazel` has one `local_path_override` per package, several of them pointing
   into the same repository. The Bazel files come from the latest version of each package in
   `../modules`; most of the work is copying and repackaging them.
3. **One switch for every third-party dependency: the
   [dependency source](#dependency-sources).** `bcr` builds everything from source against glibc 2.34
   with libc++; a distribution source uses that distribution's packages, glibc and libstdc++. hermetic-llvm
   compiles in every case, configured by the target platform.
4. **Build, test and package for each source.** Tests for a distribution run inside its own root
   filesystem ([Testing](#testing-inside-the-distribution)). Packages become debs, rpms or tar layers
   with runtime and development halves, and container images are assembled from them
   ([Packaging](#packaging)).
5. **Dependency chains are as compact as possible.** Targets depend on the least they need in another
   package, usually its `ament_index` or a library. Only `ament_package` rules and the packaging rules
   may depend on an `ament_package`, and the rule enforces it
   ([Compact dependency chains](#compact-dependency-chains)).
6. **Build files use globs** for sources, headers and data, rather than long hand-maintained lists
   ([Build files](#build-files)).
7. **Registry modules are generated, not hand-maintained.** The dev workspace tracks upstream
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
  `ament_underlay` combines into one tarball per variant. Its default outputs also carry every
  dependency's files, so anything that depends on it builds those too: building `@rcutils//:tar` for a
  new platform compiles OpenCV, Fast DDS and the Foxglove SDK, none of which rcutils uses.
- Goal 5 is mostly followed but not enforced: outside `ament_package` itself, 744 `ament_index`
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
  - a subpackage per [dependency source](#dependency-sources) (`bcr/`, `ubuntu-resolute/`, ...)
    that the targets above `select()` between.
- **Under `bcr`, a proxy is an installable package.** No operating system provides the library, so
  the proxy's `bcr` branch installs its own shared library, headers, licence and source pointer into
  `/opt/ros/<distro>/{lib,include,share}`, as a ROS `*_vendor` package does, and is packaged like a
  ROS package ([Packaging](#packaging)). It exposes only a shared library, never a static one: a static
  copy inside a ROS library would mean ODR violations and break the LGPL.
- **Names never include the distribution:** the module is `rosdep-tinyxml2`. The distribution only
  appears in installable package names (`ros-lyrical-rosdep-tinyxml2`), the same way `rclcpp` becomes
  `ros-lyrical-rclcpp`.

The contents are copied out of the `rosdistro` module's `overlay/cc/BUILD.bazel` and `MODULE.bazel`,
not rewritten. Which targets belong to which key is worked out by matching the rosdep keys each
package names in its `package.xml` against the `@rosdistro//cc:*` labels in its overlay, across every
module; the few that can't be matched are listed for a person to assign.

### Python proxies

A Python rosdep key (`python3-yaml`) gets a `rosdep-python3-<key>` proxy whose targets are named
after the pip requirement recipes already use (`requirement("pyyaml")` becomes
`@rosdep-python3-yaml//:pyyaml`):

- **`bcr`:** the package from pip, through the workspace's `rosdep_pip` hub. The hub is locked with uv
  from `<distro>/pyproject.toml` into `<distro>/requirements.txt`, for every Python version the
  workspace supports (3.11 to 3.15).
- **A distribution source:** the distribution's `python3-*` package (`rosdep_system_py_library`), or
  pip when rosdep says the distribution doesn't package it. In that case the source's `pip_packages`
  are locked for its own Python version into `<source>.pip.txt`.
- Each source's platform sets rules_python's Python version to the distribution's (3.14 on resolute,
  3.12 on rhel-10, ...), so C extensions are built for the interpreter that will load them.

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

Many patches fix ROS bugs that Bazel builds exposed, and they are being upstreamed. So when a patch
doesn't apply (on import, or when a clone is rebased onto a newer pin), first check whether upstream
already has the fix: search the repository's history since the old pin for merges and commits that
mention Bazel, the patched file or the symptom (`git log --oneline <old-pin>..<new-pin> -- <file>`,
`git log --grep=bazel -i`). If it's there, drop the patch rather than porting it, and note the
upstream commit in the recipe change's commit message.

## Dependency sources

The aim is to build, test and package a dev workspace for the system it will run on: debs, rpms and
container images for ROS packages, using the approach in
[ros-build-infra-party](https://github.com/asymingt/ros-build-infra-party), tested against the
distribution they are for:

```
bazel test --config=ubuntu-resolute @rcutils//...         # tests inside Ubuntu 26.04
bazel build --config=rhel-10 @rcutils//:pkg               # ros-lyrical-rcutils-<version>-1.el10.x86_64.rpm
bazel run --config=fedora-45 @rcutils//:image_load        # docker run ros-rcutils:fedora-45
```

The hard part is dependencies. A deb for Ubuntu must link against Ubuntu's own libraries and declare
them in `Depends:`, while a `bcr` build compiles everything from source and has to ship it. The
`rosdep` module (`rosdep/rosdep/`) holds the switch between the two.

### The dependency source is part of the target platform

- **Sources.** `@rosdep//:dep_source` is a `constraint_setting` with one value per source:
  - **`bcr`** (the default): every proxy builds its library from the BCR module. The target is glibc
    2.34 and libc++: what it builds runs on any distribution with glibc 2.34 or newer (a
    distroless/cc base, for one) and needs nothing else from it. The C++ runtime is meant to be
    shared rather than linked into every library (decision 30,
    [Packaging for `bcr`](#packaging-for-bcr)).
  - **`ubuntu-resolute`, `debian-trixie`, `fedora-44`, `fedora-45`, `rhel-10`**: proxies use the
    headers and shared libraries from that distribution's packages, built against its glibc and
    libstdc++.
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
  name, so sources and architectures keep their own outputs and switching doesn't rebuild. The
  source's platforms are also execution platforms after the host's, so tests (which need an execution
  platform with every target constraint) have somewhere to run while build actions stay on the host.
  `bazel test` under a source's config runs each test inside that distribution's root filesystem,
  under qemu for the other architecture ([Testing](#testing-inside-the-distribution)).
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
- Upstream links libstdc++ (and libc++) statically into every shared library, while a system library
  such as Ubuntu's `libtinyxml2.so.11` uses the distribution's `libstdc++.so.6`, so a process would
  hold several copies of the C++ runtime. A patch carried here makes it one shared runtime per
  process on every source (decision 30).

### System packages are locked, not resolved at build time

There are five system sources so far, each a manifest and a lock file in `rosdep/rosdep/platforms/`:

| Source | Archive | glibc | libstdc++ (runtime → toolchain) | Python | Base for tests and images |
|---|---|---|---|---|---|
| `ubuntu-resolute` | `snapshot.ubuntu.com`, main + universe | 2.43 | 16 pre-release → 15.2.0 | 3.14 | `ubuntu-base` 26.04 tarball |
| `debian-trixie` | `snapshot.debian.org`, main | 2.41 | 14.2.0 → 14.2.0 | 3.13 | `docker.io/library/debian:trixie-slim` |
| `fedora-44` | release repository, Koji URLs | 2.43 | 16.0.1 pre-release → 15.2.0 | 3.14 | `registry.fedoraproject.org/fedora-minimal:44` |
| `fedora-45` | release repository, Koji URLs | 2.44 | 16.2.1 → 16.1.0 | 3.15 | `registry.fedoraproject.org/fedora-minimal:45` |
| `rhel-10` | UBI 10 + EPEL 10, Koji URLs for EPEL | 2.39 | 14.4.1 → 14.3.0 | 3.12 | `registry.access.redhat.com/ubi10/ubi-minimal` |

The toolchain's libstdc++ is the newest `@llvm` offers that isn't newer than the distribution's
runtime: an older libstdc++ is always compatible with a newer runtime, never the other way round.

- **Manifests** (`<source>.yaml`) name the archive, the architectures and the development packages
  the proxies use, and optionally:
  - the base root filesystem: `rootfs`, a published tarball per architecture (Ubuntu's
    `ubuntu-base`), or `base_image`, a registry image by tag;
  - `test_packages`, installed on top of it for tests (`python3`, for launch tests);
  - `qemu`, the package with a static qemu-user, for running the other architecture's tests.

  Two formats:
  - `apt`: a snapshot timestamp, suites and components. Snapshots never change.
  - `rpm`: repository URLs. Fedora has no snapshot service and its updates repositories drop old
    builds, so manifests use the frozen release repositories and the lock records each package's
    [Koji](https://koji.fedoraproject.org) URL first: Koji keeps every build at a fixed path, so a
    lock keeps working after a release moves to the archive. UBI packages only have repository URLs,
    so a `rhel-10` lock can need refreshing when Red Hat prunes old builds.
- **`bazel run //tools/dev:lock_system -- <source>`** resolves the dependency closure (Debian
  `Depends`/`Provides`, or rpm capabilities such as `libc.so.6()(64bit)` and file paths; rpm's rich
  boolean dependencies are left out) and writes `<source>.lock.json`: every package per architecture
  with its version, URLs and sha256. A `base_image` is locked to its index digest and each
  architecture's layer blobs, plus the token endpoint if the registry needs one (Docker Hub does).
  Moving to a newer archive or base image is a reviewable change to these two files, like a `.repos`
  pin bump.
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
dependency closures (including `libc6`) where we only want the library itself. Base images don't need
it either: a source's own published root filesystem or registry image is the base, with packages
added as layers.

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

## Testing inside the distribution

`bazel test --config=<source>` runs every test inside that distribution's own userland, without a
container daemon:

- **Root filesystem.** Each source with a `rootfs` or `base_image` gets a repository per architecture
  holding the unpacked root filesystem: Ubuntu's `ubuntu-base` tarball, or the base image's layers
  (by digest, with OCI whiteouts applied). `test_packages` from the lock (`python3`) are unpacked on
  top, debs with Bazel's own `.deb` support and rpms with the pinned `bsdtar`.
- **Runner.** `setup_workspace` adds `test:<source>-<cpu> --run_under=@rosdep//container:<source>`.
  The runner (`run_in_rootfs.sh`, generated per root filesystem) uses bubblewrap. The distribution's
  `/usr`, `/etc` and dynamic loader replace the host's; Bazel's output user root, the workspace
  sources and the test's directories are bound in at the same paths. Each test also gets a private
  network namespace, so concurrent tests can't discover each other's ROS nodes.
- **Foreign architectures.** For the other architecture, the runner mounts a binfmt_misc instance of
  its own inside an unprivileged user namespace (Linux 6.7 and newer). That registers the
  distribution's static `qemu-user` (`qemu` in the manifest), so every guest binary runs under qemu,
  including the ones a test starts. Nothing changes on the host. On older kernels, only the test
  binary itself runs under qemu.
- **What has been run.** rcutils' 43 tests pass under `ubuntu-resolute`, `rhel-10` and `fedora-45`,
  and 42 of them pass on `ubuntu-resolute-aarch64` under qemu. The launch test is excluded on aarch64:
  foonathan_memory runs a program it builds during the build, which a cross-compile can't do (fixed by
  giving its proxy a system branch).
- **Still to come:** `bcr` tests in the minimal root filesystem its images use
  ([Packaging for `bcr`](#packaging-for-bcr)), so a passing test proves the dependency closure is
  complete; qemu for the rpm sources (from Fedora's `qemu-user-static-*` packages).

## Packaging

Each package declares, next to its `ament_package`:

```python
load("@rosdep//packaging:defs.bzl", "ros_package_archive", "ros_package_image")

ros_package_archive(name = "pkg")

ros_package_image(name = "image", packages = [":pkg"])
```

### One install model, three formats

A package's installed files are described once (the per-package file map today; a `RosInstallInfo`
provider in the design), relative to `/opt/ros/<distro>`, merged as the ROS build farm installs
them, along with its dependencies:

| Field | Meaning |
|---|---|
| runtime files | versioned shared libraries, executables, Python packages, `share/<pkg>/` apart from CMake files (launch files, params, `package.xml`, interface definitions that `ros2 interface show` reads), environment hooks, the ament index, licences |
| development files | `include/`, `share/<pkg>/cmake/`, `lib/pkgconfig/`, unversioned `.so` symlinks |
| ROS dependencies | other ROS packages, found by walking the `ament_package`'s `deps` |
| vendored dependencies | `rosdep-*` proxies installed alongside (`bcr` only) |
| system dependencies | the distribution's runtime packages, from the proxies' `RosdepSystemInfo` |

`:pkg` writes it in the source's format, named as packages.ros.org names them:

| Source | `bazel build @rcutils//:pkg` writes |
|---|---|
| ubuntu-resolute, debian-trixie | `pkg/ros-lyrical-rcutils_7.1.5-1resolute_amd64.deb` |
| fedora-*, rhel-10 | `pkg/ros-lyrical-rcutils-7.1.5-1.el10.x86_64.rpm` (built by an rpmbuild compiled from source) |
| bcr | `pkg/ros-lyrical-rcutils_7.1.5_amd64.tar`, plus a JSON manifest of its dependencies *(planned)* |

The version comes from `package.xml` when the package is built, so the file goes into a `pkg/`
directory named in advance. The build farm's `.<date>.<time>` suffix is left out to keep builds
reproducible.

- **Runtime and development halves, for every format.** Each package becomes `ros-lyrical-<pkg>` and
  `ros-lyrical-<pkg>-dev`, the second depending on the first at the same version, in debs, rpms and
  `bcr` tars alike. There are two uses: robot images take only the runtime halves, and underlays for
  developers add the development halves. This differs from packages.ros.org, whose debs include
  headers; builds outside this repository that expect that need the `-dev` package too.
  *(Decided, not built: `:pkg` is one package today.)*
- **Names.** Module and directory names never include the distribution (`rclcpp`,
  `rosdep-tinyxml2`); installable names always do (`ros-lyrical-rclcpp`,
  `ros-lyrical-rosdep-tinyxml2`).
- **Only the package's own files are inputs,** read from its file map rather than from
  `ament_package`'s default outputs or `:tar`, which also carry every dependency's files.

### Images

`:image` is an OCI image built with [rules_img](https://github.com/bazel-contrib/rules_img), and
`bazel run :image_load` loads it into Docker, Podman or containerd as `ros-<module>:<source>` (for
example `ros-rcutils:fedora-45`):

| Source | Base | Then |
|---|---|---|
| ubuntu-resolute | the `ubuntu-base` tarball, as the first layer | packages, then `setup.sh` |
| debian-trixie, fedora-*, rhel-10 | the distribution's image, pulled by digest (`base_image`) | packages, then `setup.sh` |
| bcr *(planned)* | an empty or distroless base | the C++ runtime, one layer per vendored package, packages, then `setup.sh` |

`setup.sh` sets `ROS_DISTRO`, `AMENT_PREFIX_PATH`, `LD_LIBRARY_PATH`, `PATH` and `PYTHONPATH` for the
prefix. All five distribution images of rcutils load and run, with `librcutils.so` resolving against
each distribution's own libc. Still to add: a layer with the distribution's runtime packages for
packages that need them, from the lock and the proxies' `RosdepSystemInfo`.

### Packaging for `bcr`

Under `bcr` the operating system provides nothing, so an image or underlay must carry every vendored
dependency. Each `rosdep-*` proxy therefore installs itself into `/opt/ros/<distro>` as its own package
(`ros-lyrical-rosdep-tinyxml2`, `-dev`), with:

- **its shared library, never a static copy.** The proxy's `bcr` branch is a `cc_shared_library` with
  a facade that provides `CcSharedLibraryInfo`, the same shape `rosdep_system_library` has, so
  consumers link it dynamically, and Bazel's own check fails any library that would also link it
  statically. A static copy inside a ROS library would mean ODR violations and break the LGPL.
- **a stable soname,** set when it's linked, because consumers record it in `DT_NEEDED`: upstream's
  soname when it has one (`libtinyxml2.so.11`), otherwise `lib<name>.so.<major>` from the BCR
  version;
- **its licence and source** (`share/licenses/<name>/`, and the BCR archive URL and sha256 in
  `share/<name>/source.json`).

`:pkg` writes a tar layer and a manifest naming its ROS and vendored dependencies, with exact BCR
versions. Images resolve the full dependency set from the manifests, the way apt resolves `Depends:`.
The C++ runtime (`libc++`, `libc++abi` and `libunwind`, from hermetic-llvm) is
one more such package, `ros-lyrical-rosdep-cxx-runtime`, never linked into every library.

Two pieces make installed trees run and keep them honest, for every source:

- **Rpaths.** The install step rewrites `RUNPATH` with `patchelf` from the BCR (NixOS/patchelf,
  pinned in the `rosdep` module): `$ORIGIN` for
  `lib/*.so`, `$ORIGIN/../lib` for `bin/*`, `$ORIGIN/../../lib` for `lib/<pkg>/*`. Bazel's `_solib_*`
  rpaths are left alone for tests; `setup.sh`'s `LD_LIBRARY_PATH` is only a fallback.
- **`:install_test`.** For every installed ELF it checks:
  - every `DT_NEEDED` entry resolves within the install set and the base;
  - each vendored dependency's soname is in `DT_NEEDED`;
  - none of a vendored dependency's exported symbols are defined locally.

  That gives an auditable answer to "is X dynamically linked everywhere?".

## Compact dependency chains

- **The rule:** only `ament_package` rules, and the packaging rules that read their providers, may
  depend on an `:ament_package`. Everything else depends on the least it needs in another package:
  its `ament_index`, or a library target.
- **Why it matters:** depending on `:ament_package` *works*, because `ament_package` returns every
  dependency's files as default outputs, so agents and people reach for it. The hidden cost is
  building everything those files come from: that is how `@rcutils//:tar` came to compile OpenCV,
  Fast DDS and the Foxglove SDK.
- **Enforcement, in two layers:**
  - Structural *(planned, once the ament rules move here)*: `ament_package` returns only
    `AmentPackageInfo` and its install description, with empty default outputs, no runfiles, and no
    `CcInfo` or `PyInfo`. Putting it in `deps` of a `cc_*` or `py_*` rule then fails analysis with a
    missing-provider error. In `data` it contributes nothing, so a test fails visibly instead of
    quietly building everything.
  - A lint, today: `check_deps` scans recipes and proxies without building, and fails on any new
    violation.
- **Existing violations** are listed in `<distro>/compactness_baseline.txt` (7 in lyrical), which
  `check_deps` tolerates while failing on any new one. They are `ament_index` targets that need other
  packages' index entries at runtime (for example `rmw_implementation` finding the RMW
  implementations), and most packages only offer `:ament_package` to depend on. The fix is a light
  per-package `:ament_index` with just the runtime index entries and libraries, so these can be
  relabelled and the baseline deleted.

## Build files

Recipes use globs for sources, headers and data (`glob(["src/**/*.cpp"])`,
`glob(["include/**/*.hpp"])`) rather than long hand-maintained lists. Upstream adds, removes and
renames files continuously on development branches, and a glob follows those changes where an
explicit list silently goes stale. Keep globs narrow (one directory and extension pattern per
purpose, with `exclude` for tests or platform-specific files) so a target doesn't pick up files it
shouldn't.

This differs from the registry: `modules/` overlays use explicit lists, per the `edit-module` skill,
because each version there is frozen. The other build-file rules (no `@@` labels, minimal
dependencies, launch targets depending on the nodes they launch, licences declared) apply to recipes
too.

## Linking: shared by default, static on request

Every ROS package and rosdep proxy is its own shared library. Binaries and tests link them through
`collect_transitive_dynamic_deps` (`@rosdep//cc:defs.bzl`), which gathers every shared library a
target needs into one `dynamic_deps` entry. That gives one copy of each library per process, so no
ODR violations, and keeps LGPL dependencies replaceable.

`--config=portable` (`--@rosdep//:linkage=static`) is the opt-in exception: a fully statically linked
binary. `collect_transitive_dynamic_deps` then collects nothing, rosidl links its typesupports
statically (and `alwayslink`), and targets that can't work without shared libraries are incompatible.
Mimick, for example, mocks by patching calls between shared libraries. It's a dedicated setting
rather than `--dynamic_mode=off`: that flag keeps its normal meaning (how ordinary `cc_library`
dependencies link) and never removes `cc_shared_library` boundaries. Static linking is only
meaningful with the `bcr` source, because distribution libraries only come as shared libraries, and
only for dependencies whose licences allow it.

## Where `rosdistro`'s contents go

`rosdistro` is being dissolved. Third-party libraries go to rosdep proxies. Everything else goes to
the ROS package whose CMake or Python counterpart already does that job upstream, or, with no upstream
counterpart, to the package whose concern it is. Placement is never a matter of convenience. If a
package then needs a new `package.xml` dependency on where something now lives, it gets one, upstreamed
in the long term.

| From `rosdistro` | Goes to | Upstream counterpart |
|---|---|---|
| `collect_transitive_dynamic_deps`, `dynamic_mode_off` | `@rosdep//cc:defs.bzl`, `@rosdep//:linkage` *(done)* | linking policy belongs to the module that owns dependencies |
| `rmw` setting | `@rmw_implementation//:rmw` | `rmw_implementation` chooses the RMW |
| `enable_tracing` | `tracetools` | `TRACETOOLS_DISABLED` in `tracetools` |
| `install_prefix`, `underlay.bzl`, prefix-level `setup.*` templates | `ros_workspace` | ros_workspace ships `/opt/ros/<distro>/setup.*` |
| `ament_index` rule, `ament_resource` | `ament_cmake_core` | `ament_index_register_resource` (the `ament_index` repository only holds the runtime lookup libraries) |
| `ament_package` rule, `providers.bzl`, `<pkg>Config.cmake` / `Export*.cmake` templates | `ament_cmake_core` | the `ament_package()` macro, `templates/nameConfig.cmake.in` |
| `ament_cmake_export_<x>-extras.cmake.in` | each `ament_cmake_export_<x>` | the same file, upstream |
| `local_setup.*`, `package.*`, environment and hook templates, `install_gen.py` | `ament_package` | `ament_package/template/` |
| `ros_local_defines`: `ROS_PACKAGE_NAME`, `<PKG>_BUILDING_DLL` | `ament_cmake_ros_core` | `ament_cmake_ros_core-extras.cmake.in` defines `ROS_PACKAGE_NAME` |
| `ros_local_defines`: `DEFAULT_RMW_IMPLEMENTATION` | `rmw_implementation`, only for the packages that need it | defined in `rmw_implementation`'s CMake |
| `ros_exports_header` (visibility headers) | `ament_cmake_ros_core` | ROS's C/C++ conventions, alongside `ROS_PACKAGE_NAME` |
| `ros_version_header` | `ament_cmake_gen_version_h` | `generate_version_header.cmake.in` |
| gtest wrapper (`gtest_main`, DDS cleanup, `bazel_test_helper`) | `ament_cmake_gtest`; `rosdep-gtest` goes back to plain googletest | `ament_add_gtest` |
| `py_pytest`, `pytest_main.py` | `ament_cmake_pytest` | `ament_add_pytest_test` |
| `run_test_isolated.py` (per-test `ROS_DOMAIN_ID`) | `ament_cmake_test`, unless the test runner's private network namespace makes it redundant | `ament_cmake_test/cmake/run_test.py` |
| `ros_jrl_headers` | the `jrl-cmakemodules` proxy | jrl-cmakemodules generates them |
| `bison`, `flex`, `python_import.bzl` (pybind11 glue) | `rosdep-bison`, `rosdep-flex`, `rosdep-pybind11-dev` | rosdep keys |
| `gz/` | the `gz_*_vendor` packages | the vendor packages they wrap |
| Boost asio SSL, mcap, Foxglove SDK, json-schema-validator and basalt glue | each library's proxy or vendor package (`mcap_vendor`, ...) | |
| `pip_ros` hub | `rosdep-python3-*` proxies and the workspace's `rosdep_pip` hub *(done)* | |
| `cc_public_headers` (3 users) | removed, once its three users are checked and moved to the standard header handling | no upstream counterpart |
| `wheel_binary` (unused), `rust/` (re-exports of `rules_rs`) | removed; recipes load `rules_rs` directly | |

## Decision log

Decisions taken while bringing the distributions up, newest last. Each says what was decided and
why, so it can be revisited.

1. **The dev tooling owns its own copies** of the workspace templates and the rosdistro reader, and
   never imports or edits `tools/ci` or `tools/chores` (see [Tools](#tools)).
2. **`propose_change` closes the loop** rather than a new set of tools. `update_distros`,
   `setup_workspace --rebase` and `save_recipes` already existed; what was missing was turning the
   result into one commit per repository that links the pin to the recipe.
3. **`desktop_full` on `bcr` comes before dissolving `rosdistro`.** Every recipe changes when
   `rosdistro` dissolves, so the remaining ~60 `desktop_full` repositories are imported first and
   then everything is relabelled in one sweep, rather than migrating twice.
4. **Windows comes in by re-importing from `./modules`.** `asymingt/add-windows-support-finally`
   changes 47 modules and the staged BCR modules (883 files) and is about to merge. Once it does,
   `import_recipes --force` for those repositories brings its fixes into the recipes, and the staged
   modules arrive through the registry, instead of porting the diff by hand now. Windows can't be
   tested on this host.
5. **mjcarroll/rcr-nightly feeds rolling.** It builds `ros2.repos` tips (rolling) against the RCR,
   carrying source patches, overlay fixups, extra test packages and BCR bumps. Its fixes are the
   starting point for rolling's recipes. Its source patches that are also proposed upstream are
   dropped once merged, by the patch rule under [Recipes](#recipes).

6. **Owners for third-party targets come from rosdep's naming, not co-occurrence.**
   `generate_rosdep propose` used to pick the key most often declared alongside a target, which gave
   `gfortran` mcap, `patchelf` mujoco and `libdbus-dev` most of Boost. It now:
   - first matches the target's name against rosdep's own key database (ros/rosdistro
     `rosdep/*.yaml`);
   - follows rosdep's Boost split: compiled libraries are `libboost-<lib>-dev`, everything header-only
     is `boost`;
   - only accepts a co-occurrence vote when the key shares a word with the target or is strongly
     specific to it (most of the target's users declare the key, and most of its declarers use the
     target).

   Anything else stays unowned for a person to assign. The remaining wrong proposals were corrected
   by hand (marked `# assigned by hand` in `keys.yaml`).
7. **`setup_workspace` flattens layered `.repos` files** before handing them to vcs2l, whose locked
   release (1.1.7) ignores `extends` and would only clone a layer's own entries.
8. **Imported patches are checked against upstream before porting.** Of the 29 module patches that
   didn't apply at the `desktop_full` pins, 21 were already fixed upstream and were dropped (for
   example keyboard_handler 2330ddf, ros_gz 54a2e78 and 2f00e60, vision_msgs 1adca4d); 8 were ported.
9. **Pin `rules_cc@0.2.29.rcr.0` in `overrides.MODULE.bazel`.** `hermetic-llvm` at tip requires
   `rules_cc@0.2.29` (`coverage_instrumented`), which MVS picked over `0.2.26.rcr.0`, dropping the
   RCR patches (`runfiles_linkable_more_than_once.patch`, `shared_library_runtimes_runfiles.patch`).
   Staged `0.2.29.rcr.0` in `bcr_staging` with those two patches and pinned it in both distributions'
   `overrides.MODULE.bazel`.
10. **`cc_public_headers` lives in `@rosdep//cc:defs.bzl`.** Proxies use it to re-root BCR module
    headers under OS include paths (e.g. `eigen3/`). `generate_rosdep` now relabels symbols in
    `ROSDISTRO_SYMBOL_RELABELS` rather than copying `rosdistro`'s `defs.bzl` (which loaded `@bison`),
    and deletes stale `.bzl` files from previously-generated proxies.
11. **`mcap` and `@rosdistro//cc/gz` moved to their upstream vendor packages during `desktop_full`
    bring-up** (`mcap_vendor`, `gz_cmake_vendor`, `gz_*_vendor`, `sdformat_vendor`) so they link
    against `@rosdep-*` proxies instead of `@rosdistro//cc`, eliminating duplicate third-party shared
    libraries (`libzstd.so`, `libtinyxml2.so`, `libprotobuf.so`, `liblibyaml.so`).
12. **`rosdistro` is dissolved in lyrical `desktop_full` recipes.** All 438 packages build with zero
    dependency on `rosdistro` or `@pip_ros`: `rmw` lives in `@rmw_implementation`, `enable_tracing`
    in `@tracetools`, OGRE 1.x in `@rviz_ogre_vendor`, `ros_local_defines`/`ros_exports_header` in
    `@ament_cmake_ros_core`, `py_pytest` in `@ament_cmake_pytest`, `run_test_isolated` in
    `@ament_cmake_test`, the gtest wrapper in `@ament_cmake_gtest` (reverting `rosdep-gtest` to
    plain googletest), Python deps in `rosdep-python3-*` proxies, and `ament_*` rules in
    `@ament_package//bazel` (re-exported from `@ament_cmake_core//:defs.bzl` to avoid a Bzlmod cycle
    with `ament_package`). `ament_package` now returns an empty `DefaultInfo`, structurally
    preventing non-packaging targets from using `:ament_package`.
13. **Rule sets in rosdep proxy `MODULE.bazel` files are versionless too** (`bazel_dep(name = "rules_cc")`,
    `bazel_dep(name = "platforms")`, `bazel_dep(name = "rules_python")`) and pinned once in each
    distribution's `overrides.MODULE.bazel`, so updating a rule set never requires touching 150+
    proxy `MODULE.bazel` files. `empy` is pinned `<4` in `distros/lyrical/pyproject.toml` because
    `rosidl_typesupport_protobuf_cpp`'s `.em` templates require `empy 3.x`.
14. **`--config=ci` uses a non-duplicating `ci.repos` layer + pinless `ci.txt` filter.** `ci.repos`
    extends `desktop.repos` and holds only the 2 `ros2.repos` repositories not already in `desktop`
    (`rosidl_dds`, `system_tests`, moved out of `rosdistro.repos`, which now extends both
    `desktop_full.repos` and `ci.repos`). `ci.txt` lists only the repository names from `ros2.repos`
    (no URLs/SHAs), which `setup_workspace` uses to restrict `ros-ci.txt` to the strict `ros2.repos`
    subset. Extra packages inside checked-out repositories (such as `rcr-nightly/tools/extra_modules/`)
    are discovered automatically by `package.xml` scan.
15. **OS builds strictly use OS-provided `rosdep-*` proxies — no `bcr_fallback` for C/C++.** Generated
    by `//tools/dev:split_rosdep_os` from upstream rosdep data (decision 18). If an OS
    genuinely does not distribute a C/C++ library, that source's target is marked
    `target_compatible_with = ["@platforms//:incompatible"]` rather than silently compiling a BCR
    copy (which would break `.deb`/`.rpm` `Depends:`/`Requires:` resolution). For Python packages not
    distributed as an OS deb/rpm, `@rosdep_pip_<source>` is used as a fallback (matching upstream
    `rosdep`'s `pip:` rules). ROS-shipped vendor/middleware packages (`fastdds`, `cyclonedds`,
    `gz_*_vendor`, `sdformat_vendor`, etc.) remain ROS-built and resolve their own third-party deps
    through the appropriate `rosdep-*` keys.
16. **Rocky Linux 10 for `rhel-10` and Fedora `updates` for `fedora-44`.** `rhel-10.yaml` uses Rocky
    Linux 10 (`BaseOS`, `AppStream`, `CRB`) + EPEL 10 instead of UBI 10 so desktop/GUI/multimedia
    packages are natively available without a Red Hat subscription. `fedora-44.yaml` includes
    Fedora 44 `updates` alongside `releases` so packages updated post-release (e.g.
    `orocos-kdl-devel`) resolve cleanly.
17. **Hermetic OS test runner fixes.** `run_in_rootfs.sh` configures loopback multicast (`lo` up +
    `224.0.0.0/4` route) inside `unshare -Urnm` for isolated tests while preserving host networking
    (`unshare -Urm` + `/etc/resolv.conf`) when Bazel grants network access (`requires-network`),
    and absolutizes relative `LD_LIBRARY_PATH` entries so subprocesses that `chdir` keep finding
    runfiles `lib/`. `_system_package_impl` adds sibling `*.abi3.so` symlinks for Debian/Ubuntu's
    `*.abi3-<triplet>.so` extensions so `rules_python`'s upstream CPython can import them, and
    `rosdep_system_py_library` symlinks `data` `.so*` files into runfiles `lib/`.
18. **OS proxy generation driven from upstream `rosdep` YAML + lock metadata.** `split_rosdep_os`
    fetches `ros/rosdistro`'s `rosdep/{base,python}.yaml` directly and resolves keys for all five OS
    sources, falling back to `distros/rosdep/os_overrides.yaml` only for non-`-dev` package overrides
    and C++ target metadata (`libraries`/`includes`/`defines`). `lock_system` records `resolved_roots`
    (`requested -> locked` virtual `Provides:` mappings such as `SDL2-devel -> sdl2-compat-devel`,
    `zlib-devel -> zlib-ng-compat-devel`, `python3-lark-parser -> python3-lark`) and parses RPM rich
    dependencies, including `with` version ranges over one capability (e.g.
    `(python3.14dist(pluggy) < 2~~ with python3.14dist(pluggy) >= 1.5)`; covered by
    `RpmRequirementTest`, and `python3-pluggy` is in the three RPM locks). `split_rosdep_os` also
    emits CPU-constrained `select()` blocks for architecture-specific transitive runtime libraries
    (such as `libvpl2` on `amd64`).
19. **Generated protobuf code matches the source's `libprotobuf`.** The distributions ship
    different protobuf releases (ubuntu/debian 3.21.12, fedora-44/rhel-10 3.19.6, fedora-45 6.33.5),
    and code generated by the BCR `protoc` doesn't link against any of them. `lock_system` records
    the upstream prebuilt `protoc` of the matching release per source (x86_64 and aarch64, with
    sha256), the system-packages hub exposes it as `//:protoc`, and `split_rosdep_os` writes
    `rosdep-protobuf-dev/toolchains/BUILD.bazel` with a `proto_toolchain` and a C++
    `proto_lang_toolchain` per source (runtime: the OS `libprotobuf`). `setup_workspace` registers
    them, together with a Python `proto_lang_toolchain` per source whose runtime is the
    `rosdep-python3-protobuf` proxy (the distribution's `python3-protobuf`). Two things make an old
    `protoc` work under the protobuf module's Bazel rules: the workspace passes
    `--@protobuf//bazel/flags:allow_nonstandard_protoc` for OS sources, and the prebuilt `protoc`
    runs through a wrapper (generated by the system-packages extension) that drops the flags
    `proto_library` always passes but the release doesn't have (`--retain_options` before 22,
    `--option_dependencies` before 31), on the command line and in Bazel's parameter files.
    Gazebo's own generator rule (`gz_proto_library`) hard-codes `@protobuf//:protoc`;
    `gz-msgs.protoc-from-toolchain.patch` makes it take the toolchain's.
20. **BCR modules that ROS vendors are remapped onto the proxies, not forked.** `gz_*_vendor`,
    `sdformat_vendor` and friends wrap BCR modules (`@gz-*`, `@sdformat`, `@dartsim`, ...) whose
    build files name BCR libraries (`@zlib`, `@tinyxml2`, `@protobuf`, ...). On an OS source those
    must be the OS libraries, or two copies end up in one process. `distros/rosdep/vendored.yaml`
    lists the vendored modules and versions; `//tools/dev:vendor_shims` writes, for each BCR library
    they use, a shim module `distros/rosdep/shims/<module>/` whose targets alias the matching
    `rosdep-*` proxy, and a `MODULE.bazel` patch per vendored module that turns
    `bazel_dep(name = "X")` into `bazel_dep(name = "rosdep-shim-X", repo_name = "X")`. Every
    `@X//...` label in the vendored module then resolves through the proxy with no build-file
    edits; `setup_workspace` applies the patches with `single_version_override`. Exceptions are
    declared in `vendored.yaml`: `keep` (stay on BCR everywhere: `googletest`, and `bullet`, since
    distributions ship single precision and gz-physics/DART need double), `keep_in` (per module:
    FreeImage needs libjpeg-turbo's `transform`, gz-gui/gz-sim get zlib through BCR-built Qt), and
    `patches` for the one hand-written fix (`gz-sim.gui-client-shared-libraries.patch`). The remap
    is the same for every source because the module graph is fixed before the platform is known; on
    `bcr` a shim simply resolves to the proxy's `bcr` branch.
21. **`cc_dynamic_facade` and a wider `collect_transitive_dynamic_deps`.** A vendored module's own
    `cc_shared_library` targets reject a library that two of them would link statically unless it's
    exported, and after the remap the proxy library isn't in their `exports_filter`. Where a proxy
    has a shared library, its shim wraps it in `cc_dynamic_facade(library, shared)`
    (`@rosdep//cc:defs.bzl`), which offers the headers and only the dynamic library. lld also
    rejects an executable whose shared libraries have unresolved symbols, so the
    `collect_transitive_dynamic_deps` aspect now also gathers dynamic-only libraries reached through
    a shared library's `deps`. A global `--allow-shlib-undefined` was rejected as too broad.
22. **System libraries carry module maps.** `rosdep_system_library` compiles its headers as
    `textual_hdrs` through `cc_common.compile`, so packages built with `layering_check` (Gazebo)
    accept OS headers. It also falls back to versioned sonames (`libOpenEXR-3_1.so.30`) when the
    `-dev` package has no plain `lib<name>.so`.

23. **Tests in a root filesystem run from `/r`.** Every system package is its own repository, and
    Python puts each repository in the runfiles on `PYTHONPATH`. With ~500 packages under the
    sandbox's long runfiles path that one variable passed the kernel's 128 KiB limit, and any
    subprocess failed with "Argument list too long" (the `pcl_ros` launch tests). `run_in_rootfs`
    binds the runfiles at `/r` too and points `TEST_SRCDIR`/`RUNFILES_DIR` and the working
    directory there. Turning off rules_python's import-all-repositories was tried first; packages
    rely on it.
24. **Every proxy a variant reaches on an OS source needs OS branches.** A proxy without them
    resolves to the BCR library on every source, and brings that library's BCR dependencies along
    (BCR `fcl` brought BCR Eigen next to the distribution's). `fcl`, `ccd`, `octomap`, `nlopt`,
    `jsoncpp`, `imath`, `draco`, `fmt`, `cli11`, `rapidjson`, `pugixml`, `proj`, `xz` and
    `turbojpeg` are split now. Fedora 45 doesn't package `fcl`, and Rocky 10 + EPEL packages none
    of `fcl`, `libccd`, `octomap`: there the proxies are `incompatible`, which skips DART and so
    the Gazebo physics and simulation packages.
25. **Small fixes the OS runs needed.** Proxies leave the C library's headers (`libc6-dev`,
    `glibc-devel`) to the toolchain's sysroot, since a second copy in a module map breaks
    `layering_check` on `<ctype.h>`. ODE's bundled libccd is a private dependency
    (`ode.private-libccd.patch`), so its `ccd.h` can't shadow the one FCL was built against. The
    `gpsd` key resolves to the libgps development package. Unpacking a system package deletes
    directory links that point at a directory they are in (`usr/bin/X11 -> .`), which `glob()`
    rejects.

26. **More that the RPM sources needed.** Python proxies select libraries only one architecture
    needs (`libquadmath` under `libgfortran` on x86_64), as C/C++ proxies already did. A system
    package's libraries are also taken from `/lib` and `/lib64` (`libtirpc` on Fedora). A
    compatibility package beside a base one (`openssl3-libs` on Fedora 45) is not treated as part of
    the root filesystem. `rosdep_system_library` gained `library_prefixes`: the protobuf proxies
    link every `libabsl_*` the source ships (a libprotobuf from 22 on is built against Abseil, and
    its generated code calls into it), leaving out Abseil's test helpers. A snapshot version's `^`
    is percent-encoded in package URLs. With host networking, the host's `/etc/resolv.conf` is
    bound into root filesystems that have none. `rhel-10` installs FlexiBLAS's backends in the root
    filesystem (`test_packages`): loaded from the runfiles it aborts with "Failed to load the BLAS
    fallback library", which `fedora-44` doesn't; the cause isn't established. The `pcl` proxy no
    longer links `pcl_visualization` on OS sources: EPEL's PCL has none, and nothing up to
    `desktop_full` uses it.
27. **Qt is still built from the BCR on every source, patched for libstdc++ 16.** libstdc++ 16
    changed `std::partial_ordering::unordered` from 2 to -128, which Qt 6.10.2 hard-codes
    (`qtbase.libstdcxx-16-unordered.patch`, through `vendored.yaml`; `qtbase` keeps its BCR
    dependencies with `keep_in`, and its pin moved from `overrides.MODULE.bazel` to
    `vendored.yaml`). Taking Qt from the dependency source through proxies is still open.
28. **The Windows changes were ported by hand after all** (decision 4 expected a re-import after the
    branch merged). From `origin/asymingt/add-windows-support-finally` at `db326bdf73`: the package
    changes of 46 of its 47 modules (not `librealsense2`, which no variant up to `desktop_full`
    holds; its `rmw_zenoh_cpp` and `rclpy` backports are already upstream at our pins), the Windows
    branches of `run_test_isolated.py`, `bazel_test_helper.cpp` and `install_gen.py`, the
    `:windows` configuration in the workspace template, `@rosdep//cc:windows_mingw` and the MinGW
    link flags and export limits on the `boost`, `openssl`, `python3-zmq`, `libglfw3-dev`,
    `libpcl-all-dev` and `libvtk` proxies and on `gz_physics_vendor`. Not taken: dropping the forced
    `RMW_IMPLEMENTATION=rmw_fastrtps_cpp` (kept, so test results stay comparable), and
    `build:portable --config=static` (no such config here). The branch has no macOS-specific
    change. **None of it is built or tested on Windows or macOS.** A Windows build still needs,
    from that branch: its staged third-party module versions (16 pins to move, 4 new overrides, 10
    vendor `bazel_dep` bumps), a `rules_cc` 0.2.29 fork with `cc_shared_library_indirect_deps.patch`
    (and a decision on `cc_library_ros_defines.patch`, which puts `ROS_PACKAGE_NAME` and
    `DEFAULT_RMW_IMPLEMENTATION` on every library), the MinGW patches rebased onto lyrical's
    hermetic-llvm pin, and `requirements.txt` locked with Windows wheels before `windows_x86_64` and
    the PySide6 wheel modification go on the `rosdep_pip` hub.

29. **`bcr` is glibc 2.34 with libc++; there is no musl source.** musl was the original plan for
    `bcr`. It is dropped: `bcr` already builds and tests against glibc 2.34 (`//platforms:linux` in
    the workspace), which is what closure-only images on a distroless base need, and musl would be
    a port of its own (`rcutils` already fails on `strerror_r`) with a test runner to match.
    `@llvm//platforms:linux_x86_64_gnu.2.34` is the same target as `bcr` (every platform
    hermetic-llvm declares uses libc++); a glibc + libstdc++ build needs a platform with a
    `libstdcxx.<version>` constraint, as the OS sources have.
30. **One C++ runtime per process.** Upstream hermetic-llvm links the C++ runtime statically into
    every `cc_shared_library` and test binary; no Bazel flag changes that
    (`--dynamic_mode=fully` and `-static_link_cpp_runtimes` were tried), and upstream `main` has
    nothing newer for it. `distros/rosdep/patches/llvm.shared-cxx-runtime.patch` (the RCR's
    `shared_cxx_runtime.patch` from `bcr_staging/modules/llvm/0.8.25.rcr.0`, rebased onto the
    lyrical pin and extended) delivers the runtime through the rules_cc runtimes toolchain
    instead, as a dependency of every link. With libc++ (`bcr`) that is `libc++.so.1`,
    `libc++abi.so.1` and `libunwind.so.1`, which travel in the runfiles. With libstdc++ (the OS
    sources) links record `libstdc++.so.6` and nothing is shipped: the distribution's own is
    used at run time, because a from-source copy in the runfiles would be loaded first and the
    distribution's libraries, built against a newer libstdc++, would fail to load against it.
    `--dynamic_mode=off` keeps the static archives. `vendored.yaml` names the patch under
    `archive_patches`, for modules a distribution takes with `archive_override`. Rolling still
    pins the staged `llvm@0.8.25.rcr.0`, which has the original patch.
31. **`:ament_runtime` describes a package at run time; `ament_package` only adds what an install
    needs.** `ament_package` returns no files, so what was declared only there (executables,
    libraries, components, plugin descriptions, share data: in 171 packages) could not reach a
    binary's runfiles. It now sits, unchanged, on an `ament_index` rule target named
    `:ament_runtime` that `ament_package` depends on; `check_deps` fails if an `ament_package`
    declares run-time attributes itself. A package's existing `:ament_index` (what its own tests
    and binaries use as data) is left as it is, and `:ament_runtime` builds on it where
    `ament_package` did. Two simpler shapes were tried first. Everything on the one `:ament_index`
    gives dependency cycles, because a package's binaries depend on `:ament_index` for their
    resources. Merging the install's resources into `:ament_index` changes what is installed (6 of
    430 packages), because that target also holds test-only content. The install tree of all 430
    `ament_package` targets was compared before and after: identical. `ament_index` now puts
    `executables` at `lib/<pkg>/`, where ament installs them and where launch looks, instead of
    `bin/` (with `programs` for `bin/`), so the runfiles and the install lay a package out the
    same way.
32. **A closure test.** `ros_closure_test` (`@rosdep//packaging:closure.bzl`) takes one binary and
    checks that it runs with only its runfiles inside `@rosdep//container:distroless-cc` (a
    digest-locked `gcr.io/distroless/cc-debian12`: a C library and nothing else), and that the ROS
    packages in those runfiles' ament index are exactly the listed ones. `setup_workspace` writes
    `//closure:talker` for `@demo_nodes_cpp//:talker` into a workspace that has the demo nodes,
    and adds it to the variant's targets. The test lives in the workspace, not in a package's
    recipe (packages only carry upstream's tests). Its first run found a real gap: a
    `cc_shared_library`'s runfiles don't include the `data` of the libraries it links in through
    `deps`, so an ament index entry a `cc_library` needs at run time never reached the binary
    (`package 'rosidl_buffer_backend' not found` in 249 of 1395 test logs, non-fatal).
    `collect_transitive_dynamic_deps` now carries those runfiles, as trees so their symlinks
    survive; the rules_cc behaviour is worth raising upstream. The talker's closure holds 18 ROS
    packages, four of them RMW implementations, because `@rmw_implementation//:rmw` defaults to
    `dynamic`; pinning one drops the rest. Root filesystems also had absolute symlinks pointing
    into the extracted tree (the ELF interpreter link in distroless); they are made absolute again.
33. **Test concurrency (`test --local_test_jobs=HOST_CPUS*.25`).** Bazel defaults to running one
    test per host CPU core, but each ROS launch test spawns multiple processes (nodes, component
    containers, launch service), oversubscribing the host several times over and causing
    timing-sensitive tests (`test_launch_ros`, `test_tf2`, `diagnostic_aggregator`,
    `pendulum_control`) to miss discovery/startup windows. On a 64-core host, 18 of 56 launch-heavy
    tests failed at 64 concurrent tests (338s) vs 0 of 56 (168/168 runs) at 16 (358s); the full
    `desktop_full` suite took the same wall time (~1076s vs ~1063s) and went from 17 failures to
    zero without retries. `setup_workspace` now writes `test --local_test_jobs=HOST_CPUS*.25` into
    the workspace `.bazelrc`.
34. **OS unwinder (`libgcc_s.so.1`), exec-config `cxx_runtime`, and git submodules.** Exercising
    `system_tests` (`--config=ci`) and `rosdistro.repos` surfaced three toolchain/workspace bugs:
    - On `libstdcxx` OS builds, `cxx_runtime` only linked `libstdcxx_system.so`, leaving LLVM's
      static `libunwind.a` linked into every `.so` (e.g. `_rclpy_pybind11.so`). When `libfastdds.so`
      threw a C++ exception during UDP port probing, LLVM's `_Unwind_Resume` called `libstdc++.so.6`'s
      `__gxx_personality_v0`, mixing LLVM `libunwind` and the system `libgcc_s.so.1` on the same
      `_Unwind_Context` and segfaulting. Added `libgcc_s_system_interface` (a versioned
      `cc_runtime_stage0_shared_library` with `SONAME=libgcc_s.so.1`) to `system_libraries` for
      `:libstdcxx_linux` in `distros/rosdep/patches/llvm.shared-cxx-runtime.patch` so OS binaries
      share the distro's single `libgcc_s.so.1` unwinder.
    - When `test_security` built `sros2` (and therefore `rclpy` / `rcl` / `rcl_action`) in `exec`
      configuration, `cc_shared_runtime`'s static-library entries tripped `rules_cc`'s
      duplicate-static-library check across `cc_shared_library` targets. Passing the static archives
      via `user_link_flags` + `additional_inputs` in `is_tool_configuration()` resolves this.
    - 37 Bazel-packaged repositories in `rosdistro.repos` (e.g. `ompl`, `nao_lola`, `coal`, `mrpt3`,
      `nanoeigenpy`, `webots_ros2`) rely on git submodules that bloom/gbp flattened into release
      tarballs; `setup_workspace.py` now runs `git submodule update --init --recursive` when a
      repository contains `.gitmodules`.
35. **Bundled symbol isolation on OS builds (`fastdds.map`, `mcap.map`, `libgcc_s` `__cpu_model`).**
    Testing `rolling` `desktop_full` across all five OS sources surfaced three subtle ELF symbol
    collisions between ROS-built shared libraries and OS system libraries:
    - `libfastdds.so` statically bundled its own `sqlite3` and exported `sqlite3_*` globally,
      interposing `sqlite3_initialize@plt` inside the OS `libsqlite3.so.0` on `debian-trixie`,
      `fedora-44`, `fedora-45`, and `rhel-10` (leaving `libsqlite3.so.0`'s `sqlite3Config` zeroed
      and segfaulting in `sqlite3Malloc`). Added `distros/rosdep/rosdep-fastdds/fastdds.map`
      (`local: sqlite3*;`) via `-Wl,--version-script` on Linux.
    - `libmcap.so` (mcap 2.2.0 in rolling) statically bundled `zstd` 1.5.x and exported `ZSTD_*`
      globally, colliding with Fedora 44/45's `libzstd.so.1.6.0` inside `rosbag2_compression_zstd`.
      Added `mcap.map` (`local: ZSTD*; LZ4*; FSE_*; HUF_*; XXH_*; POOL_*;`) to `mcap_vendor`.
    - Removed `__cpu_indicator_init` and `__cpu_model` from `libgcc_s_stub.c` / `libgcc_s.map` in
      `llvm.shared-cxx-runtime.patch` so `lld` resolves `__cpu_model` from `libclang_rt.builtins.a`
      instead of failing with `R_X86_64_PC32` against a shared data symbol when compiling `mcap`
      2.2.0's PCLMULQDQ CRC32 dispatch on OS sources.
    - `render_closure_build_file(has_fastrtps_dynamic=...)` now omits `rmw_fastrtps_dynamic_cpp`
      from `//closure:talker` when absent (as in rolling, where `rmw_fastrtps_dynamic_cpp` was
      removed upstream).
36. **`-runtime` / `-dev` split for `.deb`, `.rpm`, `bcr` `.tar` + `.manifest.json`, and underlays.**
    One path classifier (`is_dev_path` in `@rosdep//packaging:ros_pkg.py` and
    `@ament_package//bazel:underlay_tar.py`) partitions every package's install tree into two
    strictly disjoint sets: dev (`include/**`, `share/<pkg>/cmake/**`, `lib/cmake/**`,
    `lib/pkgconfig/**`, `share/pkgconfig/**`,
    `opt/<vendor>/{include,lib/cmake,lib/pkgconfig,share/<pkg>/cmake}/**`, `**/*.a`, and
    `lib/lib*.so` when a sibling versioned `lib*.so.<N>` exists) and runtime (everything else).
    `ros_package_archive` now works on all 6 sources (including `bcr` as `.tar` +
    `.manifest.json`), emitting `:pkg` (runtime) and `:pkg_dev` (dev, with exact-version pin on
    runtime and OS `-dev` deps derived automatically from `rosdep_system_library`'s `hdrs` labels).
    `ros_package_set` packages every `ament_package` reachable from a metapackage root
    (`//:desktop_full_pkgs`, `//:desktop_full_pkgs_dev`, etc.) without editing per-package recipes;
    `ament_underlay` gained `variant = "all" | "runtime" | "dev"` (`//:desktop_full_runtime`,
    `//:desktop_full_dev`). Verified: `desktop` underlay split has 0 overlap / 0 missing / 0 extra
    across 26,555 files (`desktop_runtime.tar.gz` 495.7 MB / 17,336 files; `desktop_dev.tar.gz`
    7.0 MB / 9,219 files); 318 runtime + 318 dev packages built on `bcr` (`.tar` + `.manifest.json`)
    and `ubuntu-resolute` (`.deb`), 178 runtime + 178 dev `ros_core` RPMs on `fedora-44`, and
    runtime-only `@rcutils//:image_load` verified via `docker run` with zero headers/CMake files.
37. **Packaging & deduplicating transitive BCR dependencies in portable `bcr` tarballs (and how it
    dovetails with `shims/` and `vendored/`).** On a `bcr` source build, assembling a portable
    tarball that layers onto a barebones glibc Linux image requires collecting and deduplicating
    all transitive third-party shared libraries (e.g. Qt6 shared across Gazebo and RViz to satisfy
    LGPL and avoid ODR violations), helper binaries, and runtime assets (`lib/qt6/plugins`,
    `bin/qt.conf`, `share/`, Python site-packages) under `/opt/ros/<distro>/{bin,lib,include,share}`.
    Bzlmod does not allow redirecting another module's `bazel_dep(name = "foo")` to a different
    module name, so we combine three pieces that already fit the repo's architecture:
    - **Transitive interception via `distros/rosdep/shims/` + `distros/rosdep/vendored/`:**
      For shared libraries consumed by both ROS packages and vendored BCR modules (e.g. `qt6`,
      `assimp`, `protobuf`, `zlib`, `libpng`, `openssl`), `distros/rosdep/vendored.yaml` +
      `//tools/dev:vendor_shims` already generates `distros/rosdep/shims/<mod>/` and wires
      `local_path_override` in `distros/rosdep/vendored/overrides.MODULE.bazel`. Every transitive
      `bazel_dep(name = "<mod>")` inside vendored BCR modules (`gz-*`, `sdformat`, `dartsim`,
      `freeimage`, etc.) is routed through `cc_dynamic_facade` to the single `@rosdep-<key>`
      proxy, guaranteeing **one shared library** across the entire DAG (zero duplicate static
      copies, ODR- and LGPL-safe). `distros/rosdep/vendored/*.patch` stays strictly minimal
      (upstream build/visibility/shared-library fixes only — never FHS packaging logic).
    - **Tier 1 — Automatic aspect harvesting (`_package_deps_aspect`):** For all `bcr` targets
      (including unshimmed leaf BCR modules), the packaging aspect in
      `@rosdep//packaging:defs.bzl` walks `deps`, `dynamic_deps`, and `data` to collect every
      transitive `CcSharedLibraryInfo` `.so` into `<prefix>/lib/` (deduplicated by soname/basename)
      and, for `-dev`, `CcInfo` headers into `<prefix>/include/`, normalizing ELF `DT_RUNPATH` to
      `$ORIGIN:$ORIGIN/../lib` so the tarball is relocatable. This handles ~95% of pure C/C++
      transitive BCR deps with zero per-module boilerplate.
    - **Tier 2 — Explicit FHS asset hooks (`RosdepBcrBundleInfo`) on `rosdep-*` proxies:** For
      runtimes whose non-library assets need specific FHS paths (Qt6 plugins, QML imports,
      `bin/qt.conf`, Python runtime, `share/` data), `rosdep-<key>/bcr/BUILD.bazel` attaches a
      `RosdepBcrBundleInfo(files = ..., dev_files = ...)` provider mapping `(dest_relpath, File)`.
      Because `shims/` already funnels transitive `bazel_dep`s through `@rosdep-<key>`, both
      direct ROS consumers (RViz) and transitive vendored consumers (Gazebo via `shims/`) hit the
      exact same `RosdepBcrBundleInfo` hook automatically.
    - **Per-package vs. underlay/closure assembly:** Per-package `:pkg` tarballs contain only that
      package's own files plus `.manifest.json` referencing required `rosdep-*` bundles (mirroring
      `.deb`/`.rpm` `Depends:`); collection underlays (`ament_underlay`, e.g.
      `//:desktop_full_runtime`) and closure-only binary images merge the ROS packages with the
      deduplicated union of Tier 1 `.so`s and Tier 2 `RosdepBcrBundleInfo` assets, using the same
      `is_dev_path()` runtime/dev split.
38. **Why OS platforms must keep their native `glibc` versions (and not force path stripping).**
    We tested unifying all 5 OS platforms on `@llvm//constraints/libc:gnu.2.34` / `gnu.2.39` +
    `libstdcxx.14.2.0` + `build --experimental_output_paths=strip` to share cache across distros,
    and hit two hard blockers empirically:
    - **Distro-compiled `.so`s reference their own `glibc` symbol versions:** under
      `lld --no-allow-shlib-undefined`, Debian 13's `libboost_unit_test_framework.so` requires
      `__isoc23_sscanf@GLIBC_2.38` (rejecting `gnu.2.34`) and Ubuntu 26.04's `libopencv` requires
      `sqrtf@GLIBC_2.43` (rejecting `gnu.2.39`). Each OS platform must therefore pin its own
      `glibc` version in `distros/rosdep/rosdep/platforms/BUILD.bazel` (`bcr` stays on `gnu.2.34`).
    - **`--experimental_output_paths=strip` breaks third-party C/Rust toolchains:** even without
      forcing `CppCompile=+supports-path-mapping`, stripping output paths broke generated
      `config.h` / `_virtual_includes` in `m4`, `bison`, `nasm`, `dbus`, `libice`, `xkbcommon`,
      and `crt1.o` lookup in `rules_rs`. We reverted both and keep per-distro platforms intact.

## Decisions taken for the first version

These can be revisited; each is the smallest step that keeps the goals reachable.

1. **The ament and Rust rules stay in the RCR `rosdistro` module for now**, used from the registry,
   while third-party dependencies move to rosdep proxies. They then move to the packages in
   [Where `rosdistro`'s contents go](#where-rosdistros-contents-go), which is also when `ament_package`
   gets its structural enforcement and the `rosdistro` module drops out of workspaces.
2. **Python dependencies go through `rosdep-python3-*` proxies.** For `bcr` these wrap the workspace's
   `rosdep_pip` hub, locked from `<distro>/pyproject.toml`; for a distribution they wrap its
   `python3-*` packages. Recipes still loading `requirement()` from `rosdistro`'s `pip_ros` hub move
   over as part of dropping `rosdistro`.
3. **A system source is a target platform** that pins the toolchain's glibc and libstdc++ to the
   distribution's, with the third-party libraries from a locked archive snapshot; nothing comes from
   the host, so system builds are reproducible and match what the debs and rpms run on.
4. **Tests run in the distribution's root filesystem with bubblewrap,** not in a container daemon or a
   remote execution platform, so they work on any Linux host with user namespaces, in CI and locally.
5. **Images build on the distribution's own base** (its published root filesystem, or its registry
   image pulled by digest), with packages added as layers, rather than an image assembled from
   packages.
6. **The first milestone is lyrical `ros_core`**: proxies, recipes and a workspace that builds, before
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
4. `bazel run //tools/dev:propose_change -- --distro lyrical --commit --pr-body /tmp/pr.md` makes one
   commit per repository, holding both its `.repos` pin change and the matching recipe change, and
   writes the pull request description. Push the branch and open the pull request with it.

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

**The dev tooling doesn't depend on `tools/ci` or `tools/chores`, and never changes them.** Those build
and maintain the registry releases and must keep working as they are. What the dev tools need from
them is copied into `tools/dev/`: the workspace file templates (`workspace_templates.py`, from
`tools/ci/setup_workspace.py`) and the rosdistro reader (`rosdistro_fetch.py`, from
`tools/ci/rosdistro_lib.py`). When CI's templates gain something the dev workspace needs too, it is
copied over deliberately.

| Tool | What it does |
|---|---|
| `update_distros` | Pins every repository and writes the layered `<distro>/repos/*.repos` files; `--repo` re-pins selected repositories |
| `generate_rosdep` | Writes `rosdep/rosdep-<key>/` proxies by copying target definitions and `bazel_dep`s out of the `rosdistro` module (without depending on it), pins their libraries in each `overrides.MODULE.bazel`, and lists targets it couldn't assign to a key |
| `lock_system` | Resolves each system dependency source's packages (apt or rpm, including `resolved_roots` for virtual `Provides:` and RPM `with` version ranges), the matching prebuilt `protoc`,, and its base image's digest and layers, into `rosdep/rosdep/platforms/<source>.lock.json`; locks the source's pip packages and each distribution's `pyproject.toml` with uv |
| `split_rosdep_os` | Resolves `rosdep-*` keys against upstream `ros/rosdistro`'s `rosdep/{base,python}.yaml` + `rosdep/os_overrides.yaml`, syncs packages into `platforms/<source>.yaml`, and writes per-OS `<source>/BUILD.bazel` + dispatching root `BUILD.bazel` + `MODULE.bazel` (with zero `bcr_fallback`) |
| `vendor_shims` | Reads `rosdep/vendored.yaml` and writes the shim modules under `rosdep/shims/` and the `MODULE.bazel` patches and overrides under `rosdep/vendored/` that point vendored BCR modules at the `rosdep-*` proxies |
| `import_recipes` | Converts the latest `../modules` versions into `<distro>/recipes/<repo>/`, relabels third-party targets to the proxies, fixes compactness violations, and reports patches that don't apply at the pin |
| `setup_workspace` | Checks out a variant with vcs2l, turns each recipe into a branch, rebases onto new pins with `--rebase`, and writes the workspace files |
| `save_recipes` | Rolls each clone's branch back into its recipe's `overlay/` and `patches/` |
| `check_recipes` | Fails if a recipe doesn't apply cleanly to its repository's pin in `repos/` |
| `check_deps` | Fails if anything other than an `ament_package` depends on an `:ament_package`, or if a rosdep proxy depends on the `rosdistro` module |
| `propose_change` | Turns the pin and recipe changes in `distros/<distro>/` (against `--base`, default `origin/main`) into one signed-off commit per upstream repository, each holding exactly that repository's `.repos` entry and its recipe, with a message linking the upstream compare view to the patches and overlay files that changed; `--pr-body` writes the pull request description |
| `update_distros --release` *(planned)* | Pins every repository to the commit a rosdistro release names, in `<distro>/releases/<tag>.repos` |
| `setup_workspace --release` *(planned)* | Sets up a workspace at a release's commits, with the recipes rebased onto them |
| `render_modules` *(planned)* | Renders a release workspace into new module versions under `../modules`, for a registry pull request |

The packaging and container rules live in the `rosdep` module rather than `tools/dev`:
`@rosdep//packaging:defs.bzl` (`ros_package_archive`, `ros_package_image`, and the `ros_pkg` tool
that writes debs, rpms, layers and `setup.sh`), and `@rosdep//container:<source>` (the test runner).

# Status and roadmap

## Done

- **Tooling (`tools/dev/`):** Decoupled from `tools/ci` and `tools/chores`. `update_distros`,
  `generate_rosdep`, `split_rosdep_os`, `lock_system`, `import_recipes`, `setup_workspace`,
  `save_recipes`, `check_recipes`, `check_deps`, and `propose_change` are implemented with passing
  unit tests (`bazel test //tools/dev/...`).
- **Layered pins & `--config=ci`:** `update_distros` writes `<distro>/repos/*.repos` for lyrical
  and rolling, including a non-duplicating `ci.repos` layer (`rosidl_dds`, `system_tests`) and a
  pinless `ci.txt` filter (104 repos from `ros2/ros2` `lyrical/ros2.repos`). `setup_workspace`
  discovers packages by scanning for `package.xml`, automatically picking up extra in-repo modules
  (such as `rcr-nightly/tools/extra_modules/`).
- **lyrical `desktop_full`, all six dependency sources.** Zero `rosdistro`, zero `@pip_ros`:
  `check_recipes` 142 of 142, `check_deps` 0 violations. One pass from one state of the tree
  (2026-12-14, Windows changes, shared C++ runtime, `:ament_runtime`, `//closure:talker`, and
  `--local_test_jobs=HOST_CPUS*.25` included, x86_64 host), `bazel test --config=<source>
  --config=desktop_full --cache_test_results=no` (single attempt, no retries); every target built
  and every executed test passed on every source:

  | Source | Tests passed | Failed | Skipped | Wall time |
  |---|---|---|---|---|
  | `bcr` (glibc 2.34 + libc++) | 1286 | 0 | 23 | 1076s |
  | `ubuntu-resolute` | 1281 | 0 | 28 | 1021s |
  | `debian-trixie` | 1281 | 0 | 28 | 1009s |
  | `fedora-44` | 1281 | 0 | 28 | 980s |
  | `fedora-45` | 1281 | 0 | 28 | 1009s |
  | `rhel-10` | 1281 | 0 | 28 | 957s |

  (`bcr` runs 5 more tests than OS sources: `//closure:talker` plus 4 source-only tests.)
- **lyrical `--config=ci`, all six dependency sources.** Imported `rosidl_dds`
  (`rosidl_generator_dds_idl`) and `system_tests` (`test_cli`, `test_cli_remapping`,
  `test_communication`, `test_quality_of_service`, `test_rclcpp`, `test_rosidl_buffer`,
  `test_security`). Full `bcr --config=ci` passes **1279/1279** (23 skipped); all 8 `ci.repos`
  packages pass **80/80** across all six sources (`bcr`, `ubuntu-resolute`, `debian-trixie`,
  `fedora-44`, `fedora-45`, `rhel-10`).
- **rolling `desktop_full` and `--config=ci`, all six dependency sources.** Zero `rosdistro`, zero
  `@pip_ros`, `check_deps` 0 violations. All **446 `rolling` `desktop_full` packages** (6,443
  targets) build and pass 100% across all six sources, and all 7 `rolling` `ci.repos` packages
  (`rosidl_generator_dds_idl` + `system_tests`, where `test_cli_remapping` merged into `test_cli`)
  pass **79/79** across all six sources:

  | Source | `desktop_full` passed | Failed | Skipped | `ci.repos` passed |
  |---|---|---|---|---|
  | `bcr` (glibc 2.34 + libc++) | 1254 | 0 | 23 | 79/79 |
  | `ubuntu-resolute` | 1249 | 0 | 28 | 79/79 |
  | `debian-trixie` | 1249 | 0 | 28 | 79/79 |
  | `fedora-44` | 1249 | 0 | 28 | 79/79 |
  | `fedora-45` | 1249 | 0 | 28 | 79/79 |
  | `rhel-10` | 1249 | 0 | 28 | 79/79 |
- **lyrical `--config=rosdistro` — 100% green across ALL 6 dependency sources (27,614 / 27,614 targets
  each, ~1,800 packages, 644 recipes, 255 rosdep proxies, 195 OS-split proxies, `check_deps` 0
  violations):**

  | Source | Built / Total Targets | Status |
  | --- | ---: | --- |
  | `bcr` (glibc 2.34 + libc++) | 27,614 / 27,614 | **100% green** |
  | `ubuntu-resolute` | 27,614 / 27,614 | **100% green** |
  | `debian-trixie` | 27,614 / 27,614 | **100% green** |
  | `fedora-44` | 27,614 / 27,614 | **100% green** |
  | `fedora-45` | 27,614 / 27,614 | **100% green** |
  | `rhel-10` | 27,614 / 27,614 | **100% green** |

  All `workspace_dev/src/` recipe edits and upstream patches have been saved back to
  `distros/lyrical/recipes/` via `save_recipes` (including `gstreamer.jpegparser.patch` for
  `gstreamer_ros_babel_fish`, `rosdep-libpcl-all-dev/bcr` `qhull_r_library`, `moveit_kinematics`
  `pseudoinverse.hpp`, `ouster_ros` `file_util.cpp`, and `velodyne_pointcloud` dynamic PCL).
- **rolling `--config=rosdistro` — 100% green across ALL 6 dependency sources (23,985 / 23,985 targets
  each, 1,615 packages, 612 recipes, 255 rosdep proxies, `check_deps` 0 violations):**

  | Source | Built / Total Targets | Status |
  | --- | ---: | --- |
  | `bcr` (glibc 2.34 + libc++) | 23,985 / 23,985 | **100% green** |
  | `ubuntu-resolute` | 23,985 / 23,985 | **100% green** |
  | `debian-trixie` | 23,985 / 23,985 | **100% green** |
  | `fedora-44` | 23,985 / 23,985 | **100% green** |
  | `fedora-45` | 23,985 / 23,985 | **100% green** |
  | `rhel-10` | 23,985 / 23,985 | **100% green** |

  Seeded 468 additional recipes from `distros/lyrical/recipes/`, updated `mavlink` to
  `release/rolling/mavlink/2026.12.12-1`, added the new Rolling `rmf_zone_msgs` package and
  `rmf_task_sequence` `GoToZone`, fixed the Rolling `rosidl_typesupport_fastrtps_c`
  `msg__type_support_c_impl.hpp.em` alias collision, bumped `ament_index_cpp` to `1.14.2`, ported
  ~60 Rolling upstream API deltas (`rclcpp::spin_some`/`spin_all` removals, `tf2_ros/*.h` ->
  `.hpp`, `urdf/model.h` -> `.hpp`, `image_transport`/`CameraInfoManager` `RequiredInterfaces` +
  `rclcpp::QoS`, `rviz_common` `std::chrono::nanoseconds` `update()`, `rqt_gui_cpp` `plugin.cpp`,
  `libstdc++` `<cmath>`/`<iomanip>` includes), and fixed `rosdep-catch2` on
  `ubuntu-resolute`/`debian-trixie`. All edits saved back to `distros/rolling/recipes/`.
- **Not built on `fedora-45` and `rhel-10`:** `gz_physics_vendor`, `gz_sim_vendor`, `ros_gz_sim`,
  `ros_gz_sim_demos` and a few targets of `gz_fuel_tools_vendor`, `ros_gz` and `simulation` (about
  187 targets, no tests), `incompatible` because the distributions don't package `fcl` (decision 24).
- **OS dependency sources:** five sources locked (`ubuntu-resolute`, `debian-trixie`, `fedora-44`,
  `fedora-45`, `rhel-10` from Rocky Linux 10 + EPEL 10); **195** `rosdep-*` proxies split into
  `bcr/` and per-source subpackages by `split_rosdep_os` (plus 4 hand-managed: `gtest`, `tinyxml2`,
  `python3-yaml`, `python3-orjson`); 34 shim modules from `vendor_shims`, and 20 vendored modules
  pinned in `vendored.yaml` (16 of them remapped onto the proxies).
- **Linking and packaging:** `collect_transitive_dynamic_deps` is in `@rosdep//cc:defs.bzl` with
  `@rosdep//:linkage` and `--config=portable`. `:pkg`, `:pkg_dev`, `:image`, `:image_load`,
  `:pkg_install_test`, and `//:<layer>_install_test` build and verify runtime/dev `.deb`, `.rpm`,
  and `bcr` `.tar` + `.manifest.json` packages and OCI container images across all six sources
  (`bcr` on `gcr.io/distroless/cc-debian12` with deduplicated Tier 1/2 `_ros_bcr_deps_layer`,
  hermetic `@patchelf//:patchelf` `$ORIGIN` `DT_RUNPATH` rewriting, and full-stack verification:
  `//:ros_core_install_test` verified 181 tarballs and `//:desktop_full_install_test` verified 374
  tarballs + 58 deduplicated third-party `.so`s including Qt6/Gazebo/Ogre/FCL/OpenCV/PCL with 0
  unresolved `DT_NEEDED` and 0 non-`$ORIGIN` `RUNPATH`s).

## Open items

1. **Qt comes from the BCR on OS sources** (decision 27), and with it the BCR zlib, libpng,
   libjpeg-turbo, dbus and OpenSSL that Qt is built with. `bullet` (double precision), `libuuid`,
   `cdt`, `remotery`, `ogre-next` and `ode` also stay on the BCR for the vendored Gazebo modules.
2. **`fedora-44`'s toolchain headers.** Fedora 44 ships libstdc++ 16, yet Qt compiled there without
   the libstdc++ 16 patch, so the platform appears to compile against GCC 15 headers. Check the
   libstdc++ version the `fedora-44` platform pins.
3. **Windows and macOS are untested**, and Windows is blocked on the items in decision 28.
4. **Hand-kept metadata.** `os_overrides.yaml` holds the C/C++ target metadata (library names,
   include directories) and per-source package overrides; the `-dev` packages' `pkgconfig/*.pc`
   files could supply most of it. `keys.yaml` doesn't know the extra protobuf proxy targets or the
   MinGW flags added by hand to `bcr/BUILD.bazel` files, so `generate_rosdep write` would drop them.
5. **Test-runner plumbing** in `extensions.bzl` and `defs.bzl` exists because packages are unpacked
   without their install scripts: runfiles `lib/` links, `*.abi3.so` links, the `/r` runfiles bind,
   the `protoc` wrapper, FlexiBLAS in `rhel-10`'s `test_packages`. The host's `bash` also picks up
   the target's `libtinfo` through `LD_LIBRARY_PATH=lib` (a warning on the RPM sources).
6. **Other architectures.** Everything above ran on x86_64; the aarch64 locks and `protoc` archives
   exist and are unexercised.
7. **85 proxies have no OS branches yet.** None is reached up to `desktop_full` on an OS source
   except the ROS-shipped middleware (`fastdds`, `fastcdr`, `cyclonedds`, `zenoh-cpp`, `mimick`,
   `foonathan_memory`) and lint tools, which stay source-built.

## Key learnings

Hard-won lessons from bringing up both `lyrical` and `rolling` across `bcr` and five OS sources:

1. **Bundled C libraries inside ROS-built `.so`s silently interpose OS libraries at runtime.**
   Any ROS-built shared library (`libfastdds.so`, `libmcap.so`) that statically compiles a bundled
   copy of a third-party C library (`sqlite3`, `zstd`, `lz4`) and exports its symbols globally will
   interpose PLT calls inside the OS's own `libsqlite3.so.0` or `libzstd.so.1` whenever the ROS
   library is loaded first. Because Ubuntu compiles with `-Bsymbolic-functions` while Debian,
   Fedora, and Rocky do not, these crashes only surface on non-Ubuntu OS builds (`sqlite3Malloc`
   jumping to `NULL` via uninitialized `sqlite3Config`, or `ZSTD_CCtx` ABI mismatch against Fedora's
   `libzstd.so.1.6.0`). Always isolate bundled libraries with a Linux linker version script
   (`local: sqlite3*;`, `local: ZSTD*; LZ4*; ...`) or link them dynamically through their
   `rosdep-*` proxy.
2. **Never mix two C++ unwinders in one process — and keep `__cpu_model` out of `libgcc_s` stubs.**
   On `libstdcxx` OS builds, `libstdc++.so.6` expects `_Unwind_*@GCC_3.0` from the OS's
   `libgcc_s.so.1`. Linking LLVM's static `libunwind.a` into `.so`s causes SIGSEGV when exceptions
   cross shared-library boundaries (`libfastdds.so` → `_rclpy_pybind11.so`). Shipping a versioned
   `libgcc_s.so.1` link-time stub fixes unwinding, but it must *not* export `__cpu_model` or
   `__cpu_indicator_init`: Clang emits `R_X86_64_PC32` relocations expecting `__cpu_model` from
   `libclang_rt.builtins.a`, which `lld` rejects if a shared library exports it.
3. **`exec`-configuration tools run on `bcr` even during OS builds.**
   Build-time code generators (like `rosidl_parser`'s `generate_grammar_cache` or `sros2` in
   `exec` config) use the host/exec toolchain and `bcr` Python wheels (e.g. `lark 1.3.1`), while
   target tests run against the OS's packages (e.g. Debian/Fedora's older `python3-lark`). Any
   build-time serialized artifact (pickle, cache, generated code) must be version-tolerant or use
   a source-matched toolchain (as we do for `protoc`). Similarly, `cc_runtimes_toolchain` in
   `is_tool_configuration()` must pass static runtime archives via `user_link_flags` +
   `additional_inputs` to avoid `rules_cc`'s duplicate-static-library check across `cc_shared_library`
   targets.
4. **Minimal OS rootfs images have no `/bin/sh` or host conveniences.**
   Test helpers must be `py_test` (not `sh_test`), runfiles must be bound at a short path (`/r`) to
   stay under Linux's 128 KiB `PYTHONPATH` argv limit, and relative `LD_LIBRARY_PATH` entries must
   be absolutized before tests `chdir`.
5. **Bazel runfiles `AMENT_PREFIX_PATH` fallback breaks when tests prepend to an empty env var.**
   Both `ament_index_cpp` and `ament_index_python` fall back to `RUNFILES_DIR/TEST_WORKSPACE` only
   when `AMENT_PREFIX_PATH` is unset/empty. Upstream tests that prepend a temporary prefix via
   `tmp + ":" + getenv("AMENT_PREFIX_PATH")` turn an empty env var into a non-empty one, disabling
   the runfiles fallback and hiding all other packages (`pluginlib_utest`). Tests that mutate
   `AMENT_PREFIX_PATH` must seed from `ament_index_cpp::get_searcheable_paths()` when the env var is
   empty.
6. **Plugin libraries registered via static constructors require `alwayslink = True` and matching XML paths.**
   Without `alwayslink = True` on the underlying `cc_library`, `lld` drops unreferenced
   `PLUGINLIB_EXPORT_CLASS` translation units when linking a `cc_shared_library`, causing runtime
   `MultiLibraryClassLoader: Could not create object` failures (`point_cloud_transport`). Also check
   upstream `<library path="...">` in plugin XMLs when upstream consolidates libraries between
   distros.
7. **Host CPU oversubscription turns healthy launch tests flaky.**
   ROS launch tests spawn multiple processes per test target; running 1 test per host CPU core
   causes discovery/startup timeouts. Capping `--local_test_jobs=HOST_CPUS*.25` kept wall time
   identical (~1076s) while dropping `desktop_full` failures from 17 to 0 with zero retries.
8. **Upstream development branches carry real bugs and structural moves — check git history first.**
   Rolling brought genuine upstream bugs (e.g. `rclpy/src/rclpy/node.cpp` calling
   `PyErr_WarnFormat` via `warn_fini_failure` while holding `py::gil_scoped_release`, segfaulting
   `test_create_node`; `ros_gz_sim` assuming `gz-msgs` 13's `EntityFactoryWithNs` before Gazebo K
   is on BCR) and structural refactors (`rmw_fastrtps_shared_cpp` merged into `rmw_fastrtps_cpp`,
   `rmw_fastrtps_dynamic_cpp` removed, `component_container_{mt,isolated,event}` unified into
   `component_container`). Using narrow `glob()`s in recipes prevents file-list drift across commits.
9. **Sync `distros/rosdep/patches/` edits to `distros/rosdep/vendored/` and watch `git submodules`.**
   `setup_workspace` copies archive patches from `distros/rosdep/vendored/`, not
   `distros/rosdep/patches/`, so edits to `llvm.shared-cxx-runtime.patch` must be synced there. And
   37 `rosdistro.repos` repositories rely on git submodules that bloom/gbp flattened in release
   tarballs, requiring `git submodule update --init --recursive` during workspace setup.

## Next

1. **Windows host verification:** land the blocked items in decision 28 (staged BCR/MinGW pins and
   Windows pip hashes), then build and test on a Windows host.
2. **Qt through rosdep proxies on OS sources** and audit `fedora-44`'s GCC 15/16 toolchain headers.
3. **Packaging and toolchain:** wire `RosdepBcrBundleInfo` onto asset-heavy `rosdep-*` proxies
   (e.g. Qt6 plugins/`qt.conf`), extend `bcr` image/install tests to `desktop_full`, and `qemu` for
   rpm sources.
4. **CI and release workflow:** run `check_recipes`/`check_deps` in CI, add
   `update_distros --release` / `setup_workspace --release` / `render_modules`, and retire
   hand-maintained module patches.
