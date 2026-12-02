# Overview

This directory is work in progress towards developer tooling to make it easier for the community to create distribution workspaces and maintain Bazel files. It is not yet released, but planned for 2027.

# Distributions

Each `<distro>/ros2.repos` is a [vcstool](https://github.com/dirk-thomas/vcstool) file. It has one
entry for every repository in that distribution's `distribution.yaml` in
[ros/rosdistro](https://github.com/ros/rosdistro). Each entry is pinned to the commit at the tip of
the development branch named in the repository's `source` entry. A repository with no `source`
entry uses its `doc` entry instead. The branch name is the trailing comment on each `version:` line.

Regenerate every distribution, or a single one:

```bash
bazel run //tools/dev:update_distros
bazel run //tools/dev:update_distros -- --distro rolling
```

Don't edit these files by hand. The generator:

- leaves a file untouched unless at least one pin changed;
- keeps the previous pin, marked stale, if a branch can't be resolved but the repository URL is
  unchanged;
- lists repositories it can't pin as comments at the end of each file.

## Repositories that can't be pinned

This is a snapshot from 2026-12-01, generated against ros/rosdistro at
[`7e3d57f`](https://github.com/ros/rosdistro/tree/7e3d57f7bad4a219d375ad3e1a23bcb20ff6eaa8).
The comment block at the end of each `ros2.repos` is always up to date.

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
