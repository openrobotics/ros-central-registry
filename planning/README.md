# A revised developer experience for the RCR

**Status:** draft plan. Not yet implemented.

## Summary

Today developers edit released Bazel modules. We want them to work in a live workspace that
tracks the latest upstream code instead, and have the released modules generated from it.

- **Source of truth:** a per-distribution tree in this repo, holding the pinned upstream commits
  and the Bazel overlays and patches for every package.
- **Released modules:** rendered from a snapshot of that tree whenever a distribution is released.
- **Third-party libraries:** one small `ros_vendor_<x>` proxy module per library, replacing the
  single `rosdistro` module that bundles them all.
- **Automation:** agentic workflows keep the tree aligned with upstream, find quality problems,
  render releases and backport fixes. People review pull requests.

## Background

**How ROS is developed.** ROS is spread over many repositories. Each usually has a `rolling`
branch with the latest code. Once a year a new distribution (such as Lyrical) is cut from a
stable commit on `rolling`. At that point each repository gets a new branch (for example
`lyrical`) that lives for the lifetime of the distribution. Distributions aim for API and ABI
stability, so changes on `rolling` are backported to that branch selectively, repository by
repository.

```mermaid
flowchart LR
    r1["rolling"] --> r2["rolling"] --> r3["rolling"] --> r4["rolling"]
    r2 -- "distribution cut:<br>new lyrical branch" --> l1["lyrical"]
    l1 --> l2["lyrical"] --> l3["lyrical"]
    r3 -. "selective backport" .-> l2
    l1 -. "release tag" .-> t1["lyrical/2026-10-05"]
    l3 -. "release tag" .-> t2["lyrical/2026-11-09"]
```

This is why the RCR needs one developer tree per distribution: `distros/rolling/` follows the
`rolling` branches and `distros/lyrical/` follows the `lyrical` branches, and the two diverge
over time.

**How ROS is released.** A maintainer cuts a release of a distribution as a tag on
[`ros/rosdistro`](https://github.com/ros/rosdistro), named like `lyrical/2026-10-05`. At that tag,
`lyrical/distribution.yaml` lists every package with its release version. Those versions become
the Debians and RPMs.

**How the RCR works today.** There is one Bazel module per ROS package. Each module downloads the
upstream release tarball, then overlays and patches it so it builds as part of a wider ROS 2
Bazel build. The modules track specific Lyrical releases. Tooling in `tools/ci` creates a
workspace for editing a module's overlay and patches, then rolls the edits up into a new module
version.

**The problem.** That workflow is hard to follow correctly and it produces merge conflicts.

## The new model

Each distribution gets a directory that developers work in directly:

```
distros/
  lyrical/
    ros2.repos                  # every repository, pinned to a commit
    modules/
      rclcpp_lifecycle/         # Bazel overlay and patches for this package
      ...
  rolling/
    ros2.repos
    modules/
      ...
```

`modules/` and `bcr_staging/` at the repo root stop being edited by hand. They become the
rendered output of a snapshot of `distros/<distro>/`.

```mermaid
flowchart LR
    upstream["Upstream repositories<br>rolling and lyrical branches"]
    rosdistro["ros/rosdistro<br>release tags"]
    dev["distros/DISTRO<br>ros2.repos + overlays and patches<br>(source of truth)"]
    registry["modules and bcr_staging<br>versioned Bazel modules"]
    release["GitHub release<br>workspace files for<br>Linux, Windows, macOS"]

    upstream -- "daily sync (agent, PR)" --> dev
    rosdistro -- "new tag" --> render["Render release<br>(agent, PR)"]
    dev --> render
    render --> registry
    dev -- "backport comment on a PR" --> registry
    registry -- "weekly rollup, then tag" --> release
```

| | Today | Proposed |
|---|---|---|
| What developers edit | A released module, through a generated workspace | A subset of the distribution at the latest commits, saved back to `distros/<distro>/` |
| Where overlays and patches live | Inside each immutable module version | `distros/<distro>/modules/<package>/` |
| How upstream drift is found | At the next release bootstrap | Daily, by an agent that opens a pull request |
| How a module version is made | By hand, with `create-patch` | Rendered from a snapshot, or by a backport comment |
| How a fix reaches a past release | A new version written by hand | Fixed on the developer branch first, then backported |
| Where third-party libraries come from | `@rosdistro//cc:<x>`, all bundled in one module | `ros_vendor_<x>`, one module and one install layer per library |

## What a developer does

1. Create a workspace for `rolling` or `lyrical`, naming the packages or variant to work on.
2. Edit the checked-out packages in the workspace, then build and test.
3. Save the edits back to `distros/<distro>/modules/<package>/`.
4. Open a pull request.
5. If past releases need the fix, comment on the pull request to backport it.

## Workspaces are subsets, built by our own tool

A distribution is large (`distros/lyrical/ros2.repos` pins 750 repositories), and most developers
want only a few packages. So a workspace is always a subset of the distribution.

**One pin file per distribution.** `ros2.repos` is the only place commits are pinned. We do not
keep a separate `.repos` file per variant: the same repository could then be pinned to different
commits in different files, and a variant would stop being a strict subset of the distribution.

**The scope is an argument.** The developer asks for packages (`rclcpp_lifecycle`) or a variant
(`ros_core`, `ros_base`, `desktop`, `desktop_full`, `perception`, `simulation`). The tool works
out the dependency closure. A variant is itself a ROS package, so its membership is computed and
nobody maintains a list by hand.

**Why not vcstool.** `ros2.repos` stays in vcstool format, because ROS developers know it and
`vcs import` still works for anyone who wants the raw sources. We don't use vcstool to build
workspaces, because it can only clone whole repositories. It can't:

- select a subset by package or variant, since a `.repos` file lists repositories and one
  repository often holds many packages;
- lay each package's overlay and patches onto the clone, without which the source doesn't build
  with Bazel;
- generate the workspace's `MODULE.bazel` and other Bazel files.

**What the tool does.** It replaces today's `setup-workspace` and `vendor-module`.

```mermaid
flowchart TD
    pins["distros/DISTRO/ros2.repos<br>all pinned commits"]
    scope["Scope: packages or a variant"]
    ovl["distros/DISTRO/modules<br>overlays and patches"]
    tool["Workspace tool"]
    edit["Packages to edit:<br>cloned at the pinned commit,<br>overlay and patches applied"]
    deps["Their dependencies:<br>referenced by pinned commit,<br>fetched by Bazel when needed"]
    ws["Workspace<br>MODULE.bazel and Bazel config"]

    pins --> tool
    scope --> tool
    ovl --> tool
    tool --> edit
    tool --> deps
    edit --> ws
    deps --> ws
    edit -- "save edits back" --> ovl
```

1. Read the pins from `ros2.repos`.
2. Resolve the scope to its dependency closure, and from there to repositories.
3. Clone the packages to be edited at their pinned commits, with their overlay and patches
   applied.
4. Reference the remaining dependencies by pinned commit, so Bazel fetches each one only when a
   build needs it.
5. Generate the workspace's Bazel files.
6. In the other direction, write a developer's edits back to
   `distros/<distro>/modules/<package>/` as an updated overlay and patches. This is the part of
   `create-patch` that survives.

The automated workflows use the same tool. The daily sync can test only the packages whose pins
moved plus everything that depends on them, and the nightly runs the full set.

## Third-party libraries become `ros_vendor_<x>` modules

This section summarises the direction from
[discussion #264](https://github.com/openrobotics/ros-central-registry/discussions/264).

**Today.** One module, `rosdistro`, sits between every ROS package and every third-party library
from the Bazel Central Registry (BCR):

- Its `MODULE.bazel` declares and pins all the BCR dependencies of the whole distribution.
- Its `cc/BUILD.bazel` wraps them, with about 130 `cc_shared_library` targets and 270 aliases in
  one file. ROS packages depend on `@rosdistro//cc:<x>`.
- Its `:ament_package` bundles every third-party shared library and every pip dependency into one
  install prefix.

This causes two problems. Most patches that touch a dependency also have to touch `rosdistro`.
And the libraries can't be separated: any node's runfiles carry the bundle of all of them,
whether or not the node links them.

**Proposed.** Each third-party library gets its own small proxy module, `ros_vendor_<x>`, where
`<x>` is the library's rosdep key. Naming by rosdep key means the dependencies in a `package.xml`
map straight onto module names, with no change to the rosdep database. The proxy depends on the
BCR module and adds what ROS needs on top:

- **Shared-library targets.** It wraps the BCR target in a `cc_shared_library`, so the library is
  built and exported in one place and ROS packages link it dynamically. Without this Bazel links
  everything statically into each binary, which costs roughly ten times the storage and slows
  incremental builds.
- **Packaging.** It can be packaged as its own tar layer, like any ROS package.
- **A switch between source and system.** Later, the proxy can choose between the library built
  from source (the default) and one the target operating system provides. That is what makes
  Debians and RPMs of Bazel-built ROS possible.

```mermaid
flowchart LR
    subgraph today["Today"]
        a1["rcl_logging_spdlog"] --> r["rosdistro<br>all third-party libraries"]
        a2["rosbag2_storage_mcap"] --> r
        r --> b1["BCR: spdlog"]
        r --> b2["BCR: mcap"]
        r --> b3["BCR: everything else"]
    end
    subgraph proposed["Proposed"]
        c1["rcl_logging_spdlog"] --> v1["ros_vendor_spdlog"]
        c2["rosbag2_storage_mcap"] --> v2["ros_vendor_mcap"]
        v1 --> d1["BCR: spdlog"]
        v2 --> d2["BCR: mcap"]
    end
```

**Why tar layers matter.** With one layer per package and one per vendored library, an install
can be assembled the way colcon lays out an isolated install: each package in its own prefix,
stacked as layers. An install then holds only what its packages link and import, and the layers
can be added to a container image or copied to a device.

```
install/
  rcl_logging_spdlog/     # one layer per ROS package
  rosbag2_storage_mcap/
  ros_vendor_spdlog/      # one layer per third-party library
  ros_vendor_mcap/
```

**Where versions are pinned.** Pinning BCR versions moves out of `rosdistro` and into the root
workspace, which is standard Bazel practice. Each RCR release ships the set of BCR versions known
to work with it, so there is still one tested version of each library per release.

**Alternatives considered.** Both were discussed in #264:

- *Upstream the shared-library targets to the BCR.* This is the ideal end state and is worth
  pursuing in parallel, but ROS-specific additions are unlikely to be accepted there.
- *Maintain `.rcr` forks of BCR modules.* A fork would replace the BCR module for all code in a
  downstream build, including non-ROS code, and adds patches to carry.

**Constraints from the discussion.**

- The change is made one library at a time, and `rosdistro` keeps a deprecated alias for a
  release so downstream `BUILD` files survive the move.
- Fully static binaries for stripped-down images must remain possible.

## Automated workflows

| Workflow | Trigger | What it does | Output |
|---|---|---|---|
| Upstream sync | Daily | Updates the commits in `ros2.repos`, converts upstream changes into Bazel changes, fixes overlays and patches, then runs a full build and test | Pull request for review |
| Quality runs | Nightly | Runs test deflaking, ASan, MSan, TSan and fuzzing on `lyrical` and `rolling` | Issues tracking each failure, plus metrics |
| Metrics | Each quality run | Retains results over time and generates a dashboard of test performance (duration, flake rate and similar) | Dashboard |
| Release render | Daily check for new `ros/rosdistro` tags | For a new `lyrical` or `rolling` tag, creates a `.repos` file at the exact released commits, fixes what is needed to build and test, then renders versioned Bazel modules | New modules in `modules/` and `bcr_staging/` |
| Backport | Comment on a pull request | Incorporates that pull request's change into the affected module as a new version | New module version |
| Rollup | Weekly | Collects backported versions into the next `.rcr.X` patch release | New `ros@<release>.rcr.X` |
| Publish | New `ros` module version | Tags the release (for example `lyrical.2026-10-05.rcr.2`) and creates a GitHub release with the files needed to set up a ROS workspace on Linux, Windows or macOS | Tag and GitHub release |

### Keeping aligned with upstream, and measuring quality

```mermaid
flowchart TD
    tips["New upstream commits"] --> sync["Daily sync agent"]
    sync --> bump["Update ros2.repos"]
    bump --> fix["Convert upstream changes<br>and fix overlays and patches"]
    fix --> test["Full build and test"]
    test --> pr["Pull request for review"]
    pr --> dev["distros/DISTRO"]

    dev --> nightly["Nightly quality runs<br>deflaking, ASan, MSan, TSan, fuzzing"]
    nightly --> issues["Issues for failures"]
    nightly --> metrics["Retained metrics"]
    metrics --> dashboard["Dashboard<br>duration, flake rate"]
```

### Releasing and backporting

A backport is requested with a comment on the pull request that made the fix:

- `@gemini backport lyrical.2026-10-05` targets one release.
- `@gemini backport lyrical` targets the distribution.

```mermaid
sequenceDiagram
    participant R as ros/rosdistro
    participant D as distros/DISTRO
    participant A as Agent
    participant M as modules (registry)
    participant G as GitHub releases

    R->>A: New tag lyrical/2026-10-05
    A->>D: Snapshot at the released commits
    A->>A: Fix, build and test
    A->>M: Render versioned modules

    Note over D: Later, a fix merges on the developer branch
    D->>A: "@gemini backport lyrical.2026-10-05"
    A->>M: New module version with the fix
    M->>M: Weekly rollup creates .rcr.2
    M->>G: Tag lyrical.2026-10-05.rcr.2 and publish workspace files
```

## Prior art

[mjcarroll/rcr-nightly](https://github.com/mjcarroll/rcr-nightly) already proves most of this. It
builds and tests the `ros2.repos` tips on top of the RCR every night, carries RCR overlays and
patches forward onto newer commits, tests upstream pull requests and hunts flaky tests. It does so
from outside the RCR, by rewriting the generated workspace. This plan takes its ideas and builds
them into the RCR as the primary workflow.

This branch already has the first piece: `distros/<distro>/ros2.repos` and
`bazel run //tools/dev:update_distros` to regenerate them.

## Migration (proposed scope)

This is a first cut at phasing, to be refined. The principle is that the current workflow keeps
working until the new one has produced a real release, and each phase ends with a check that can
pass or fail.

| Phase | What is built | Done when |
|---|---|---|
| 1. Seed the developer tree | Copy the overlays and patches from the current Lyrical modules into `distros/lyrical/modules/`. Pin `ros2.repos` to the commits of the current release. Build the workspace tool: scope by package or variant, clone and apply overlays, and save edits back. | A workspace made from `distros/lyrical/` passes the same tests as the current release. |
| 2. Render | Tooling that renders a snapshot of the tree into versioned modules. | Rendering the current release reproduces what is in `modules/`, or every difference is explained. |
| 3. Track upstream | Move the Lyrical pins to the branch tips and add `rolling`. Add the daily sync, starting with mechanical fixes and adding the agent for what those can't handle. | The sync has opened passing pull requests for both distributions over a sustained period. |
| 4. Switch the release path | The release render replaces the nightly bootstrap. Add the backport comment and adapt the weekly rollup. Retire `vendor-module` and `create-patch`, and update `AGENTS.md`, the skills and the docs. | One real `ros/rosdistro` release and one backport have gone through the new path. |
| 5. Quality runs | Nightly deflaking, sanitizers and fuzzing, with issues opened for failures. Retained metrics and the dashboard. | Failures open issues without manual triage, and the dashboard shows a history. |
| 6. Publish | Tag each new `ros` module version and create the GitHub release with workspace files for each platform. | A release can be set up from its GitHub release on Linux, Windows and macOS. |
| 7. Vendor modules | Add `ros_vendor_<x>` proxies one library at a time, repoint the ROS packages that use each one, and leave a deprecated alias in `rosdistro`. Replace the all-in-one `rosdistro` bundle with per-library layers. | No ROS package depends on `@rosdistro//cc:*`, and an install contains only the libraries its packages link. |

```mermaid
flowchart LR
    p1["1. Seed the developer tree"] --> p2["2. Render"]
    p1 --> p3["3. Track upstream"]
    p2 --> p4["4. Switch the release path"]
    p3 --> p4
    p3 --> p5["5. Quality runs"]
    p6["6. Publish"]
    p4 --> p7["7. Vendor modules"]
```

Phases 2 and 3 can run in parallel once phase 1 is done. Phase 5 only needs phase 3. Phase 6
depends only on the registry, so it can start at any time.

Phase 7 touches the overlay of nearly every package that uses a third-party library. It is placed after phase 4 so that those edits are made once, in the new tree, with the daily sync
and its tests in place. It could instead start before phase 1; the option to avoid is doing it
while two copies of every overlay exist.

**Main risk:** between phases 1 and 4 there are two copies of every overlay and patch. A fix made
through the current workflow has to be mirrored into `distros/<distro>/modules/`, or it is lost
at the switch. The shorter that window, the better; phase 2's reproduction check is also what
detects a missed fix.

## Open questions

1. Does `@gemini backport lyrical` mean the latest Lyrical release, or every Lyrical release the
   fix applies to?
2. What exactly goes in the GitHub release for each platform? Discussion #264 proposes a starting
   layout: one file per variant listing its `bazel_dep`s, an example `MODULE.bazel` and lock file,
   `.bazelrc`, `.bazelversion`, Python and Rust requirement locks, and toolchain patches.
3. Where are the long-term metrics stored, and where is the dashboard hosted?
4. What happens to the existing `tools/ci` workflow (`setup-workspace`, `vendor-module`,
   `create-patch`) and to the nightly bootstrap, which the release render replaces?
5. rcr-nightly needs about 25 test packages that are not released to `rosdistro`
   (`system_tests`, `test_tf2` and similar). Do they belong in `distros/<distro>/modules/`? Work
   is under way upstream to add test repositories to the `rosdistro` distribution cache, which may
   answer this.
6. How are the overlays and patches already in `modules/` migrated into `distros/<distro>/modules/`?
7. When upstream cuts a new distribution from `rolling`, how is its `distros/<distro>/` tree
   created? The natural answer is to copy `distros/rolling/` at that point, mirroring the upstream
   branch.
8. When an upstream change is backported from `rolling` to `lyrical`, the matching Bazel change
   already exists in `distros/rolling/`. Should the daily sync reuse it for `distros/lyrical/`?
9. How does a `ros_vendor_<x>` proxy choose between the source-built and the system-provided
   library? #264 has two proposals: a global flag, or keying on the target platform so that it
   works with cross-compilation.
10. `ros_vendor_<x>` modules are written by the RCR and are not in upstream `rosdistro`. Where do
    they live, and how do they relate to upstream's existing `<x>_vendor` packages (for example
    `spdlog_vendor`)?
11. `rosdistro` also bundles every pip dependency. Do Python dependencies get the same
    per-dependency treatment, or stay as one locked requirements file in the root workspace?
