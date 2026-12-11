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
stable releases.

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

Most development happens against `Rolling Ridley`, the continuously updated development distribution. A
repository's default branch (often called `rolling`, `main` or `master`) usually targets it.

Many repositories also keep a separate branch for each stable distribution they support, such as
`humble`, `jazzy` or `lyrical`. A stable distribution promises a stable API and ABI for its
lifetime, so maintainers selectively backport changes from Rolling to these branches. Backports are
mostly bug fixes. New features are backported only when they don't break the API or ABI, and
breaking changes are not backported at all.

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
   release-specific patches the maintainer has recorded for that package, and tags the result
   `release/<distro>/<package>/<version>-<increment>`, for example
   `release/lyrical/rclcpp/32.0.3-1`. It also generates the Debian and RPM packaging branches the
   build farm uses.
4. bloom opens a pull request against ros/rosdistro that sets the repository's `release` version
   for that distribution to `<version>-<increment>`. Once it merges, the
   [ROS build farm](https://build.ros2.org) builds binary packages from the release repository.

The *increment* starts at 1 for each new upstream version. It goes up when the same upstream
version is released again, for example because the release patches or packaging changed.

The release repositories are what the ROS Central Registry builds from. Each module's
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
│   │   ├── patches/                 changes to upstream files (git format-patch, applied in order)
│   │   └── PIN                      the upstream commit this recipe was saved against
│   ├── overrides.MODULE.bazel       known-good BCR versions, include()d by the workspace MODULE.bazel
│   ├── compactness_baseline.txt     known violations of the compact-dependency rule, to be fixed
│   ├── pyproject.toml               Python requirements for the distribution (locked with uv)
│   └── cargo.toml                   Rust crates for the distribution
└── rosdep/
    ├── keys.yaml                    which @rosdistro//cc targets each rosdep key's proxy owns
    └── rosdep-<key>/                proxy Bazel module for one rosdep key (MODULE.bazel + BUILD.bazel)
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
3. **A workspace can be serialised to debs, rpms or `:tar` layers** above a distroless container
   (with [rules_img](https://github.com/bazel-contrib/rules_img)), using the techniques in
   [ros-build-infra-party](https://github.com/asymingt/ros-build-infra-party). This needs one global
   setting that switches every third-party dependency between a hermetic `bazel_dep` on the BCR and
   a `cc_import` of the system library.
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

- `MODULE.bazel` has a `bazel_dep` on each BCR module the key needs. The versions written there are
  only minimums; each distribution's `overrides.MODULE.bazel` pins the known-good ones.
- `BUILD.bazel` keeps the target names packages already use, so moving a package over is a
  mechanical relabelling (`@rosdistro//cc:eigen` becomes `@rosdep-eigen//:eigen`):
  - `cc_library` facades for the key and any finer-grained targets (e.g. `boost.asio`);
  - `cc_shared_library` targets (`*_shared`) where packages need one dynamic copy;
  - `:ament_package`, which carries the library files and licence for packaging in hermetic mode,
    and the system package names to depend on in system mode.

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
- `PIN` records the upstream commit the recipe was saved against. It must match the repository's
  pin in `repos/`; CI checks that it does and that every patch applies there.

The first recipes are imported from the latest version of each package in `../modules`:

| From `modules/<pkg>/<latest>/` | To `<distro>/recipes/<repo>/` |
|---|---|
| `MODULE.bazel` | `overlay/<package_path>/MODULE.bazel`, with third-party `rosdistro` dependencies replaced by `rosdep-<key>` dependencies |
| `overlay/**` | `overlay/<package_path>/**`, with `@rosdistro//cc:X` relabelled to `@rosdep-<key>//:X` |
| `patches/*.patch` | `patches/`, re-rooted under `<package_path>/` and converted to `git format-patch` form |

Patches written against release tarballs don't always apply to development branches. The importer
tries each one against the pinned checkout and reports those that fail, for a developer to fix with
the [workflow](#developer-workflow) below.

## Packaging and the hermetic/system switch

- **The switch** is one build setting, `--@rosdep_config//:mode=hermetic|system`, in a tiny shared
  module that every proxy depends on and `select()`s on:
  - **hermetic** (the default): the facade wraps the BCR target, and the proxy's `:ament_package`
    ships its libraries, so the result is self-contained. This is what `:tar` layers on a distroless
    base use.
  - **system**: the facade is a `cc_import` of the system library, built against a sysroot taken
    from the target base image, and the proxy's `:ament_package` ships nothing but the system package
    names, so a deb or rpm can `Depends:`/`Requires:` them.
- **System package names** come from rosdep's own resolution of each key to apt and dnf package names
  (the [extended rosdistro cache](https://tfoote.github.io/rosdistro/) already records them, with apt
  versions).
- **Packages** follow ros-build-infra-party: next to each `:ament_package` and its `:tar`, a `pkg_deb`
  and a `pkg_rpm` generated from the `package.xml` (name, version, description, licence) and the
  dependencies above, and `image_manifest` targets that stack `:tar` layers on a distroless base.

## Compact dependency chains

- **The rule:** an `:ament_package` target may only appear in the `deps` of another `ament_package`.
- **Enforcement:** a check over a generated workspace fails if any other rule depends on an
  `:ament_package`.
- **Existing violations** are fixed during import: `ament_index` and `launch_ros_binary` targets that
  list another package's `:ament_package` are relabelled to that package's `:ament_index`. If that
  turns out not to provide something they need, the gap is closed in the ament rules rather than by
  keeping the heavy dependency.

## Decisions taken for the first version

These can be revisited; each is the smallest step that keeps the goals reachable.

1. **The ament, Python and Rust rules stay in the RCR `rosdistro` module** for now, used from the
   registry, while third-party C/C++ dependencies move to rosdep proxies. Splitting the rules into
   their own module under `distros/` is a later step.
2. **Python dependencies keep using the `pip_ros` hub** that `rosdistro` provides. Python rosdep
   proxies (`rosdep-python3-numpy`) will wrap one shared hub per distribution, generated from
   `pyproject.toml` and a checked-in `uv.lock`.
3. **System mode builds against a sysroot taken from the target base image**, not the host, so system
   builds are reproducible and match what the debs and rpms run on.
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
  refused unless `--message` is given, in which case they become one new commit and patch;
- `PIN`: the upstream commit.

Review `git diff distros/` and commit in the RCR repository.

## Moving a repository to a newer upstream commit

1. `bazel run //tools/dev:update_distros -- --distro lyrical --repo rclcpp` re-pins one repository
   (or every repository, without `--repo`).
2. `bazel run //tools/dev:setup_workspace -- --distro lyrical --variant ros_core --rebase` fetches the
   new pins and rebases each clone's `rcr/<distro>` branch onto them. Patches that still apply move
   without help; a conflict stops in that clone for you to resolve with `git rebase`. Overlay files
   can't conflict, but new or removed upstream files may need BUILD changes, which you make in place.
3. `save_recipes` writes the rebased recipes and the new `PIN`s.
4. One RCR commit contains both the `.repos` pin change and the matching recipe change.

## Guard rails

- **No lost work.** `setup_workspace` refuses to reset or rebase a clone with uncommitted changes, or
  with commits that haven't been saved to its recipe, unless given `--force`.
- **Pins and recipes move together.** `//tools/dev:check_recipes` (run in CI) fails if a recipe's
  `PIN` differs from its repository's pin, or if any of its patches fails to apply there.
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
| `generate_rosdep` | Writes `rosdep/rosdep-<key>/` proxies by copying target definitions and `bazel_dep`s out of the `rosdistro` module, and lists targets it couldn't assign to a key |
| `import_recipes` | Converts the latest `../modules` versions into `<distro>/recipes/<repo>/`, relabels third-party targets to the proxies, fixes compactness violations, and reports patches that don't apply at the pin |
| `setup_workspace` | Checks out a variant with vcs2l, turns each recipe into a branch, rebases onto new pins with `--rebase`, and writes the workspace files |
| `save_recipes` | Rolls each clone's branch back into its recipe's `overlay/`, `patches/` and `PIN` |
| `check_recipes` | Fails if a recipe's `PIN` differs from `repos/` or a patch doesn't apply there |
| `check_deps` | Fails if anything other than an `ament_package` depends on an `:ament_package` |
| `update_distros --release` *(planned)* | Pins every repository to the commit a rosdistro release names, in `<distro>/releases/<tag>.repos` |
| `setup_workspace --release` *(planned)* | Sets up a workspace at a release's commits, with the recipes rebased onto them |
| `render_modules` *(planned)* | Renders a release workspace into new module versions under `../modules`, for a registry pull request |

# Status and roadmap

## Done

- **Layered pins:** `update_distros` writes `<distro>/repos/*.repos` for lyrical and rolling, with
  `--repo` to move selected pins.
- **rosdep proxies:** `generate_rosdep` writes a proxy per key in `rosdep/keys.yaml`. The 27
  proxies there cover every third-party target lyrical `ros_core` uses. Three (`clang-format`,
  `clang-tidy`, `pybind11`) still alias the `rosdistro` target, because the repositories they wrap come
  from `rosdistro`'s module extensions.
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

## Next

1. Port the 13 patches that didn't apply, port the upstream tests the hints list, and run the full
   `ros_core` test suite in the dev workspace.
2. Widen to `ros_base`, `desktop` and `desktop_full`: extend `rosdep/keys.yaml` (`generate_rosdep
   propose` drafts it), import the remaining recipes, and fix what the importer can't infer.
3. Fix the compactness violations, then add the packaging targets and system mode.
4. Bring in rolling, starting from lyrical's recipes.
5. Move the ament, Python and Rust rules out of `rosdistro`, replace the three bridged proxies, and add
   Python proxies over a shared hub.
6. Run `check_recipes --apply` and `check_deps` in CI, then the agent job that re-pins, rebases, fixes,
   tests and opens pull requests.
7. Add the release workflow (`update_distros --release`, `setup_workspace --release`,
   `render_modules`), prove it by rendering lyrical `ros_core` for an existing release and comparing
   the result with the modules already in `../modules`, then retire the hand-maintained module
   patches and hand the nightly bootstrap over to it.
