# Staged BCR Dependencies Used by `distros/`

Complete inventory of the **78** module versions from `bcr_staging/modules/` currently referenced by `distros/` (`lyrical` and `rolling`), cross-referenced with [bcr_staging/STATUS.md](../bcr_staging/STATUS.md) to plan full upstreaming to the [Bazel Central Registry (BCR)](https://registry.bazel.build).

## Summary

| Upstream Status | Modules | Action Required |
| --- | :---: | --- |
| **1. Pending** (upstream fix already merged in BCR) | **8** | Bump pin in `overrides.MODULE.bazel` / `vendored.yaml` and verify — **no upstream PR needed** |
| **2. Work in progress** (open PR in BCR) | **5** | Land open BCR PR, then bump pin in `distros/` |
| **3. Backlogged** (not yet upstreamed to BCR) | **65** | Author & merge BCR PR (or remove unused dependency), then bump pin |
| **Total** | **78** | **13** used directly on `bcr` + OS builds; **64** `bcr`-only (via `rosdep-*` proxies); **1** `--config=cuda` |

> **Note:** `llvm` (`archive_override` from `hermeticbuild/hermetic-llvm`), `rules_cc` (`0.2.31`), `libglvnd` (`1.7.0.bcr.1`), `magic_enum` (`0.9.8`), and all 39 legacy `qt*` modules (replaced by `rules_qt@0.1.1`) are already off `bcr_staging` in `distros/`.

## Upstreaming Plan

Ordered to reach **zero `bcr_staging` for all REP 2001 variants (`ros_core` → `desktop_full`)** as early as possible before clearing the `rosdistro` long tail.

### Phase 0: Immediate Wins — Already Merged in BCR (8 modules → 70 left)
Zero upstream PRs required. Bump pins in `distros/*/overrides.MODULE.bazel` (and adjust target names in `rosdep-*/bcr/BUILD.bazel` where needed), then verify with `bazel build --config=rosdistro`:
- [ ] `libexpat` → `2.9.0`
- [ ] `ffmpeg` → `7.1.1.bcr.beta.15` (or `9.0.1.beta.bcr.7`)
- [ ] `poco` → `1.14.2-20250528.bcr.2`
- [ ] `mujoco` → `4.1.0`+ (or `4.2.0` once PR #12545 lands)
- [ ] `libjpeg_turbo` → `3.2.2`
- [ ] `asmjit` → `0.0.0-20250628-a3199e8`
- [ ] `dbus` → `1.16.2`
- [ ] `suitesparse` → `7.12.3.bcr.1`

### Phase 1: Land Open BCR PRs (5 modules → 65 left)
Shepherd review/CI on existing PRs, then bump pins:
- [ ] `zlib` ([PR #11196](https://github.com/bazelbuild/bazel-central-registry/pull/11196)) — highest leverage (92 lyrical recipes)
- [ ] `semver` ([PR #12424](https://github.com/bazelbuild/bazel-central-registry/pull/12424)) — `bcr + OS`
- [ ] `muparser` ([PR #12425](https://github.com/bazelbuild/bazel-central-registry/pull/12425))
- [ ] `libserial` ([PR #12426](https://github.com/bazelbuild/bazel-central-registry/pull/12426))
- [ ] `geos` ([PR #12428](https://github.com/bazelbuild/bazel-central-registry/pull/12428))

### Phase 2: Clear `ros_core`, `ros_base`, and `desktop` (16 modules → 49 left)
Mostly small patch PRs to existing BCR modules. Prioritize `bcr + OS` modules first:
- **`bcr + OS` (4):**
  - [ ] `fmt` (`12.2.1.bcr.1` — `FMT_DEPRECATED_HEAVY_CORE` + `LINKABLE_MORE_THAN_ONCE`; 134 recipes)
  - [ ] `libuuid` (`2.42.4.bcr.2` — macOS `:uuid_system` alias)
  - [ ] `freetype` (`2.15.0.bcr.1` — `LINKABLE_MORE_THAN_ONCE`)
  - [ ] `ogre` (new BCR module `1.12.10` for `rviz_ogre_vendor`)
- **`bcr` only, `ros_core` / `ros_base` (9):**
  - [ ] `openssl` (`4.0.1.bcr.1` — 4 patches + `bazel/constants/*.bzl`; 39 recipes)
  - [ ] `fastdds` (`3.4.2.bcr.2` — 5 patches + `USE_THIRDPARTY_SHARED_MUTEX=1`)
  - [ ] `mimick` (`0.9.0.bcr.1` — `mach_o_plt_offsets_overflow.patch`)
  - [ ] `lttng-ust` (`2.14.0.bcr.1` — Clang uatomic + SONAME + Linux compat)
  - [ ] `lttng-tools` (new BCR module) + `popt` (`1.19.bcr.1`)
  - [ ] `cppcheck` (`2.20.0.bcr.1`), `uncrustify` (`0.82.0.bcr.1`), `tinyxml` (`2.6.2.bcr.2` mirror URL fix)
- **`bcr` only, `desktop` (3):**
  - [ ] `libpng` (`1.6.59.bcr.2` — `LINKABLE_MORE_THAN_ONCE`)
  - [ ] `libxcb` (`1.17.0.bcr.5` — disjoint extension IDs patch)
  - [ ] `systemd` (`260.1.bcr.3` — Linux compat + `HAVE_EPOLL_PWAIT2=0`)

### Phase 3: Clear `perception`, `simulation`, and `desktop_full` (13 modules → 36 left)
- **Gazebo / `simulation` (`bcr + OS`, 8 modules — submit in dependency order):**
  1. [ ] `sdformat` (`private_urdf_parser.patch`), `ogre-next` (C++23 + Metal patches), `gz-common` (`bazel_path_env.patch`), `draco` (new BCR module)
  2. [ ] `gz-rendering` (Metal patches) → `gz-gui` (new BCR module, Qt 6 via `rules_qt`) → `gz-sim` (overlay + 4 patches) + `gz-tools` (new BCR module)
- **Vision / `perception` (`bcr` only, 5 modules):**
  1. [ ] `glfw` (`3.5.1.bcr.1` — `prefer_loaded_xkbcommon.patch`), `vtk` (new BCR module)
  2. [ ] `pcl` (`1.15.1.bcr.5` — opt-in VTK/QVTK visualization flag; 51 recipes)
  3. [ ] `opencv` (NEON patch + `rules_qt` highgui + `libwebp`) + `opencv_contrib` (new BCR module; 106 recipes)

> **Community Launch Milestone:** After Phase 3, every REP 2001 variant (`ros_core` through `desktop_full`) builds on 100% upstream BCR with zero `bcr_staging`. Also cut an upstream `hermetic-llvm` BCR release carrying `shared-cxx-runtime.patch` so the `llvm` `archive_override` can be removed from `overrides.MODULE.bazel`.

### Phase 4: Remaining Small Patch PRs to Existing BCR Modules (7 modules → 29 left)
- [ ] `ceres-solver` (Bazel 9 `@rules_cc` loads; 17 recipes)
- [ ] `glu` (hermetic `@egl-registry`/`@opengl-registry` headers; 8 recipes)
- [ ] `cpp-httplib` (config flag to disable OpenSSL/zlib for PyTorch c10d)
- [ ] `websocketpp` (Boost 1.87+ Asio patch)
- [ ] `openvdb` (Clang template-keyword fix)
- [ ] `fp16` (Bazel 9 `@rules_cc` loads)
- [ ] `rules_cuda` (`--config=cuda` only — `cudart_static_archives_linkable_more_than_once` + `multiplatform_redist`)

### Phase 5: New BCR Modules for the `rosdistro` Long Tail (29 modules → 0 left)
Submit leaf modules before dependents:
1. **Last `bcr + OS` module (1):** `lely-core` (`lely_core_libraries`)
2. **PyTorch / `libtorch` cluster (7):**
   - Parallel leaves: `cutlass@4.6.1`, `ittapi`, `sleef`, `gloo`, `fbgemm`, `kineto`
   - Top-level: `libtorch` (after leaves + `cpp-httplib`)
3. **Heavy GUI / multimedia / sim modules (4):** `graphicsmagick`, `wxwidgets`, `gstreamer`, `webots`
4. **Small standalone hardware/sensor/utility leaves (17):**
   - `avahi` → `libiio`; `bluez` → `cwiid`
   - Independent: `babeltrace`, `gpsd`, `libcaer`, `libdc1394`, `libfreenect`, `libspnav`, `libtins`, `libuvc`, `openni2`, `phidget22`, `pybind11_json`, `xlink`, `zbar`

### Guardrails
- Add a CI check in `tools/dev/` rejecting any new `.rcr.` version in `distros/*/overrides.MODULE.bazel` or `distros/rosdep/vendored.yaml` against a shrinking allowlist.
- Remove `--registry=file://.../bcr_staging` from generated `.bazelrc` files in `tools/dev/setup_workspace.py` once the allowlist reaches 0.

## 1. Pending — Upstream Fix Merged in BCR (8)

Lowest-effort wins: upstream BCR already has the fix. Migrating these requires only updating the version pin (and any target name changes in the corresponding `rosdep-*/bcr/BUILD.bazel`).

| Module | Staged Version | Pinned In | Scope | Consumers (`rosdep-*` / Direct) | Recipes (`lyrical` / `rolling`) | Notes / Upstream Status |
| --- | --- | --- | --- | --- | :---: | --- |
| `libexpat` | `2.7.1.bcr.1.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-expat`, `rosdep-libiio-dev`, +2 more | 13 / 13 | Merged in BCR (2.9.0 includes WINDOWS_SUBS, lib/random_rand_s.c, and XML_STATIC for @platforms//os:windows). |
| `ffmpeg` | `7.1.1.bcr.beta.13.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-ffmpeg` | 7 / 7 | Merged in BCR in 7.1.1.bcr.beta.14, 7.1.1.bcr.beta.15, and 9.0.1.beta.bcr.7 (ffmpeg_config_checks.bzl uses the identical AC_TRY_LINK check). |
| `poco` | `1.14.2-20250528.bcr.1.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-libgstreamer-plugins-base1.0-dev` | 5 / 5 | Merged in BCR 1.14.2-20250528.bcr.2 via https://github.com/bazelbuild/bazel-central-registry/pull/12025 (2026-11-23), which compiles bundled utf8proc.c and adds @zlib and -lrt. |
| `mujoco` | `3.15.0.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-mujoco` | 4 / 4 | Resolved in BCR 4.1.0 via make_glfw_adapter_public.patch (backport of mujoco#4089); open BCR PR #12545 is for mujoco@4.2.0. Migration requires moving from 3.15.0 to 4.1.0+ and... |
| `libjpeg_turbo` | `3.1.3.bcr.4.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-libjpeg`, `rosdep-libturbojpeg` | 3 / 3 | Merged in BCR 3.2.2 (splits msvc-cl flags from :windows; note 3.2.2 matches msvc-cl only, not clang-cl, which still unblocks MinGW clang). |
| `asmjit` | `0.0.0-20250628-a3199e8.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-python3-torch` | 2 / 2 | Merged in BCR PR #11485 (https://github.com/bazelbuild/bazel-central-registry/pull/11485) as 0.0.0-20250628-a3199e8 (with package_metadata, defs.bzl, and test module). |
| `dbus` | `1.16.2.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-libdbus-dev` | 1 / 1 | Merged in BCR PR #11825 (https://github.com/bazelbuild/bazel-central-registry/pull/11825) as 1.16.2 (improved with dbus_config_h via implementation_deps). |
| `suitesparse` | `7.10.1.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-suitesparse` | 1 / 1 | Merged in BCR 7.12.3.bcr.1 (overlay/BUILD.bazel carries OSRF 2026 copyright and exposes all of these targets). |

## 2. Work in Progress — Open BCR PR (5)

An upstream PR is already open in `bazelbuild/bazel-central-registry`. Once merged, migrate the pin.

| Module | Staged Version | Pinned In | Scope | Consumers (`rosdep-*` / Direct) | Recipes (`lyrical` / `rolling`) | Notes / Upstream Status |
| --- | --- | --- | --- | --- | :---: | --- |
| `zlib` | `1.3.2.bcr.2.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-zlib` | 92 / 56 | Open BCR PR #11196: https://github.com/bazelbuild/bazel-central-registry/pull/11196 ('feat: add cc_shared_library target for zlib', opened 2026-10-19 by asymingt). Not yet in... |
| `geos` | `3.15.0.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-geos` | 4 / 4 | Open BCR PR #12428: Add geos@3.15.0 by @wep21 (https://github.com/bazelbuild/bazel-central-registry/pull/12428) |
| `semver` | `0.3.0.rcr.0` | `overrides.MODULE.bazel` | `bcr` + OS | **Direct:** `depthai`; `rosdep-python3-semver` | 2 / 1 | Open BCR PR #12424: Add semver@0.3.0 by @wep21 (https://github.com/bazelbuild/bazel-central-registry/pull/12424) |
| `libserial` | `1.0.0.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-libserial-dev` | 1 / 1 | Open BCR PR #12426: Add libserial@1.0.0 by @wep21 (https://github.com/bazelbuild/bazel-central-registry/pull/12426) |
| `muparser` | `2.3.5.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-muparser` | 1 / 1 | Open BCR PR #12425: Add muparser@2.3.5 by @wep21 (https://github.com/bazelbuild/bazel-central-registry/pull/12425) |

## 3. Backlogged — Needs Upstreaming to BCR (65)

Sorted by `lyrical` recipe blast radius (direct `bcr` + OS dependencies first among ties). High-impact targets at the top (`fmt`, `opencv`, `pcl`, `openssl`, `gz-*`, `ogre*`, `sdformat`) unlock the largest share of packages.

| Module | Staged Version | Pinned In | Scope | Consumers (`rosdep-*` / Direct) | Recipes (`lyrical` / `rolling`) | Notes / Upstream Status |
| --- | --- | --- | --- | --- | :---: | --- |
| `fmt` | `12.2.0.bcr.1.rcr.0` | `overrides.MODULE.bazel` | `bcr` + OS | **Direct:** `gz_utils_vendor`; `rosdep-fmt` | 134 / 132 | Adds FMT_DEPRECATED_HEAVY_CORE define (for ROS packages including <fmt/core.h>) and LINKABLE_MORE_THAN_ONCE tag; not in BCR 12.2.1 and open PR #12311 only drops rules_license. |
| `opencv` | `4.13.0.bcr.6.rcr.0` | `vendored.yaml` | `bcr` only | `rosdep-libopencv-dev` | 106 / 73 | Carries mjpeg_encoder_neon_int16_overflow.patch and Qt 6.10.2 (@qt/@qtbase) highgui integration + libwebp on OpenCV 4.13; BCR latest (5.1.0.bcr.3) has no patches and uses... |
| `opencv_contrib` | `4.13.0.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-libopencv-dev` | 106 / 73 | OpenCV extra modules (aruco, ximgproc, rgbd, tracking, etc.); integrated via rosdistro for aruco_opencv, depth_image_proc, depthai_filters, image_proc, and stereo_image_proc. |
| `pcl` | `1.15.1.bcr.3.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-libpcl-all-dev`, `rosdep-libpcl-common`, +17 more | 51 / 22 | Adds VTK/QVTK visualization support (@vtk, @zlib, HAVE_PNG/HAVE_QVTK/HAVE_ZLIB/PCL_VISUALIZATION_AVAILABLE, modified pcl_config.diff); BCR 1.15.1.bcr.4 still builds without VTK... |
| `openssl` | `4.0.1.bcr.0.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-openssl` | 39 / 31 | Carries 4 patches (perl_generation_default, perlasm_gnu_section_syntax, poly1305_sve2_hidden, windows_clang) and bazel/constants/*.bzl changes, none of which are present in BCR... |
| `ceres-solver` | `2.2.0.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-libceres-dev` | 17 / 14 | Adds Bazel 9 compatibility patch (loading cc_binary/cc_library/cc_test from @rules_cc//cc:defs.bzl); not in BCR 2.2.0 and no open BCR PR. |
| `glfw` | `3.4.0.bcr.3.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-libglfw3-dev` | 11 / 11 | Adds patches/prefer_loaded_xkbcommon.patch to avoid Wayland symbol interposition crashes when xkbcommon is already linked; not in BCR 3.5.1 and no open PR exists. |
| `libuuid` | `2.41.2.bcr.0.rcr.0` | `overrides.MODULE.bazel` | `bcr` + OS | **Direct:** `gz_common_vendor`; `rosdep-liblttng-ctl-dev`, `rosdep-uuid` | 8 / 6 | On macOS, aliases :uuid to an empty :uuid_system target so util-linux uuid.h doesn't shadow Apple SDK <uuid/uuid.h> (uuid_string_t) in Objective-C++; BCR 2.42.4.bcr.1 still... |
| `glu` | `9.0.3.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-wxwidgets` | 8 / 8 | Replaces system linkopts=['-lGL'] with hermetic @egl-registry and @opengl-registry header deps for sysroot-less toolchains; BCR 9.0.3 still uses -lGL and no open PR exists. |
| `mimick` | `0.9.0.rcr.1` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-mimick` | 8 / 8 | BCR 0.9.0.bcr.0 merged mach_o_vm_protect.patch (PR #9692), but still lacks mach_o_plt_offsets_overflow.patch; no open BCR PR. |
| `wxwidgets` | `3.3.4.rcr.0` | `vendored.yaml` | `bcr` only | `rosdep-wxwidgets` | 8 / 8 | Cross-platform C++ GUI toolkit (built with Qt 6 backend); exposed via @rosdistro//cc:wxwidgets for mrpt_gui, mrpt_apps_gui, mrpt_libapps_gui, mrpt_examples_cpp, and... |
| `graphicsmagick` | `1.3.49.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-graphicsmagick` | 7 / 0 | Image processing library (Magick++/MagickCore); exposed via @rosdistro//cc:graphicsmagick for nav2_map_server, nav2_system_tests, and 5 easynav_* map manager packages. |
| `fastdds` | `3.4.2.bcr.1.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-fastdds` | 6 / 4 | Carries 5 runtime/build patches (OpenSSL 4 const X509_NAME, TypeLookup deadlocks, macOS thread priority, TEST_TMPDIR) plus USE_THIRDPARTY_SHARED_MUTEX=1; none are in BCR... |
| `gstreamer` | `1.24.10.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-libgstreamer-plugins-base1.0-dev` | 5 / 5 | Multimedia pipeline framework (GStreamer core + base/good plugins); exposed via @rosdistro//cc:gstreamer for audio_capture, audio_play, gscam, and gstreamer_ros_babel_fish. |
| `cpp-httplib` | `0.50.1.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-libcpp-httplib-dev`, `rosdep-python3-torch` | 4 / 3 | Staged 0.50.1.rcr.0 without OpenSSL/zlib deps for PyTorch c10d plain-HTTP Unix socket control plane; BCR 0.67.0 hard-enables BoringSSL and zlib with no flag to disable them. |
| `libpng` | `1.6.58.bcr.1.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-libpng-dev` | 4 / 4 | Adds tags=['LINKABLE_MORE_THAN_ONCE'] in overlay/BUILD.bazel (plus .rcr.0 dep pins); upstream BCR 1.6.59.bcr.1 does not have LINKABLE_MORE_THAN_ONCE and no open PR exists. |
| `freetype` | `2.14.1.bcr.1.rcr.0` | `vendored.yaml` | `bcr` + OS | **Direct:** `gz_rendering_vendor`; `rosdep-libvtk` | 3 / 3 | Adds tags=['LINKABLE_MORE_THAN_ONCE'] (plus .rcr.0 dep pins); upstream BCR 2.15.0 does not have LINKABLE_MORE_THAN_ONCE and no open PR exists. |
| `avahi` | `0.8.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-libiio-dev` | 3 / 3 | mDNS/DNS-SD zero-configuration networking library; exposed via @rosdistro//cc:avahi for ardrone_sdk and used by bcr_staging:libiio for network device discovery. |
| `libiio` | `0.26.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-libiio-dev` | 3 / 3 | Analog Devices Industrial I/O (IIO) library; exposed via @rosdistro//cc:libiio for adi_iio and adi_imu. |
| `lttng-ust` | `2.14.0.rcr.1` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-liblttng-ust-dev` | 3 / 3 | Adds Clang uatomic fix, shared-library SONAME patch, lttng-ust-ctl target, and Linux target_compatible_with; BCR is still at 2.14.0 with no open PR. |
| `bluez` | `5.79.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-bluez` | 2 / 2 | Official Linux Bluetooth protocol stack (libbluetooth); exposed via @rosdistro//cc:bluez for robotraconteur and wiimote, and used by bcr_staging:cwiid. |
| `cutlass` | `4.6.1.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-python3-torch` | 2 / 2 | Newer upstream version 4.6.1 needed by libtorch@2.14.1.rcr.2 (BCR latest is 4.2.1), with overlay/BUILD.bazel exposing tools/util/include headers. |
| `fbgemm` | `0.0.0-20260514-bf6dce3.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-python3-torch` | 2 / 2 | Meta's low-precision matrix multiplication library for server inference; required by bcr_staging:libtorch (exposed via @rosdistro//cc:torch for libtorch_vendor and... |
| `gloo` | `0.0.0-20260610-74cc005.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-python3-torch` | 2 / 2 | Meta's collective communications library; required by bcr_staging:libtorch (exposed via @rosdistro//cc:torch for libtorch_vendor and torch_conversions). |
| `ittapi` | `3.26.3.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-python3-torch` | 2 / 2 | Intel Instrumentation and Tracing Technology (ITT) API; required by bcr_staging:libtorch (exposed via @rosdistro//cc:torch for libtorch_vendor and torch_conversions). |
| `kineto` | `0.0.0-20260805-15f4784.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-python3-torch` | 2 / 2 | PyTorch performance profiling library (libkineto); required by bcr_staging:libtorch (exposed via @rosdistro//cc:torch for libtorch_vendor and torch_conversions). |
| `libtorch` | `2.14.1.rcr.2` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-python3-torch` | 2 / 2 | PyTorch C++ core library (ATen, c10, TorchScript/JIT, optional CUDA/HIP/Vulkan/SYCL backends); exposed via @rosdistro//cc:torch for libtorch_vendor and torch_conversions. |
| `libxcb` | `1.17.0.bcr.3.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-libspnav-dev`, `rosdep-libxcb` | 2 / 1 | Adds patches/disjoint-extension-ids-across-libxcb-copies.patch to avoid extension cache ID aliasing when two libxcb copies share a connection; BCR 1.17.0.bcr.4 (PR #11902) only... |
| `openni2` | `2.2.0.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-libopenni2-dev` | 2 / 2 | OpenNI 2 depth-camera middleware (PrimeSense/Asus Xtion); exposed via @rosdistro//cc:openni2 for mrpt_hwdrivers and openni2_camera. |
| `sleef` | `3.8.0.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-python3-torch` | 2 / 2 | SIMD Library for Evaluating Elementary Functions (vectorized math); required by bcr_staging:libtorch (exposed via @rosdistro//cc:torch for libtorch_vendor and torch_conversions). |
| `systemd` | `260.1.bcr.2.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-libsystemd-dev`, `rosdep-libudev-dev` | 2 / 1 | Adds Linux target_compatible_with and disables HAVE_EPOLL_PWAIT2 for glibc 2.34 hermetic toolchain; BCR latest is still 260.1.bcr.2 with no open PR. |
| `vtk` | `9.3.1.rcr.0` | `vendored.yaml` | `bcr` only | `rosdep-libvtk` | 2 / 2 | Visualization Toolkit (3D computer graphics, image processing, and visualization); exposed via @rosdistro//cc:vtk for rtabmap and rtabmap_viz, and used by bcr_staging:pcl... |
| `websocketpp` | `0.8.2.bcr.1.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-libwebsocketpp-dev` | 2 / 2 | Adds boost_1_87_asio_io_context.patch for Boost 1.87+/Asio io_context compatibility; BCR 0.8.2.bcr.6 has no patches in source.json and no open BCR PR. |
| `xlink` | `0.5.0.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-xlink` | 2 / 0 | Luxonis XLink USB/PCIe host-device communication library for DepthAI/OAK cameras; exposed via @rosdistro//cc:xlink for depthai and depthai_ros_driver. |
| `gz-common` | `7.4.0.rcr.0` | `vendored.yaml` | `bcr` + OS | **Direct:** `gz_common_vendor` | 1 / 1 | Adds patches/bazel_path_env.patch to honor GZ_BAZEL_PATH under TEST_SRCDIR when consumed as an external Bazel module; not in BCR 7.4.0 or 8.0.0-pre1 and no open PR exists. |
| `gz-gui` | `10.0.0.rcr.0` | `vendored.yaml` | `bcr` + OS | **Direct:** `gz_gui_vendor` | 1 / 1 | Gazebo GUI framework (Qt 6 + Ogre2 rendering widgets); used by bcr_staging:gz-sim and gz-tools, and exposed via @rosdistro//cc/gz:gz-gui_library for gz_gui_vendor and ros_gz_sim. |
| `gz-rendering` | `10.0.2.rcr.0` | `vendored.yaml` | `bcr` + OS | **Direct:** `gz_rendering_vendor` | 1 / 1 | Adds 2 macOS Metal depth camera patches (depth clamp disable + uint4 Gaussian noise shader); not in BCR 10.1.0/11.0.0-pre1 and no open PR exists. |
| `gz-sim` | `10.5.0.rcr.0` | `vendored.yaml` | `bcr` + OS | **Direct:** `gz_sim_vendor` | 1 / 1 | Adds Qt6/gz-gui overlay BUILD.bazel and 4 patches (Linux EGL headless rendering, macOS sensors forceUpdate, runfiles root, GZ_SIM_INSTALL_PREFIX); none are in BCR 10.7.0 and no... |
| `gz-tools` | `2.0.3.rcr.1` | `vendored.yaml` | `bcr` + OS | **Direct:** `gz_tools_vendor` | 1 / 1 | Gazebo CLI (`gz`) command dispatcher and simulation launcher; exposed via @rosdistro//cc/gz:gz for ros_gz_sim. |
| `lely-core` | `2.3.5.rcr.0` | `lely_core_libraries/MODULE.bazel` | `bcr` + OS | **Direct:** `lely_core_libraries` | 1 / 1 | Lely CANopen C/C++ libraries and DCF Python code-generation tools (dcfgen/dcf2dev); exposed via @rosdistro//cc:lely_* for ros2_canopen / lely_core_libraries. |
| `ogre` | `1.12.10.rcr.1` | `rviz_ogre_vendor/MODULE.bazel` | `bcr` + OS | **Direct:** `rviz_ogre_vendor` | 1 / 1 | OGRE 1.12 3D rendering engine; historically exposed via @rosdistro//cc:RenderSystems for rviz_rendering (note: superseded/unreferenced in latest lyrical rosdistro lockfile). |
| `ogre-next` | `2.3.3.bcr.6.rcr.0` | `gz_rendering_vendor/MODULE.bazel` | `bcr` + OS | **Direct:** `gz_rendering_vendor` | 1 / 1 | BCR 2.3.3.bcr.8 merged the NEON boolean mask patch, but still lacks RCR's C++23 string nullptr fix, macOS Metal patches (metal_view_no_spritekit, metal_hidden_window_view), and... |
| `sdformat` | `16.1.0.rcr.0` | `vendored.yaml` | `bcr` + OS | **Direct:** `sdformat_vendor` | 1 / 1 | Adds private_urdf_parser.patch to hide vendored urdf_parser symbols/headers and avoid ABI clash with ROS 2 urdfdom; not present in BCR 17.0.0-pre2, and open PR #12047 is... |
| `babeltrace` | `1.5.11.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-python3-babeltrace` | 1 / 1 | CTF (Common Trace Format) trace reading/conversion library and Python bindings; exposed via @rosdistro//python:babeltrace for ROS 2 tracing analysis (tracetools_read). |
| `cppcheck` | `2.20.0.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-cppcheck` | 1 / 1 | Adds bin/cppcheck, bin_cfg genrule, and dist filegroup so cppcheck finds cfg/*.cfg next to /proc/self/exe (FILESDIR='.'); not in BCR 2.20.0. |
| `cwiid` | `0.6.00.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-cwiid` | 1 / 1 | Nintendo Wiimote Bluetooth interface library; exposed via @rosdistro//cc:cwiid for the ROS wiimote driver package. |
| `draco` | `1.5.7.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-libdraco-dev` | 1 / 1 | Google's 3D geometric mesh and point-cloud compression library; exposed via @rosdistro//cc:draco for draco_point_cloud_transport and used by gz-gui and gz-sim. |
| `fp16` | `0.0.0-20210320-0a92994.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-fp16` | 1 / 0 | Replaces BCR's patch-based BUILD.bazel (native cc_library without load, incompatible with Bazel 9) with overlay/BUILD.bazel loading @rules_cc//cc:defs.bzl and rules_license; no... |
| `gpsd` | `3.25.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-gpsd` | 1 / 1 | GPS daemon client library (libgps); exposed via @rosdistro//cc:gpsd for the ROS gpsd_client package. |
| `libcaer` | `3.3.15.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-libcaer` | 1 / 1 | Low-level C/C++ driver library for iniVation event-based (neuromorphic) cameras; exposed via @rosdistro//cc:libcaer for libcaer_vendor. |
| `libdc1394` | `2.2.7.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-libdc1394-dev` | 1 / 1 | IEEE 1394 (FireWire) digital camera control library; exposed via @rosdistro//cc:libdc1394 for pangolin. |
| `libfreenect` | `0.6.4.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-libfreenect-dev` | 1 / 1 | OpenKinect driver library for Xbox Kinect v1 sensors; exposed via @rosdistro//cc:freenect for mrpt_hwdrivers. |
| `libspnav` | `1.2.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-libspnav-dev` | 1 / 1 | 3Dconnexion SpaceNavigator 6-DOF input device client library; exposed via @rosdistro//cc:libspnav for the ROS spacenav package. |
| `libtins` | `4.5.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-libtins-dev` | 1 / 1 | High-level C++ network packet crafting and sniffing library; exposed via @rosdistro//cc:libtins for mola_input_ouster (Ouster LiDAR pcap parsing). |
| `libuvc` | `0.0.7.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-libuvc-dev` | 1 / 1 | Cross-platform USB Video Class (UVC) camera library; exposed via @rosdistro//cc:libuvc for pangolin. |
| `lttng-tools` | `2.14.0.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-liblttng-ctl-dev`, `rosdep-lttng-tools` | 1 / 1 | LTTng tracing control library (liblttng-ctl) and sessiond/consumerd daemons; exposed via @rosdistro//cc:lttng_ctl and lttng_sessiond_bins for ROS 2 lttngpy tracing. |
| `openvdb` | `11.0.0.bcr.1.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-libopenvdb-dev` | 1 / 0 | Adds fix_nodemanager_template_keyword.patch for newer Clang C++ template-keyword diagnostics; BCR latest is still 11.0.0.bcr.1 with no open PR. |
| `phidget22` | `1.19.20240304.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-libphidget22` | 1 / 1 | Phidgets USB sensor/actuator driver library; exposed via @rosdistro//cc:phidget22 for the ROS libphidget22 package. |
| `popt` | `1.19.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-liblttng-ctl-dev` | 1 / 1 | Adds _GNU_SOURCE and Linux HAVE_GLOB_PATTERN_P local_defines (fixing Clang >= 16 implicit vasprintf() and glibc glob_pattern_p() conflict) plus rules_license; BCR latest is... |
| `pybind11_json` | `0.2.15.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-pybind11-json-dev` | 1 / 1 | Header-only bridge between pybind11 and nlohmann::json; exposed via @rosdistro//cc:pybind11_json for rmf_fleet_adapter_python. |
| `tinyxml` | `2.6.2.bcr.1.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-tinyxml` | 1 / 1 | Replaces hardcoded netcologne.dl.sourceforge.net mirror URL with downloads.sourceforge.net; BCR latest is still 2.6.2.bcr.1 with the netcologne mirror and no open PR. |
| `uncrustify` | `0.82.0.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-uncrustify` | 1 / 1 | Adds missing_algorithm_include.patch; BCR latest is still 0.82.0 with no open PR. |
| `webots` | `2025.0.0.rcr.0` | `vendored.yaml` | `bcr` only | `rosdep-webots` | 1 / 1 | Cyberbotics Webots open-source robot simulator and C/C++/Python controller libraries; exposed via @rosdistro//cc:webots for webots_ros2_driver. |
| `zbar` | `0.23.93.rcr.0` | `overrides.MODULE.bazel` | `bcr` only | `rosdep-zbar` | 1 / 1 | Barcode and QR code scanning library; exposed via @rosdistro//cc:zbar for zbar_ros. |
| `rules_cuda` | `0.3.0.rcr.0` | `workspace_templates.py` | `--config=cuda` | *(transitive / root)* | 0 / 0 | BCR 0.4.0 merged clang host_defines, but still lacks cudart_static_archives_linkable_more_than_once.patch and multiplatform_redist.patch; no open BCR PR. |
