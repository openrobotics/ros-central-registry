# `bcr_staging/modules` Status

Audit of all **153** modules in `bcr_staging/modules/`, checked against:
- **Latest RCR distribution:** `modules/ros/lyrical.2026-10-05.rcr.2` (`rosdistro@lyrical.2026-10-05.rcr.13`, 1,860 pinned ROS modules on `origin/main`, plus transitive `bcr_staging` dependencies).
- **Upstream BCR:** live `bazelbuild/bazel-central-registry` `main` branch (`metadata.json`, `overlay/`, `patches/`, and open/merged PRs).

## Summary

| Category | Count | Criteria |
| --- | ---: | --- |
| **[1] Deprecated** | **1** | Merged in BCR and zero `.rcr.` references in `lyrical.2026-10-05.rcr.2` |
| **[2] Pending** | **19** | Merged in BCR, but still referenced by `lyrical.2026-10-05.rcr.2` |
| **[3] Work in progress** | **8** | Open PR in `bazelbuild/bazel-central-registry` |
| **[4] Backlogged** | **125** | Not yet submitted to BCR (includes 39 Qt 6.10.2 modules & 13 `libtorch` stack modules) |
| **Total** | **153** | |

---

## [1] Deprecated (1)

Upstream fix is merged in the BCR and **no RCR module in `lyrical.2026-10-05.rcr.2`** still references an `.rcr.` version. Safe to remove from `bcr_staging` once older releases no longer need it.

| Module | Staged Version(s) | Upstream BCR Latest | `lyrical.2026-10-05.rcr.2` `.rcr.` Refs |
| --- | --- | --- | --- |
| [`libxml2-go`](#libxml2-go) | `0.0.0-20250331-c934e3f.bcr.1.rcr.0` | `0.0.0-20250331-c934e3f.bcr.2` | None |

### `libxml2-go`

- **Staged version(s):** `0.0.0-20250331-c934e3f.bcr.1.rcr.0` | **Upstream BCR latest:** `0.0.0-20250331-c934e3f.bcr.2`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** None
- **Why we carry it:** Upstream BCR 0.0.0-20250331-c934e3f.bcr.2 (PR #11745) includes the exact libxml2_2_15_compat.patch and overlays, and lyrical.2026-10-05.rcr.2 has zero .rcr. references to it.
- **RCR changes:** Added libxml2_2_15_compat.patch and bumped bazel_dep libxml2 from 2.13.5 to 2.15.3.
- **Upstream status:** Merged in BCR 0.0.0-20250331-c934e3f.bcr.2 via https://github.com/bazelbuild/bazel-central-registry/pull/11745 (2026-11-13).

## [2] Pending (19)

An upstream fix or module is **merged in the BCR**, but `lyrical.2026-10-05.rcr.2` (or a staged consumer) still references an `.rcr.` version and has not yet migrated.

| Module | Staged Version(s) | Upstream BCR Latest | `lyrical.2026-10-05.rcr.2` `.rcr.` Refs |
| --- | --- | --- | --- |
| [`asmjit`](#asmjit) | `0.0.0-20250628-a3199e8.rcr.0` | `0.0.0-20250628-a3199e8` | `0.0.0-20250628-a3199e8.rcr.0` |
| [`dbus`](#dbus) | `1.16.2.rcr.0` | `1.16.2` | `1.16.2.rcr.0` |
| [`ffmpeg`](#ffmpeg) | `7.1.1.bcr.beta.13.rcr.0` | `9.0.1.beta.bcr.7` | `7.1.1.bcr.beta.13.rcr.0` |
| [`glog`](#glog) | `0.7.1.bcr.1.rcr.0`, `0.7.1.bcr.1.rcr.1` | `0.7.1.bcr.2` | `0.7.1.bcr.1.rcr.0` |
| [`libexpat`](#libexpat) | `2.7.1.bcr.1.rcr.0` | `2.9.0` | `2.7.1.bcr.1.rcr.0` |
| [`libglvnd`](#libglvnd) | `1.7.0.rcr.0` | `1.7.0.bcr.1` | `1.7.0.rcr.0`, `1.7.0.rcr.1` |
| [`libice`](#libice) | `1.1.2.rcr.0` | `1.1.2` | `1.1.2.rcr.0` |
| [`libjpeg_turbo`](#libjpeg_turbo) | `3.1.3.bcr.4.rcr.0` | `3.2.2` | `3.1.3.bcr.4.rcr.0` |
| [`libsm`](#libsm) | `1.2.5.rcr.0` | `1.2.5` | `1.2.5.rcr.0` |
| [`libxcb-cursor`](#libxcb-cursor) | `0.1.5.rcr.0` | `0.1.5` | `0.1.5.rcr.0` |
| [`libxcb-image`](#libxcb-image) | `0.4.1.rcr.0` | `0.4.1` | `0.4.1.rcr.0` |
| [`libxcb-render-util`](#libxcb-render-util) | `0.3.10.rcr.0` | `0.3.10` | `0.3.10.rcr.0` |
| [`libxcb-util`](#libxcb-util) | `0.4.1.rcr.0` | `0.4.1` | `0.4.1.rcr.0` |
| [`libxcb-wm`](#libxcb-wm) | `0.4.2.rcr.0` | `0.4.2` | `0.4.2.rcr.0` |
| [`mujoco`](#mujoco) | `3.15.0.rcr.0` | `4.1.0` | `3.15.0.rcr.0` |
| [`paho.mqtt.c`](#pahomqttc) | `1.3.14.rcr.0` | `1.3.16` | `1.3.14.rcr.0` |
| [`poco`](#poco) | `1.14.2-20250528.bcr.1.rcr.0` | `1.14.2-20250528.bcr.2` | `1.14.2-20250528.bcr.1.rcr.0` |
| [`rules_perl`](#rules_perl) | `1.1.2.rcr.0` | `2.2.0` | `1.1.2.rcr.0` |
| [`suitesparse`](#suitesparse) | `7.10.1.rcr.0` | `7.12.3.bcr.1` | `7.10.1.rcr.0` |

### `asmjit`

- **Staged version(s):** `0.0.0-20250628-a3199e8.rcr.0` | **Upstream BCR latest:** `0.0.0-20250628-a3199e8`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `0.0.0-20250628-a3199e8.rcr.0` (via `bcr_staging:fbgemm@0.0.0-20260514-bf6dce3.rcr.0`), `0.0.0-20250628-a3199e8.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Brand-new module authored in RCR for FBGEMM; subsequently merged into BCR as asmjit@0.0.0-20250628-a3199e8 (PR #11485), but fbgemm and rosdistro still pin 0.0.0-20250628-a3199e8.rcr.0.
- **RCR changes:** Initial overlay/BUILD.bazel for AsmJit static library (ASMJIT_STATIC) with rules_license and rules_cc@0.2.26.rcr.0.
- **Upstream status:** Merged in BCR PR #11485 (https://github.com/bazelbuild/bazel-central-registry/pull/11485) as 0.0.0-20250628-a3199e8 (with package_metadata, defs.bzl, and test module).

### `dbus`

- **Staged version(s):** `1.16.2.rcr.0` | **Upstream BCR latest:** `1.16.2`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `1.16.2.rcr.0` (via `bcr_staging:avahi@0.8.rcr.0`), `1.16.2.rcr.0` (via `bcr_staging:qtbase@6.10.2.rcr.0`), `1.16.2.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Brand-new module authored in RCR; subsequently merged into BCR as dbus@1.16.2 (PR #11825), but avahi, qtbase, and rosdistro still pin 1.16.2.rcr.0.
- **RCR changes:** Initial Bazel overlay (BUILD.bazel, config.h.in, dbus_config_checks.bzl, dbus/dbus-arch-deps.h) providing :dbus and :dbus_shared.
- **Upstream status:** Merged in BCR PR #11825 (https://github.com/bazelbuild/bazel-central-registry/pull/11825) as 1.16.2 (improved with dbus_config_h via implementation_deps).

### `ffmpeg`

- **Staged version(s):** `7.1.1.bcr.beta.13.rcr.0` | **Upstream BCR latest:** `9.0.1.beta.bcr.7`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `7.1.1.bcr.beta.13.rcr.0` (via `bcr_staging:qtmultimedia@6.10.2.rcr.0`), `7.1.1.bcr.beta.13.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Forked 7.1.1.bcr.beta.13 to add patches/sysctl.patch (AC_TRY_LINK for HAVE_SYSCTL with <sys/sysctl.h>) plus .rcr.0 dep pins; upstream BCR already merged the exact sysctl fix in 7.1.1.bcr.beta.14/15 and 9.0.1.beta.bcr.7, but qtmultimedia and rosdistro still pin 7.1.1.bcr.beta.13.rcr.0.
- **RCR changes:** Added patches/sysctl.patch (checking <sys/sysctl.h> via AC_TRY_LINK) and updated dep pins to .rcr.0 versions.
- **Upstream status:** Merged in BCR in 7.1.1.bcr.beta.14, 7.1.1.bcr.beta.15, and 9.0.1.beta.bcr.7 (ffmpeg_config_checks.bzl uses the identical AC_TRY_LINK check).

### `glog`

- **Staged version(s):** `0.7.1.bcr.1.rcr.0`, `0.7.1.bcr.1.rcr.1` | **Upstream BCR latest:** `0.7.1.bcr.2`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `0.7.1.bcr.1.rcr.0` (via `bcr_staging:libtorch@2.14.1.rcr.2`)
- **Why we carry it:** After RCR PR #263 dropped the glog_internal_namespace_ shim in 0.7.1.bcr.1.rcr.1, native_cc_rules_fix.patch is identical to upstream BCR 0.7.1.bcr.1/0.7.1.bcr.2 (only rules_cc@0.2.26.rcr.0 differs); libtorch@2.14.1.rcr.2 still pins 0.7.1.bcr.1.rcr.0.
- **RCR changes:** In 0.7.1.bcr.1.rcr.1, only MODULE.bazel rules_cc pin differs from upstream 0.7.1.bcr.1 (previous 0.7.1.bcr.1.rcr.0 had a now-removed compatibility shim).
- **Upstream status:** Upstream BCR 0.7.1.bcr.1 and 0.7.1.bcr.2 already have identical native_cc_rules_fix.patch; only libtorch still pins 0.7.1.bcr.1.rcr.0.

### `libexpat`

- **Staged version(s):** `2.7.1.bcr.1.rcr.0` | **Upstream BCR latest:** `2.9.0`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `2.7.1.bcr.1.rcr.0` (via `bcr_staging:qtbase@6.10.2.rcr.0`), `2.7.1.bcr.1.rcr.0` (via `bcr_staging:wxwidgets@3.3.4.rcr.0`), `2.7.1.bcr.1.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Forked 2.7.1.bcr.1 to add @platforms//os:windows config substitutions for MinGW/Windows; BCR 2.9.0 already has full Windows support, but qtbase, wxwidgets, and rosdistro still pin 2.7.1.bcr.1.rcr.0.
- **RCR changes:** Added @platforms//os:windows branch to expand_template substitutions in overlay/BUILD.bazel (plus rules_cc@0.2.26.rcr.0).
- **Upstream status:** Merged in BCR (2.9.0 includes WINDOWS_SUBS, lib/random_rand_s.c, and XML_STATIC for @platforms//os:windows).

### `libglvnd`

- **Staged version(s):** `1.7.0.rcr.0` | **Upstream BCR latest:** `1.7.0.bcr.1`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `1.7.0.rcr.0` (via `bcr_staging:qtbase@6.10.2.rcr.0`), `1.7.0.rcr.0` (via `bcr_staging:webots@2025.0.0.rcr.0`), `1.7.0.rcr.0` (via `bcr_staging:wxwidgets@3.3.4.rcr.0`), `1.7.0.rcr.1` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Brand-new module authored in RCR; subsequently merged into BCR as 1.7.0 (PR #11826) and updated in 1.7.0.bcr.1 (PR #12413), but qtbase, webots, and wxwidgets still pin 1.7.0.rcr.0.
- **RCR changes:** Initial Bazel overlay (BUILD.bazel, glvnd_stubs.bzl, gl_stub_gen.cc) generating link-time-only libglvnd stubs.
- **Upstream status:** Merged in BCR PR #11826 (1.7.0) and PR #12413 (1.7.0.bcr.1, https://github.com/bazelbuild/bazel-central-registry/pull/12413).

### `libice`

- **Staged version(s):** `1.1.2.rcr.0` | **Upstream BCR latest:** `1.1.2`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `1.1.2.rcr.0` (via `bcr_staging:libsm@1.2.5.rcr.0`), `1.1.2.rcr.0` (via `bcr_staging:qtbase@6.10.2.rcr.0`)
- **Why we carry it:** Brand-new module authored in RCR; subsequently merged into BCR as libice@1.1.2 (PR #11818), but libsm and qtbase still pin 1.1.2.rcr.0.
- **RCR changes:** Initial Bazel overlay (BUILD.bazel, libice_config_checks.bzl) building libice with rules_cc_autoconf.
- **Upstream status:** Merged in BCR PR #11818 (https://github.com/bazelbuild/bazel-central-registry/pull/11818) as 1.1.2 (improved with implementation_deps for private headers).

### `libjpeg_turbo`

- **Staged version(s):** `3.1.3.bcr.4.rcr.0` | **Upstream BCR latest:** `3.2.2`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `3.1.3.bcr.4.rcr.0` (via `bcr_staging:graphicsmagick@1.3.49.rcr.0`), `3.1.3.bcr.4.rcr.0` (via `bcr_staging:gstreamer@1.24.10.rcr.0`), `3.1.3.bcr.4.rcr.0` (via `bcr_staging:gz-gui@10.0.0.rcr.0`), `3.1.3.bcr.4.rcr.0` (via `bcr_staging:gz-sim@10.5.0.rcr.0`), `3.1.3.bcr.4.rcr.0` (via `bcr_staging:libuvc@0.0.7.rcr.0`), ... (+5 more)
- **Why we carry it:** Forked 3.1.3.bcr.4 solely to split MSVC-only flags (/Ox, -wd4996) out of :windows WIN_COPTS so MinGW clang works; BCR 3.2.2 already splits @rules_cc//cc/compiler:msvc-cl from :windows, but 10 modules still pin 3.1.3.bcr.4.rcr.0.
- **RCR changes:** Moved /Ox and -wd4996 from WIN_COPTS into a compiler select() for msvc-cl/clang-cl in overlay/BUILD.bazel.
- **Upstream status:** Merged in BCR 3.2.2 (splits msvc-cl flags from :windows; note 3.2.2 matches msvc-cl only, not clang-cl, which still unblocks MinGW clang).

### `libsm`

- **Staged version(s):** `1.2.5.rcr.0` | **Upstream BCR latest:** `1.2.5`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `1.2.5.rcr.0` (via `bcr_staging:qtbase@6.10.2.rcr.0`)
- **Why we carry it:** Brand-new module authored in RCR; subsequently merged into BCR as libsm@1.2.5 (PR #11819), but qtbase still pins 1.2.5.rcr.0.
- **RCR changes:** Initial Bazel overlay (BUILD.bazel, libsm_config_checks.bzl) building libsm with rules_cc_autoconf.
- **Upstream status:** Merged in BCR PR #11819 (https://github.com/bazelbuild/bazel-central-registry/pull/11819) as 1.2.5 (improved with :config via implementation_deps).

### `libxcb-cursor`

- **Staged version(s):** `0.1.5.rcr.0` | **Upstream BCR latest:** `0.1.5`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `0.1.5.rcr.0` (via `bcr_staging:qtbase@6.10.2.rcr.0`)
- **Why we carry it:** Brand-new module authored in RCR; subsequently merged into BCR as libxcb-cursor@0.1.5 (PR #11823), but qtbase still pins 0.1.5.rcr.0.
- **RCR changes:** Initial Bazel overlay (BUILD.bazel, MODULE.bazel) for libxcb-cursor.
- **Upstream status:** Merged in BCR PR #11823 (https://github.com/bazelbuild/bazel-central-registry/pull/11823) as 0.1.5 (enhanced with rules_cc_autoconf endian checks).

### `libxcb-image`

- **Staged version(s):** `0.4.1.rcr.0` | **Upstream BCR latest:** `0.4.1`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `0.4.1.rcr.0` (via `bcr_staging:libxcb-cursor@0.1.5.rcr.0`), `0.4.1.rcr.0` (via `bcr_staging:qtbase@6.10.2.rcr.0`)
- **Why we carry it:** Brand-new module authored in RCR; subsequently merged into BCR as libxcb-image@0.4.1 (PR #11822), but libxcb-cursor and qtbase still pin 0.4.1.rcr.0.
- **RCR changes:** Initial Bazel overlay (BUILD.bazel, MODULE.bazel) for libxcb-image.
- **Upstream status:** Merged in BCR PR #11822 (https://github.com/bazelbuild/bazel-central-registry/pull/11822) as 0.4.1 (improved with image_private_hdrs via implementation_deps).

### `libxcb-render-util`

- **Staged version(s):** `0.3.10.rcr.0` | **Upstream BCR latest:** `0.3.10`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `0.3.10.rcr.0` (via `bcr_staging:libxcb-cursor@0.1.5.rcr.0`), `0.3.10.rcr.0` (via `bcr_staging:qtbase@6.10.2.rcr.0`)
- **Why we carry it:** Brand-new module authored in RCR; subsequently merged into BCR as libxcb-render-util@0.3.10 (PR #11821), but libxcb-cursor and qtbase still pin 0.3.10.rcr.0.
- **RCR changes:** Initial Bazel overlay (BUILD.bazel, MODULE.bazel) for libxcb-render-util.
- **Upstream status:** Merged in BCR PR #11821 (https://github.com/bazelbuild/bazel-central-registry/pull/11821) as 0.3.10 (improved with renderutil_private_hdrs via implementation_deps).

### `libxcb-util`

- **Staged version(s):** `0.4.1.rcr.0` | **Upstream BCR latest:** `0.4.1`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `0.4.1.rcr.0` (via `bcr_staging:libxcb-image@0.4.1.rcr.0`), `0.4.1.rcr.0` (via `bcr_staging:qtbase@6.10.2.rcr.0`)
- **Why we carry it:** Brand-new module authored in RCR; subsequently merged into BCR as libxcb-util@0.4.1 (PR #11820), but libxcb-image and qtbase still pin 0.4.1.rcr.0.
- **RCR changes:** Initial Bazel overlay (BUILD.bazel, MODULE.bazel) for libxcb-util.
- **Upstream status:** Merged in BCR PR #11820 (https://github.com/bazelbuild/bazel-central-registry/pull/11820) as 0.4.1 (improved with xcb-util_private_hdrs via implementation_deps).

### `libxcb-wm`

- **Staged version(s):** `0.4.2.rcr.0` | **Upstream BCR latest:** `0.4.2`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `0.4.2.rcr.0` (via `bcr_staging:qtbase@6.10.2.rcr.0`)
- **Why we carry it:** Staged before libxcb-wm@0.4.2 was accepted into BCR; upstream BCR 0.4.2 (PR #11824) supersedes 0.4.2.rcr.0, but qtbase@6.10.2.rcr.0 still pins 0.4.2.rcr.0.
- **RCR changes:** Initial Bazel overlay (BUILD.bazel, MODULE.bazel) for xcb-icccm; upstream BCR 0.4.2 refined this with implementation_deps = [':icccm_private_hdrs'] and an :xcb-wm alias.
- **Upstream status:** Merged in BCR 0.4.2 via https://github.com/bazelbuild/bazel-central-registry/pull/11824 (2026-11-17).

### `mujoco`

- **Staged version(s):** `3.15.0.rcr.0` | **Upstream BCR latest:** `4.1.0`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `3.15.0.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** BCR 4.1.0 includes make_glfw_adapter_public.patch (backport of google-deepmind/mujoco#4089), which solves the private //simulate:glfw_adapter issue that 3.15.0.rcr.0 worked around; rosdistro still pins 3.15.0.rcr.0.
- **RCR changes:** Added ':glfw_adapter' to //simulate:lib deps in overlay/simulate/BUILD.bazel (workaround for ':glfw_adapter' having private visibility in 3.15.0) and bumped rules_cc.
- **Upstream status:** Resolved in BCR 4.1.0 via make_glfw_adapter_public.patch (backport of mujoco#4089); open BCR PR #12545 is for mujoco@4.2.0. Migration requires moving from 3.15.0 to 4.1.0+ and depending directly on //simulate:glfw_adapter.

### `paho.mqtt.c`

- **Staged version(s):** `1.3.14.rcr.0` | **Upstream BCR latest:** `1.3.16`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `1.3.14.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** No functional RCR fix exists vs upstream BCR 1.3.14 (and 1.3.16 is already in BCR with 1594.patch integrated upstream), but rosdistro@lyrical.2026-10-05.rcr.13 still pins 1.3.14.rcr.0.
- **RCR changes:** Only added unused cc_binary to load() in overlay/BUILD.bazel and bumped rules_cc to 0.2.26.rcr.0; 1594.patch is byte-identical to BCR 1.3.14.
- **Upstream status:** Upstream BCR already has 1.3.14 (identical functionally) and 1.3.16 (with 1594.patch upstreamed and OpenSSL/BoringSSL flag).

### `poco`

- **Staged version(s):** `1.14.2-20250528.bcr.1.rcr.0` | **Upstream BCR latest:** `1.14.2-20250528.bcr.2`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `1.14.2-20250528.bcr.1.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Upstream BCR 1.14.2-20250528.bcr.2 (PR #12025) fixes PocoFoundation's missing utf8proc, zlib, and librt symbols when dynamically linked, but rosdistro@lyrical.2026-10-05.rcr.13 still pins 1.14.2-20250528.bcr.1.rcr.0.
- **RCR changes:** Added POCO_UNBUNDLED with @utf8proc and @zlib deps in overlay/BUILD.bazel to fix missing symbols under dynamic linking.
- **Upstream status:** Merged in BCR 1.14.2-20250528.bcr.2 via https://github.com/bazelbuild/bazel-central-registry/pull/12025 (2026-11-23), which compiles bundled utf8proc.c and adds @zlib and -lrt.

### `rules_perl`

- **Staged version(s):** `1.1.2.rcr.0` | **Upstream BCR latest:** `2.2.0`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `1.1.2.rcr.0` (via `bcr_staging:openssl@3.5.8.bcr.0.rcr.0`), `1.1.2.rcr.0` (via `bcr_staging:openssl@4.0.1.bcr.0.rcr.0`), `1.1.2.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** BCR 2.2.0 natively provides and registers perl_aarch64_windows_msvc target & exec toolchains, superseding RCR's emulated x86_64-under-arm64 stopgap; openssl and rosdistro still pin 1.1.2.rcr.0.
- **RCR changes:** Added windows_arm64_emulated_x86_64.patch and registered perl_windows_arm64 toolchains in MODULE.bazel as a stopgap until native Windows arm64 perl support existed.
- **Upstream status:** Merged natively in BCR 2.2.0 (MODULE.bazel registers @rules_perl//perl:perl_aarch64_windows_msvc_toolchain and _exec).

### `suitesparse`

- **Staged version(s):** `7.10.1.rcr.0` | **Upstream BCR latest:** `7.12.3.bcr.1`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `7.10.1.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** BCR 7.12.3.bcr.1 already includes the OSRF-authored overlay with all RCR targets (prefixed_headers, amd, camd, colamd, ccolamd, btf, ldl, klu, cxsparse, cholmod, suitesparse), but rosdistro@lyrical.2026-10-05.rcr.13 still pins 7.10.1.rcr.0.
- **RCR changes:** Expanded overlay/BUILD.bazel to expose prefixed_headers and full SuiteSparse component libraries (AMD, CAMD, COLAMD, CCOLAMD, BTF, LDL, KLU, CXSparse, CHOLMOD, suitesparse umbrella) plus rules_license.
- **Upstream status:** Merged in BCR 7.12.3.bcr.1 (overlay/BUILD.bazel carries OSRF 2026 copyright and exposes all of these targets).

## [3] Work in progress (8)

An **open PR** exists in [`bazelbuild/bazel-central-registry`](https://github.com/bazelbuild/bazel-central-registry/pulls) addressing our module or fix.

| Module | Staged Version(s) | Upstream BCR Latest | `lyrical.2026-10-05.rcr.2` `.rcr.` Refs |
| --- | --- | --- | --- |
| [`curl`](#curl) | `8.22.0.bcr.1.rcr.0` | `8.23.0` | `8.22.0.bcr.3.rcr.0` |
| [`exprtk`](#exprtk) | `0.0.3.bcr.1.rcr.0` | `0.0.3.bcr.1` | `0.0.3.bcr.1.rcr.0` |
| [`geos`](#geos) | `3.15.0.rcr.0` | *(not in BCR)* | `3.15.0.rcr.0` |
| [`libserial`](#libserial) | `1.0.0.rcr.0` | *(not in BCR)* | `1.0.0.rcr.0` |
| [`muparser`](#muparser) | `2.3.5.rcr.0` | *(not in BCR)* | `2.3.5.rcr.0` |
| [`semver`](#semver) | `0.3.0.rcr.0` | *(not in BCR)* | `0.3.0.rcr.0` |
| [`svox-pico`](#svox-pico) | `1.0.0-20221014.rcr.0` | *(not in BCR)* | `1.0.0-20221014.rcr.0` |
| [`zlib`](#zlib) | `1.3.2.bcr.2.rcr.0` | `1.4` | `1.3.2.bcr.2.rcr.0` |

### `curl`

- **Staged version(s):** `8.22.0.bcr.1.rcr.0` | **Upstream BCR latest:** `8.23.0`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `8.22.0.bcr.3.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Staged to pin openssl@4.0.1.bcr.0.rcr.0 (8.22.0.bcr.1.rcr.0 on this branch) and carry clang/MinGW/hermetic-llvm compatibility fixes (8.22.0.bcr.3.rcr.0 in lyrical.2026-10-05.rcr.2).
- **RCR changes:** Changed bazel_dep(name='openssl') in MODULE.bazel from 4.0.1.bcr.0 to 4.0.1.bcr.0.rcr.0.
- **Upstream status:** Open BCR PR #11909 (https://github.com/bazelbuild/bazel-central-registry/pull/11909, 'curl: add support for clang / mingw on and test against hermetic-llvm' by @asymingt); upstream BCR latest is 8.23.0 (already on upstream openssl@4.0.3.bcr.1), while lyrical.2026-10-05.rcr.2 still references curl@8.22.0.bcr.3.rcr.0.

### `exprtk`

- **Staged version(s):** `0.0.3.bcr.1.rcr.0` | **Upstream BCR latest:** `0.0.3.bcr.1`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `0.0.3.bcr.1.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Fixes Bazel 9 compatibility by loading cc_test from @rules_cc//cc:defs.bzl; addressed by open BCR PR #12116.
- **RCR changes:** Changed load('@rules_cc//cc:defs.bzl', 'cc_library') to also load 'cc_test' in overlay/BUILD.bazel (plus bumped rules_cc).
- **Upstream status:** Open PR #12116 (https://github.com/bazelbuild/bazel-central-registry/pull/12116, exprtk@0.0.4-20250101-1e4a80b) adds the exact cc_test load fix.

### `geos`

- **Staged version(s):** `3.15.0.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `3.15.0.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Geometry Engine - Open Source (C/C++ spatial geometry library); exposed via @rosdistro//cc:geos for mapviz_plugins, swri_geometry_util, swri_image_util, and swri_route_util.
- **RCR changes:** From-scratch Bazel overlay (BUILD.bazel, MODULE.bazel) using bazel_skylib expand_template to generate version/C-API headers and cc_library targets for geos and geos_c.
- **Upstream status:** Open BCR PR #12428: Add geos@3.15.0 by @wep21 (https://github.com/bazelbuild/bazel-central-registry/pull/12428)

### `libserial`

- **Staged version(s):** `1.0.0.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `1.0.0.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** C++ POSIX serial port library; exposed via @rosdistro//cc:libserial for feetech_ros2_driver.
- **RCR changes:** From-scratch Bazel overlay (BUILD.bazel, MODULE.bazel) defining libserial cc_library, plus 2 patches (0001-add-missing-cstdint-include.patch, cxx20-invoke-result.patch) for GCC 13+ and C++20 std::invoke_result compatibility.
- **Upstream status:** Open BCR PR #12426: Add libserial@1.0.0 by @wep21 (https://github.com/bazelbuild/bazel-central-registry/pull/12426)

### `muparser`

- **Staged version(s):** `2.3.5.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `2.3.5.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Fast mathematical expression parser C++ library; exposed via @rosdistro//cc:muparser for parameter_expression.
- **RCR changes:** From-scratch Bazel overlay (BUILD.bazel, MODULE.bazel) building muparser as a cc_library.
- **Upstream status:** Open BCR PR #12425: Add muparser@2.3.5 by @wep21 (https://github.com/bazelbuild/bazel-central-registry/pull/12425)

### `semver`

- **Staged version(s):** `0.3.0.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `0.3.0.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Neargye's header-only C++17 Semantic Versioning library; exposed via @rosdistro//cc:semver for depthai.
- **RCR changes:** Minimal from-scratch Bazel overlay (BUILD.bazel, MODULE.bazel) exposing header-only cc_library.
- **Upstream status:** Open BCR PR #12424: Add semver@0.3.0 by @wep21 (https://github.com/bazelbuild/bazel-central-registry/pull/12424)

### `svox-pico`

- **Staged version(s):** `1.0.0-20221014.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `1.0.0-20221014.rcr.0` (via `bcr_staging:webots@2025.0.0.rcr.0`), `1.0.0-20221014.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** SVOX Pico lightweight text-to-speech (TTS) C library; required by bcr_staging:webots.
- **RCR changes:** From-scratch Bazel overlay (BUILD.bazel, MODULE.bazel) defining cc_library and voice data filegroup, plus 1 patch (cxx_headers.patch) renaming C++ keyword `this` parameters in public C headers to `that` for C++ compatibility.
- **Upstream status:** Open BCR PR #12427: Add svox-pico@0.0.0-20220603-422a3bb by @wep21 (https://github.com/bazelbuild/bazel-central-registry/pull/12427)

### `zlib`

- **Staged version(s):** `1.3.2.bcr.2.rcr.0` | **Upstream BCR latest:** `1.4`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `1.3.2.bcr.2.rcr.0` (via `bcr_staging:ffmpeg@7.1.1.bcr.beta.13.rcr.0`), `1.3.2.bcr.2.rcr.0` (via `bcr_staging:graphicsmagick@1.3.49.rcr.0`), `1.3.2.bcr.2.rcr.0` (via `bcr_staging:gstreamer@1.24.10.rcr.0`), `1.3.2.bcr.2.rcr.0` (via `bcr_staging:gz-gui@10.0.0.rcr.0`), `1.3.2.bcr.2.rcr.0` (via `bcr_staging:gz-sim@10.5.0.rcr.0`), ... (+5 more)
- **Why we carry it:** Adds zlib_shared (cc_shared_library) target; not in BCR 1.4, and open BCR PR #11196 explicitly adds cc_shared_library for zlib.
- **RCR changes:** Added zlib_shared cc_shared_library in overlay/zlib-1.3.2/BUILD.bazel and alias(name = 'zlib_shared') in overlay/BUILD.bazel, plus rules_cc bump.
- **Upstream status:** Open BCR PR #11196: https://github.com/bazelbuild/bazel-central-registry/pull/11196 ('feat: add cc_shared_library target for zlib', opened 2026-10-19 by asymingt). Not yet in BCR 1.4.

## [4] Backlogged (125)

We have **not yet started** upstreaming these modules or fixes to the BCR (no merged fix and no open PR addressing RCR's changes).

| Module | Staged Version(s) | Upstream BCR Latest | `lyrical.2026-10-05.rcr.2` `.rcr.` Refs |
| --- | --- | --- | --- |
| [`avahi`](#avahi) | `0.8.rcr.0` | *(not in BCR)* | `0.8.rcr.0` |
| [`babeltrace`](#babeltrace) | `1.5.11.rcr.0` | *(not in BCR)* | `1.5.11.rcr.0` |
| [`bluez`](#bluez) | `5.79.rcr.0` | *(not in BCR)* | `5.79.rcr.0` |
| [`ceres-solver`](#ceres-solver) | `2.2.0.rcr.0` | `2.2.0` | `2.2.0.rcr.0` |
| [`cpp-httplib`](#cpp-httplib) | `0.50.1.rcr.0` | `0.67.0` | `0.50.1.rcr.0` |
| [`cppcheck`](#cppcheck) | `2.20.0.rcr.0` | `2.20.0` | `2.20.0.rcr.0` |
| [`cutlass`](#cutlass) | `4.6.1.rcr.0` | `4.2.1` | `4.6.1.rcr.0` |
| [`cwiid`](#cwiid) | `0.6.00.rcr.0` | *(not in BCR)* | `0.6.00.rcr.0` |
| [`draco`](#draco) | `1.5.7.rcr.0` | *(not in BCR)* | `1.5.7.rcr.0` |
| [`fastdds`](#fastdds) | `3.4.2.bcr.1.rcr.0` | `3.4.2.bcr.1` | `3.4.2.bcr.1.rcr.1` |
| [`fbgemm`](#fbgemm) | `0.0.0-20260514-bf6dce3.rcr.0` | *(not in BCR)* | `0.0.0-20260514-bf6dce3.rcr.0` |
| [`fmt`](#fmt) | `12.2.0.bcr.1.rcr.0` | `12.2.1` | `12.2.0.bcr.1.rcr.0` |
| [`fp16`](#fp16) | `0.0.0-20210320-0a92994.rcr.0` | `0.0.0-20210320-0a92994` | `0.0.0-20210320-0a92994.rcr.0` |
| [`freetype`](#freetype) | `2.14.1.bcr.1.rcr.0` | `2.15.0` | `2.14.1.bcr.1.rcr.0` |
| [`g2o`](#g2o) | `d3d1b11.rcr.0` | *(not in BCR)* | `d3d1b11.rcr.0` |
| [`glfw`](#glfw) | `3.4.0.bcr.3.rcr.0` | `3.5.1` | `3.4.0.bcr.3.rcr.0` |
| [`gloo`](#gloo) | `0.0.0-20260610-74cc005.rcr.0` | *(not in BCR)* | `0.0.0-20260610-74cc005.rcr.0` |
| [`glslang`](#glslang) | `16.6.0.rcr.0` | `16.2.0` | `16.6.0.rcr.0` |
| [`glu`](#glu) | `9.0.3.rcr.0` | `9.0.3` | `9.0.3.rcr.0` |
| [`gpsd`](#gpsd) | `3.25.rcr.0` | *(not in BCR)* | `3.25.rcr.0` |
| [`graphicsmagick`](#graphicsmagick) | `1.3.49.rcr.0` | *(not in BCR)* | `1.3.49.rcr.0` |
| [`gstreamer`](#gstreamer) | `1.24.10.rcr.0` | *(not in BCR)* | `1.24.10.rcr.0` |
| [`gz-common`](#gz-common) | `7.4.0.rcr.0` | `8.0.0-pre1` | `7.4.0.rcr.1` |
| [`gz-gui`](#gz-gui) | `10.0.0.rcr.0` | *(not in BCR)* | `10.0.0.rcr.0`, `10.0.0.rcr.1` |
| [`gz-rendering`](#gz-rendering) | `10.0.2.rcr.0` | `11.0.0-pre1` | `10.0.2.rcr.1` |
| [`gz-sim`](#gz-sim) | `10.5.0.rcr.0` | `10.7.0` | `10.5.0.rcr.0`, `10.5.0.rcr.1` |
| [`gz-tools`](#gz-tools) | `2.0.3.rcr.0`, `2.0.3.rcr.1` | *(not in BCR)* | `2.0.3.rcr.1` |
| [`hip-stub`](#hip-stub) | `7.14.1.rcr.0` | *(not in BCR)* | `7.14.1.rcr.0` |
| [`imgui`](#imgui) | `1.79`, `1.91.8`, `1.91.8.bcr.1`, `1.92.2`, `1.92.6-docking`, `1.92.6-docking.bcr.1`, `1.79.rcr.0` | `1.92.6-docking.bcr.3` | `1.79.rcr.0` |
| [`ittapi`](#ittapi) | `3.26.3.rcr.0` | *(not in BCR)* | `3.26.3.rcr.0` |
| [`kineto`](#kineto) | `0.0.0-20260805-15f4784.rcr.0` | *(not in BCR)* | `0.0.0-20260805-15f4784.rcr.0` |
| [`lely-core`](#lely-core) | `2.3.5.rcr.0` | *(not in BCR)* | `2.3.5.rcr.0` |
| [`level-zero`](#level-zero) | `1.35.0.rcr.0` | *(not in BCR)* | `1.35.0.rcr.0` |
| [`libcaer`](#libcaer) | `3.3.15.rcr.0` | *(not in BCR)* | `3.3.15.rcr.0` |
| [`libdc1394`](#libdc1394) | `2.2.7.rcr.0` | *(not in BCR)* | `2.2.7.rcr.0` |
| [`libfreenect`](#libfreenect) | `0.6.4.rcr.0` | *(not in BCR)* | `0.6.4.rcr.0` |
| [`libftdi`](#libftdi) | `1.5.rcr.0` | *(not in BCR)* | `1.5.rcr.0` |
| [`libiio`](#libiio) | `0.26.rcr.0` | *(not in BCR)* | `0.26.rcr.0` |
| [`libpng`](#libpng) | `1.6.58.bcr.1.rcr.0` | `1.6.59.bcr.1` | `1.6.58.bcr.1.rcr.0` |
| [`libspnav`](#libspnav) | `1.2.rcr.0` | *(not in BCR)* | `1.2.rcr.0` |
| [`libtins`](#libtins) | `4.5.rcr.0` | *(not in BCR)* | `4.5.rcr.0` |
| [`libtorch`](#libtorch) | `2.14.1.rcr.0`, `2.14.1.rcr.1`, `2.14.1.rcr.2` | *(not in BCR)* | `2.14.1.rcr.2` |
| [`libuuid`](#libuuid) | `2.41.2.bcr.0.rcr.0` | `2.42.4.bcr.1` | `2.41.2.bcr.0.rcr.0`, `2.41.2.bcr.0.rcr.1` |
| [`libuvc`](#libuvc) | `0.0.7.rcr.0` | *(not in BCR)* | `0.0.7.rcr.0` |
| [`libxcb`](#libxcb) | `1.17.0.bcr.3.rcr.0` | `1.17.0.bcr.4` | None |
| [`llvm`](#llvm) | `0.8.25.rcr.0` | `0.8.28` | `0.8.25.rcr.0` |
| [`lttng-tools`](#lttng-tools) | `2.14.0.rcr.0` | *(not in BCR)* | `2.14.0.rcr.0` |
| [`lttng-ust`](#lttng-ust) | `2.14.0.rcr.0`, `2.14.0.rcr.1` | `2.14.0` | `2.14.0.rcr.1` |
| [`mimick`](#mimick) | `0.9.0.rcr.1` | `0.9.0.bcr.0` | `0.9.0.rcr.2` |
| [`ogre`](#ogre) | `1.12.10`, `1.12.10.rcr.0`, `1.12.10.rcr.1` | *(not in BCR)* | `1.12.10.rcr.3` |
| [`ogre-next`](#ogre-next) | `2.3.3.bcr.6.rcr.0` | `2.3.3.bcr.8` | `2.3.3.bcr.6.rcr.0`, `2.3.3.bcr.6.rcr.1` |
| [`ois`](#ois) | `1.5.1.rcr.0` | *(not in BCR)* | `1.5.1.rcr.0` |
| [`openal-soft`](#openal-soft) | `1.23.1.rcr.0` | *(not in BCR)* | `1.23.1.rcr.0` |
| [`opencl-headers`](#opencl-headers) | `2025.07.22.rcr.0` | *(not in BCR)* | `2025.07.22.rcr.0` |
| [`opencv`](#opencv) | `4.13.0.bcr.6.rcr.0` | `5.1.0.bcr.3` | `4.13.0.bcr.6.rcr.0`, `4.13.0.bcr.6.rcr.1` |
| [`opencv_contrib`](#opencv_contrib) | `4.13.0.rcr.0` | *(not in BCR)* | `4.13.0.rcr.0` |
| [`openni2`](#openni2) | `2.2.0.rcr.0` | *(not in BCR)* | `2.2.0.rcr.0` |
| [`openssl`](#openssl) | `3.5.8.bcr.0.rcr.0`, `4.0.1.bcr.0.rcr.0` | `4.1.1.bcr.2` | `3.5.8.bcr.0.rcr.0`, `4.0.1.bcr.0.rcr.0` |
| [`openvdb`](#openvdb) | `11.0.0.bcr.1.rcr.0` | `11.0.0.bcr.1` | `11.0.0.bcr.1.rcr.0` |
| [`pcl`](#pcl) | `1.15.1.bcr.3.rcr.0` | `1.15.1.bcr.4` | `1.15.1.bcr.3.rcr.1` |
| [`phidget22`](#phidget22) | `1.19.20240304.rcr.0` | *(not in BCR)* | `1.19.20240304.rcr.0` |
| [`popt`](#popt) | `1.19.rcr.0` | `1.19` | `1.19.rcr.0` |
| [`pybind11_json`](#pybind11_json) | `0.2.15.rcr.0` | *(not in BCR)* | `0.2.15.rcr.0` |
| [`qpmad`](#qpmad) | `1.0.2.rcr.0` | *(not in BCR)* | `1.0.2.rcr.0` |
| [`qt`](#qt) | `6.10.2.rcr.0` | *(not in BCR)* | `6.10.2.rcr.0` |
| [`qt3d`](#qt3d) | `6.10.2.rcr.0` | *(not in BCR)* | `6.10.2.rcr.0` |
| [`qt5compat`](#qt5compat) | `6.10.2.rcr.0` | *(not in BCR)* | `6.10.2.rcr.0` |
| [`qtbase`](#qtbase) | `6.10.2.rcr.0` | *(not in BCR)* | `6.10.2.rcr.0`, `6.10.2.rcr.1` |
| [`qtcharts`](#qtcharts) | `6.10.2.rcr.0` | *(not in BCR)* | `6.10.2.rcr.0` |
| [`qtcoap`](#qtcoap) | `6.10.2.rcr.0` | *(not in BCR)* | None |
| [`qtconnectivity`](#qtconnectivity) | `6.10.2.rcr.0` | *(not in BCR)* | `6.10.2.rcr.0` |
| [`qtdatavis3d`](#qtdatavis3d) | `6.10.2.rcr.0` | *(not in BCR)* | `6.10.2.rcr.0` |
| [`qtdeclarative`](#qtdeclarative) | `6.10.2.rcr.0` | *(not in BCR)* | `6.10.2.rcr.0` |
| [`qtgraphs`](#qtgraphs) | `6.10.2.rcr.0` | *(not in BCR)* | `6.10.2.rcr.0` |
| [`qtgrpc`](#qtgrpc) | `6.10.2.rcr.0` | *(not in BCR)* | `6.10.2.rcr.0` |
| [`qthttpserver`](#qthttpserver) | `6.10.2.rcr.0` | *(not in BCR)* | `6.10.2.rcr.0` |
| [`qtimageformats`](#qtimageformats) | `6.10.2.rcr.0` | *(not in BCR)* | `6.10.2.rcr.0` |
| [`qtlanguageserver`](#qtlanguageserver) | `6.10.2.rcr.0` | *(not in BCR)* | `6.10.2.rcr.0` |
| [`qtlocation`](#qtlocation) | `6.10.2.rcr.0` | *(not in BCR)* | `6.10.2.rcr.0` |
| [`qtlottie`](#qtlottie) | `6.10.2.rcr.0` | *(not in BCR)* | `6.10.2.rcr.0` |
| [`qtmqtt`](#qtmqtt) | `6.10.2.rcr.0` | *(not in BCR)* | None |
| [`qtmultimedia`](#qtmultimedia) | `6.10.2.rcr.0` | *(not in BCR)* | `6.10.2.rcr.0`, `6.10.2.rcr.1` |
| [`qtnetworkauth`](#qtnetworkauth) | `6.10.2.rcr.0` | *(not in BCR)* | `6.10.2.rcr.0` |
| [`qtopcua`](#qtopcua) | `6.10.2.rcr.0` | *(not in BCR)* | None |
| [`qtpositioning`](#qtpositioning) | `6.10.2.rcr.0` | *(not in BCR)* | `6.10.2.rcr.0` |
| [`qtquick3d`](#qtquick3d) | `6.10.2.rcr.0` | *(not in BCR)* | `6.10.2.rcr.0` |
| [`qtquick3dphysics`](#qtquick3dphysics) | `6.10.2.rcr.0` | *(not in BCR)* | `6.10.2.rcr.0` |
| [`qtquicktimeline`](#qtquicktimeline) | `6.10.2.rcr.0` | *(not in BCR)* | `6.10.2.rcr.0` |
| [`qtremoteobjects`](#qtremoteobjects) | `6.10.2.rcr.0` | *(not in BCR)* | `6.10.2.rcr.0` |
| [`qtscxml`](#qtscxml) | `6.10.2.rcr.0` | *(not in BCR)* | `6.10.2.rcr.0` |
| [`qtsensors`](#qtsensors) | `6.10.2.rcr.0` | *(not in BCR)* | `6.10.2.rcr.0` |
| [`qtserialbus`](#qtserialbus) | `6.10.2.rcr.0` | *(not in BCR)* | `6.10.2.rcr.0` |
| [`qtserialport`](#qtserialport) | `6.10.2.rcr.0` | *(not in BCR)* | `6.10.2.rcr.0` |
| [`qtshadertools`](#qtshadertools) | `6.10.2.rcr.0` | *(not in BCR)* | `6.10.2.rcr.0` |
| [`qtspeech`](#qtspeech) | `6.10.2.rcr.0` | *(not in BCR)* | `6.10.2.rcr.0` |
| [`qtsvg`](#qtsvg) | `6.10.2.rcr.0` | *(not in BCR)* | `6.10.2.rcr.0` |
| [`qttools`](#qttools) | `6.10.2.rcr.0` | *(not in BCR)* | `6.10.2.rcr.0` |
| [`qttranslations`](#qttranslations) | `6.10.2.rcr.0` | *(not in BCR)* | `6.10.2.rcr.0` |
| [`qtvirtualkeyboard`](#qtvirtualkeyboard) | `6.10.2.rcr.0` | *(not in BCR)* | `6.10.2.rcr.0` |
| [`qtwayland`](#qtwayland) | `6.10.2.rcr.0` | *(not in BCR)* | `6.10.2.rcr.0` |
| [`qtwebchannel`](#qtwebchannel) | `6.10.2.rcr.0` | *(not in BCR)* | `6.10.2.rcr.0` |
| [`qtwebsockets`](#qtwebsockets) | `6.10.2.rcr.0` | *(not in BCR)* | `6.10.2.rcr.0` |
| [`qtwebview`](#qtwebview) | `6.10.2.rcr.0` | *(not in BCR)* | `6.10.2.rcr.0` |
| [`rocm-device-libs`](#rocm-device-libs) | `7.14.1.rcr.0` | *(not in BCR)* | `7.14.1.rcr.0` |
| [`rocm-libraries-stub`](#rocm-libraries-stub) | `7.14.1.rcr.0` | *(not in BCR)* | `7.14.1.rcr.0` |
| [`rpm`](#rpm) | `0.0.0-20260917-1ab7b61.rcr.0` | *(not in BCR)* | None |
| [`rules_cc`](#rules_cc) | `0.2.26.rcr.0`, `0.2.29.rcr.0` | `0.2.31` | `0.2.26.rcr.0` |
| [`rules_cc_autoconf`](#rules_cc_autoconf) | `0.27.0.rcr.0` | `0.40.0` | `0.27.0.rcr.0` |
| [`rules_cuda`](#rules_cuda) | `0.3.0.rcr.0` | `0.4.0` | `0.3.0.rcr.0` |
| [`sdformat`](#sdformat) | `16.1.0.rcr.0` | `17.0.0-pre2` | `16.1.0.rcr.1` |
| [`sleef`](#sleef) | `3.8.0.rcr.0` | *(not in BCR)* | `3.8.0.rcr.0` |
| [`sycl-stub`](#sycl-stub) | `7.2.0.rcr.0` | *(not in BCR)* | `7.2.0.rcr.0` |
| [`systemd`](#systemd) | `260.1.bcr.2.rcr.0` | `260.1.bcr.2` | `260.1.bcr.2.rcr.0` |
| [`tinyxml`](#tinyxml) | `2.6.2.bcr.1.rcr.0` | `2.6.2.bcr.1` | `2.6.2.bcr.1.rcr.0` |
| [`uncrustify`](#uncrustify) | `0.82.0.rcr.0` | `0.82.0` | `0.82.0.rcr.0` |
| [`volk`](#volk) | `1.4.341.0.rcr.0` | *(not in BCR)* | `1.4.341.0.rcr.0` |
| [`vtk`](#vtk) | `9.3.1.rcr.0` | *(not in BCR)* | `9.3.1.rcr.1` |
| [`vulkan-memory-allocator`](#vulkan-memory-allocator) | `3.3.0.rcr.0` | *(not in BCR)* | `3.3.0.rcr.0` |
| [`webots`](#webots) | `2025.0.0.rcr.0` | *(not in BCR)* | `2025.0.0.rcr.0` |
| [`websocketpp`](#websocketpp) | `0.8.2.bcr.1.rcr.0` | `0.8.2.bcr.6` | `0.8.2.bcr.1.rcr.0` |
| [`wxwidgets`](#wxwidgets) | `3.3.4.rcr.0` | *(not in BCR)* | `3.3.4.rcr.0` |
| [`xkbcommon-x11`](#xkbcommon-x11) | `1.9.2.rcr.0` | *(not in BCR)* | `1.9.2.rcr.0` |
| [`xlink`](#xlink) | `0.5.0.rcr.0` | *(not in BCR)* | `0.5.0.rcr.0` |
| [`zbar`](#zbar) | `0.23.93.rcr.0` | *(not in BCR)* | `0.23.93.rcr.0` |
| [`zenoh-c`](#zenoh-c) | `1.8.0.bcr.1.rcr.0` | `1.10.1.bcr.2` | `1.8.0.bcr.1.rcr.1` |

### `avahi`

- **Staged version(s):** `0.8.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `0.8.rcr.0` (via `bcr_staging:libiio@0.26.rcr.0`), `0.8.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** mDNS/DNS-SD zero-configuration networking library; exposed via @rosdistro//cc:avahi for ardrone_sdk and used by bcr_staging:libiio for network device discovery.
- **RCR changes:** From-scratch Bazel overlay (BUILD.bazel, MODULE.bazel, static config.h) building avahi-common and avahi-client cc_library targets against @dbus.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `babeltrace`

- **Staged version(s):** `1.5.11.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `1.5.11.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** CTF (Common Trace Format) trace reading/conversion library and Python bindings; exposed via @rosdistro//python:babeltrace for ROS 2 tracing analysis (tracetools_read).
- **RCR changes:** From-scratch Bazel overlay (BUILD.bazel, static include/babeltrace_config.h) with cc_library, cc_shared_library, SWIG genrule for Python bindings, and py_library.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `bluez`

- **Staged version(s):** `5.79.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `5.79.rcr.0` (via `bcr_staging:cwiid@0.6.00.rcr.0`), `5.79.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Official Linux Bluetooth protocol stack (libbluetooth); exposed via @rosdistro//cc:bluez for robotraconteur and wiimote, and used by bcr_staging:cwiid.
- **RCR changes:** From-scratch Bazel overlay (BUILD.bazel, MODULE.bazel) compiling libbluetooth C sources as a cc_library.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `ceres-solver`

- **Staged version(s):** `2.2.0.rcr.0` | **Upstream BCR latest:** `2.2.0`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `2.2.0.rcr.0` (via `bcr_staging:opencv_contrib@4.13.0.rcr.0`), `2.2.0.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Adds Bazel 9 compatibility patch (loading cc_binary/cc_library/cc_test from @rules_cc//cc:defs.bzl); not in BCR 2.2.0 and no open BCR PR.
- **RCR changes:** Added bazel_dep(name='rules_cc') and patches/bazel9_rules_cc.patch to load cc rules in BUILD and bazel/ceres.bzl.
- **Upstream status:** Not merged in BCR (latest is 2.2.0 without bazel9_rules_cc.patch); no open PR.

### `cpp-httplib`

- **Staged version(s):** `0.50.1.rcr.0` | **Upstream BCR latest:** `0.67.0`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `0.50.1.rcr.0` (via `bcr_staging:libtorch@2.14.1.rcr.2`), `0.50.1.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Staged 0.50.1.rcr.0 without OpenSSL/zlib deps for PyTorch c10d plain-HTTP Unix socket control plane; BCR 0.67.0 hard-enables BoringSSL and zlib with no flag to disable them.
- **RCR changes:** Header-only overlay/BUILD.bazel without CPPHTTPLIB_OPENSSL_SUPPORT/CPPHTTPLIB_ZLIB_SUPPORT or @boringssl/@zlib deps, plus Windows -lws2_32 linkopt and rules_license.
- **Upstream status:** Not merged in BCR (BCR latest 0.67.0 unconditionally depends on @boringssl and @zlib); no open PR.

### `cppcheck`

- **Staged version(s):** `2.20.0.rcr.0` | **Upstream BCR latest:** `2.20.0`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `2.20.0.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Adds bin/cppcheck, bin_cfg genrule, and dist filegroup so cppcheck finds cfg/*.cfg next to /proc/self/exe (FILESDIR='.'); not in BCR 2.20.0.
- **RCR changes:** Appended bin/cppcheck cc_binary, bin_cfg genrule, and dist filegroup to overlay/BUILD.bazel.
- **Upstream status:** Not merged in BCR (2.20.0 from PR #8360 lacks bin/cppcheck and dist targets); no open PR.

### `cutlass`

- **Staged version(s):** `4.6.1.rcr.0` | **Upstream BCR latest:** `4.2.1`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `4.6.1.rcr.0` (via `bcr_staging:libtorch@2.14.1.rcr.2`), `4.6.1.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Newer upstream version 4.6.1 needed by libtorch@2.14.1.rcr.2 (BCR latest is 4.2.1), with overlay/BUILD.bazel exposing tools/util/include headers.
- **RCR changes:** Bumped to upstream 4.6.1 with overlay/BUILD.bazel (including tools/util/include headers and rules_license) instead of BCR 4.2.1's patch-based BUILD.
- **Upstream status:** Not merged in BCR (latest is 4.2.1); no open PR.

### `cwiid`

- **Staged version(s):** `0.6.00.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `0.6.00.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Nintendo Wiimote Bluetooth interface library; exposed via @rosdistro//cc:cwiid for the ROS wiimote driver package.
- **RCR changes:** From-scratch Bazel overlay (BUILD.bazel, MODULE.bazel) compiling libcwiid as a cc_library depending on @bluez.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `draco`

- **Staged version(s):** `1.5.7.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `1.5.7.rcr.0` (via `bcr_staging:gz-gui@10.0.0.rcr.0`), `1.5.7.rcr.0` (via `bcr_staging:gz-sim@10.5.0.rcr.0`), `1.5.7.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Google's 3D geometric mesh and point-cloud compression library; exposed via @rosdistro//cc:draco for draco_point_cloud_transport and used by gz-gui and gz-sim.
- **RCR changes:** From-scratch Bazel overlay (BUILD.bazel, MODULE.bazel) with genrule-generated config/version headers, cc_library, and encoder/decoder cc_binary tools.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `fastdds`

- **Staged version(s):** `3.4.2.bcr.1.rcr.0` | **Upstream BCR latest:** `3.4.2.bcr.1`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `3.4.2.bcr.1.rcr.1` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Carries 5 runtime/build patches (OpenSSL 4 const X509_NAME, TypeLookup deadlocks, macOS thread priority, TEST_TMPDIR) plus USE_THIRDPARTY_SHARED_MUTEX=1; none are in BCR 3.4.2.bcr.1 and no open PR exists.
- **RCR changes:** Added 5 patches (openssl4_const_x509_name, typelookup_reply_listener_deadlock, typelookup_request_listener_deadlock, osx_default_thread_priority, shared_dir_test_tmpdir) and USE_THIRDPARTY_SHARED_MUTEX=1 define.
- **Upstream status:** Not merged in BCR (latest is 3.4.2.bcr.1 with no patches); no open PR.

### `fbgemm`

- **Staged version(s):** `0.0.0-20260514-bf6dce3.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `0.0.0-20260514-bf6dce3.rcr.0` (via `bcr_staging:libtorch@2.14.1.rcr.2`), `0.0.0-20260514-bf6dce3.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Meta's low-precision matrix multiplication library for server inference; required by bcr_staging:libtorch (exposed via @rosdistro//cc:torch for libtorch_vendor and torch_conversions).
- **RCR changes:** From-scratch Bazel overlay (BUILD.bazel, MODULE.bazel) with x86/AVX2/AVX512 config_settings and cc_library targets (deps: asmjit, cpuinfo), plus 1 patch (mingw_aligned_alloc.patch) keying _aligned_malloc/_aligned_free on _WIN32.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `fmt`

- **Staged version(s):** `12.2.0.bcr.1.rcr.0` | **Upstream BCR latest:** `12.2.1`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `12.2.0.bcr.1.rcr.0` (via `bcr_staging:gz-gui@10.0.0.rcr.0`), `12.2.0.bcr.1.rcr.0` (via `bcr_staging:gz-sim@10.5.0.rcr.0`), `12.2.0.bcr.1.rcr.0` (via `bcr_staging:kineto@0.0.0-20260805-15f4784.rcr.0`), `12.2.0.bcr.1.rcr.0` (via `bcr_staging:libtorch@2.14.1.rcr.2`), `12.2.0.bcr.1.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Adds FMT_DEPRECATED_HEAVY_CORE define (for ROS packages including <fmt/core.h>) and LINKABLE_MORE_THAN_ONCE tag; not in BCR 12.2.1 and open PR #12311 only drops rules_license.
- **RCR changes:** Added defines=['FMT_DEPRECATED_HEAVY_CORE'] and tags=['LINKABLE_MORE_THAN_ONCE'] in overlay/BUILD.bazel.
- **Upstream status:** Not merged in BCR (latest 12.2.1 has neither); open PR #12311 only removes rules_license.

### `fp16`

- **Staged version(s):** `0.0.0-20210320-0a92994.rcr.0` | **Upstream BCR latest:** `0.0.0-20210320-0a92994`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `0.0.0-20210320-0a92994.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Replaces BCR's patch-based BUILD.bazel (native cc_library without load, incompatible with Bazel 9) with overlay/BUILD.bazel loading @rules_cc//cc:defs.bzl and rules_license; no merged fix or open PR in BCR.
- **RCR changes:** Converted patches/add_build_file.patch to overlay/BUILD.bazel with load('@rules_cc//cc:defs.bzl', 'cc_library') and rules_license.
- **Upstream status:** Not merged in BCR (0.0.0-20210320-0a92994 still uses native cc_library); no open PR.

### `freetype`

- **Staged version(s):** `2.14.1.bcr.1.rcr.0` | **Upstream BCR latest:** `2.15.0`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `2.14.1.bcr.1.rcr.0` (via `bcr_staging:ffmpeg@7.1.1.bcr.beta.13.rcr.0`), `2.14.1.bcr.1.rcr.0` (via `bcr_staging:gz-gui@10.0.0.rcr.0`), `2.14.1.bcr.1.rcr.0` (via `bcr_staging:gz-sim@10.5.0.rcr.0`), `2.14.1.bcr.1.rcr.0` (via `bcr_staging:ogre-next@2.3.3.bcr.6.rcr.0`), `2.14.1.bcr.1.rcr.0` (via `bcr_staging:qtbase@6.10.2.rcr.0`), ... (+2 more)
- **Why we carry it:** Adds tags=['LINKABLE_MORE_THAN_ONCE'] (plus .rcr.0 dep pins); upstream BCR 2.15.0 does not have LINKABLE_MORE_THAN_ONCE and no open PR exists.
- **RCR changes:** Added tags=['LINKABLE_MORE_THAN_ONCE'] to :freetype in overlay/BUILD.bazel and bumped libpng/rules_cc to .rcr.0.
- **Upstream status:** Not merged in BCR (latest 2.15.0 lacks LINKABLE_MORE_THAN_ONCE); no open PR.

### `g2o`

- **Staged version(s):** `d3d1b11.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `d3d1b11.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** General Graph Optimization C++ framework for SLAM/bundle adjustment; staged in @rosdistro//cc:g2o for ROS SLAM packages (e.g. libg2o / rtabmap / graph-SLAM consumers).
- **RCR changes:** From-scratch Bazel overlay (BUILD.bazel, MODULE.bazel, static g2o/config.h) defining modular g2o cc_library targets depending on @eigen.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `glfw`

- **Staged version(s):** `3.4.0.bcr.3.rcr.0` | **Upstream BCR latest:** `3.5.1`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `3.4.0.bcr.3.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Adds patches/prefer_loaded_xkbcommon.patch to avoid Wayland symbol interposition crashes when xkbcommon is already linked; not in BCR 3.5.1 and no open PR exists.
- **RCR changes:** Added patches/prefer_loaded_xkbcommon.patch modifying src/wl_init.c to prefer already-loaded xkbcommon via dlopen(NULL).
- **Upstream status:** Not merged in BCR (latest 3.5.1 has no patches); no open PR.

### `gloo`

- **Staged version(s):** `0.0.0-20260610-74cc005.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `0.0.0-20260610-74cc005.rcr.0` (via `bcr_staging:libtorch@2.14.1.rcr.2`), `0.0.0-20260610-74cc005.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Meta's collective communications library; required by bcr_staging:libtorch (exposed via @rosdistro//cc:torch for libtorch_vendor and torch_conversions).
- **RCR changes:** From-scratch Bazel overlay (BUILD.bazel, MODULE.bazel, gloo_config.bzl) using expand_template for gloo/config.h and cc_library targets (dep: libuv), plus 1 patch (libcxx_includes.patch) adding missing <exception> and <iterator> headers for libc++.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `glslang`

- **Staged version(s):** `16.6.0.rcr.0` | **Upstream BCR latest:** `16.2.0`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `16.6.0.rcr.0` (via `bcr_staging:libtorch@2.14.1.rcr.2`)
- **Why we carry it:** Newer upstream version 16.6.0 (BCR latest is 16.2.0) with custom glslc frontend and no spirv_tools dep for libtorch@2.14.1.rcr.2; no open PR in BCR.
- **RCR changes:** Packaged 16.6.0 with overlay/glslang.bzl, overlay/bazel/glslc.cpp frontend, and ENABLE_OPT=0 (no spirv_tools dep).
- **Upstream status:** Not merged in BCR (latest is 16.2.0); no open PR.

### `glu`

- **Staged version(s):** `9.0.3.rcr.0` | **Upstream BCR latest:** `9.0.3`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `9.0.3.rcr.0` (via `bcr_staging:webots@2025.0.0.rcr.0`), `9.0.3.rcr.0` (via `bcr_staging:wxwidgets@3.3.4.rcr.0`), `9.0.3.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Replaces system linkopts=['-lGL'] with hermetic @egl-registry and @opengl-registry header deps for sysroot-less toolchains; BCR 9.0.3 still uses -lGL and no open PR exists.
- **RCR changes:** Added bazel_deps on egl-registry and opengl-registry, removed linkopts=['-lGL'], added header deps in overlay/BUILD.bazel.
- **Upstream status:** Not merged in BCR (9.0.3 still uses linkopts=['-lGL']); no open PR.

### `gpsd`

- **Staged version(s):** `3.25.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `3.25.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** GPS daemon client library (libgps); exposed via @rosdistro//cc:gpsd for the ROS gpsd_client package.
- **RCR changes:** From-scratch Bazel overlay (BUILD.bazel, MODULE.bazel) with pre-generated headers/sources (gpsd_config.h, packet_names.h, ais_json.i, gps_maskdump.c) and cc_library targets.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `graphicsmagick`

- **Staged version(s):** `1.3.49.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `1.3.49.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Image processing library (Magick++/MagickCore); exposed via @rosdistro//cc:graphicsmagick for nav2_map_server, nav2_system_tests, and 5 easynav_* map manager packages.
- **RCR changes:** From-scratch Bazel overlay (BUILD.bazel, MODULE.bazel, static magick/magick_config.h, test wrapper scripts) with genrules, cc_library, and cc_binary targets (deps: libjpeg_turbo, libpng, libtiff, zlib).
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `gstreamer`

- **Staged version(s):** `1.24.10.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `1.24.10.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Multimedia pipeline framework (GStreamer core + base/good plugins); exposed via @rosdistro//cc:gstreamer for audio_capture, audio_play, gscam, and gstreamer_ros_babel_fish.
- **RCR changes:** Large from-scratch Bazel overlay (1223L BUILD.bazel + gstreamer.bzl, static config.h, gstinitstaticplugins.c, stub libintl.h) using bison/flex rules, expand_template, and static plugin registration (deps: glib, alsa_lib, libjpeg_turbo, libpng, zlib).
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `gz-common`

- **Staged version(s):** `7.4.0.rcr.0` | **Upstream BCR latest:** `8.0.0-pre1`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `7.4.0.rcr.1` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Adds patches/bazel_path_env.patch to honor GZ_BAZEL_PATH under TEST_SRCDIR when consumed as an external Bazel module; not in BCR 7.4.0 or 8.0.0-pre1 and no open PR exists.
- **RCR changes:** Added patches/bazel_path_env.patch to testing/src/BazelTestPaths.cc.
- **Upstream status:** Not merged in BCR or upstream gz-common8_8.0.0-pre1; no open PR.

### `gz-gui`

- **Staged version(s):** `10.0.0.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `10.0.0.rcr.0` (via `bcr_staging:gz-sim@10.5.0.rcr.0`), `10.0.0.rcr.0` (via `bcr_staging:gz-tools@2.0.3.rcr.1`), `10.0.0.rcr.1` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Gazebo GUI framework (Qt 6 + Ogre2 rendering widgets); used by bcr_staging:gz-sim and gz-tools, and exposed via @rosdistro//cc/gz:gz-gui_library for gz_gui_vendor and ros_gz_sim.
- **RCR changes:** From-scratch Bazel overlay (BUILD.bazel, MODULE.bazel, gui_plugins.bzl) with cc_library, cc_shared_library plugin builds, and Qt 6 MOC/RCC genrules, plus 1 patch (bazel_qt6.patch) for Bazel plugin discovery and Qt 6 compatibility.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `gz-rendering`

- **Staged version(s):** `10.0.2.rcr.0` | **Upstream BCR latest:** `11.0.0-pre1`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `10.0.2.rcr.1` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Adds 2 macOS Metal depth camera patches (depth clamp disable + uint4 Gaussian noise shader); not in BCR 10.1.0/11.0.0-pre1 and no open PR exists.
- **RCR changes:** Added patches/metal-depth-camera-no-depth-clamp.patch and patches/metal-gaussian-noise-depth-uint.patch.
- **Upstream status:** Not merged in BCR or upstream gz-rendering10_10.1.0; no open PR.

### `gz-sim`

- **Staged version(s):** `10.5.0.rcr.0` | **Upstream BCR latest:** `10.7.0`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `10.5.0.rcr.0` (via `bcr_staging:gz-tools@2.0.3.rcr.1`), `10.5.0.rcr.1` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Adds Qt6/gz-gui overlay BUILD.bazel and 4 patches (Linux EGL headless rendering, macOS sensors forceUpdate, runfiles root, GZ_SIM_INSTALL_PREFIX); none are in BCR 10.7.0 and no open PR exists.
- **RCR changes:** Added overlay/BUILD.bazel, overlay/bazel/{gz_sim_gui_plugins,gz_sim_system_libraries}.bzl, Qt6/gz-gui deps, and 4 source/BUILD patches.
- **Upstream status:** Not merged in BCR (latest 10.7.0 has only module_dot_bazel_version.patch); no open PR.

### `gz-tools`

- **Staged version(s):** `2.0.3.rcr.0`, `2.0.3.rcr.1` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `2.0.3.rcr.1` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Gazebo CLI (`gz`) command dispatcher and simulation launcher; exposed via @rosdistro//cc/gz:gz for ros_gz_sim.
- **RCR changes:** From-scratch Bazel overlay (BUILD.bazel, MODULE.bazel, cmdsim.rb, gz_launcher.sh, sim.yaml, sim_gui.config) wiring the Ruby-based gz CLI and sim subcommand hermetically.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `hip-stub`

- **Staged version(s):** `7.14.1.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `7.14.1.rcr.0` (via `bcr_staging:libtorch@2.14.1.rcr.2`), `7.14.1.rcr.0` (via `bcr_staging:rocm-libraries-stub@7.14.1.rcr.0`), `7.14.1.rcr.0` (via `bcr_staging:sycl-stub@7.2.0.rcr.0`)
- **Why we carry it:** ROCm HIP runtime/RTC header and dlopen shim layer (from ROCm/rocm-systems); required by bcr_staging:libtorch, rocm-libraries-stub, and sycl-stub to compile HIP/ROCm support hermetically without a host ROCm install.
- **RCR changes:** From-scratch Bazel overlay (BUILD.bazel, MODULE.bazel, bazel/hip_sdk.bzl, bazel/rocm_shim.bzl, bazel/gen_shim.py, amdhip64/hiprtc fallback C shims) generating dlopen stub libraries and HIP SDK toolchain glue.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `imgui`

- **Staged version(s):** `1.79`, `1.91.8`, `1.91.8.bcr.1`, `1.92.2`, `1.92.6-docking`, `1.92.6-docking.bcr.1`, `1.79.rcr.0` | **Upstream BCR latest:** `1.92.6-docking.bcr.3`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `1.79.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Packages legacy imgui@1.79.rcr.0 not present in BCR (BCR starts at 1.91.8, latest 1.92.6-docking.bcr.3; open PR #12101 is for 1.93.1-docking).
- **RCR changes:** Added 1.79.rcr.0 overlay/BUILD.bazel for legacy 1.79 API (also contains stale un-suffixed BCR version dirs in bcr_staging/modules/imgui/).
- **Upstream status:** Not in BCR (BCR only has >=1.91.8); open PR #12101 is for 1.93.1-docking, not 1.79.

### `ittapi`

- **Staged version(s):** `3.26.3.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `3.26.3.rcr.0` (via `bcr_staging:libtorch@2.14.1.rcr.2`), `3.26.3.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Intel Instrumentation and Tracing Technology (ITT) API; required by bcr_staging:libtorch (exposed via @rosdistro//cc:torch for libtorch_vendor and torch_conversions).
- **RCR changes:** From-scratch Bazel overlay (BUILD.bazel, MODULE.bazel) compiling libittnotify as a cc_library.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `kineto`

- **Staged version(s):** `0.0.0-20260805-15f4784.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `0.0.0-20260805-15f4784.rcr.0` (via `bcr_staging:libtorch@2.14.1.rcr.2`), `0.0.0-20260805-15f4784.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** PyTorch performance profiling library (libkineto); required by bcr_staging:libtorch (exposed via @rosdistro//cc:torch for libtorch_vendor and torch_conversions).
- **RCR changes:** From-scratch Bazel overlay (BUILD.bazel, MODULE.bazel) building libkineto cc_library (deps: fmt, rules_cuda), plus 1 patch (demangle_cstdlib.patch) adding missing <cstdlib> for libc++.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `lely-core`

- **Staged version(s):** `2.3.5.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `2.3.5.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Lely CANopen C/C++ libraries and DCF Python code-generation tools (dcfgen/dcf2dev); exposed via @rosdistro//cc:lely_* for ros2_canopen / lely_core_libraries.
- **RCR changes:** From-scratch Bazel overlay (BUILD.bazel, MODULE.bazel, config.h.in, lely_config_checks.bzl) using rules_cc_autoconf (autoconf/autoconf_hdr), cc_library, and py_library targets, plus 6 patches fixing C23/GCC14 compat, missing <exception> headers, libc++ timespec duration_cast, and removing deprecated pkg_resources in Python CLI tools.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `level-zero`

- **Staged version(s):** `1.35.0.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `1.35.0.rcr.0` (via `bcr_staging:libtorch@2.14.1.rcr.2`)
- **Why we carry it:** oneAPI Level Zero C/C++ headers/loader interface for Intel GPUs; required by bcr_staging:libtorch.
- **RCR changes:** From-scratch Bazel overlay (BUILD.bazel, MODULE.bazel) exposing Level Zero headers as a cc_library.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `libcaer`

- **Staged version(s):** `3.3.15.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `3.3.15.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Low-level C/C++ driver library for iniVation event-based (neuromorphic) cameras; exposed via @rosdistro//cc:libcaer for libcaer_vendor.
- **RCR changes:** From-scratch Bazel overlay (BUILD.bazel, MODULE.bazel, static include/libcaer/libcaer.h) with genrule and cc_library targeting @libusb.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `libdc1394`

- **Staged version(s):** `2.2.7.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `2.2.7.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** IEEE 1394 (FireWire) digital camera control library; exposed via @rosdistro//cc:libdc1394 for pangolin.
- **RCR changes:** From-scratch Bazel overlay (BUILD.bazel) using rules_cc_autoconf (autoconf/autoconf_hdr) and cc_library (dep: libusb), plus 2 patches (clang-vla-capture.patch, clang-vla-in-struct.patch) replacing GNU VLA-in-struct extensions with fixed-size arrays for Clang.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `libfreenect`

- **Staged version(s):** `0.6.4.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `0.6.4.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** OpenKinect driver library for Xbox Kinect v1 sensors; exposed via @rosdistro//cc:freenect for mrpt_hwdrivers.
- **RCR changes:** From-scratch Bazel overlay (BUILD.bazel, MODULE.bazel) building libfreenect cc_library targets depending on @libusb.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `libftdi`

- **Staged version(s):** `1.5.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `1.5.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** FTDI USB-to-serial/FIFO chip userspace library (libftdi1); exposed via @rosdistro//cc:libftdi for ROS hardware drivers (e.g. MRPT / FTDI serial devices).
- **RCR changes:** From-scratch Bazel overlay (BUILD.bazel, MODULE.bazel) using expand_template for ftdi_version_i.h and building libftdi1 cc_library against @libusb.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `libiio`

- **Staged version(s):** `0.26.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `0.26.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Analog Devices Industrial I/O (IIO) library; exposed via @rosdistro//cc:libiio for adi_iio and adi_imu.
- **RCR changes:** From-scratch Bazel overlay (BUILD.bazel, MODULE.bazel, static iio-config.h) with genrule and cc_library depending on @avahi, @libusb, and @libxml2.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `libpng`

- **Staged version(s):** `1.6.58.bcr.1.rcr.0` | **Upstream BCR latest:** `1.6.59.bcr.1`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `1.6.58.bcr.1.rcr.0` (via `bcr_staging:freetype@2.14.1.bcr.1.rcr.0`), `1.6.58.bcr.1.rcr.0` (via `bcr_staging:graphicsmagick@1.3.49.rcr.0`), `1.6.58.bcr.1.rcr.0` (via `bcr_staging:gstreamer@1.24.10.rcr.0`), `1.6.58.bcr.1.rcr.0` (via `bcr_staging:gz-gui@10.0.0.rcr.0`), `1.6.58.bcr.1.rcr.0` (via `bcr_staging:gz-sim@10.5.0.rcr.0`), ... (+4 more)
- **Why we carry it:** Adds tags=['LINKABLE_MORE_THAN_ONCE'] in overlay/BUILD.bazel (plus .rcr.0 dep pins); upstream BCR 1.6.59.bcr.1 does not have LINKABLE_MORE_THAN_ONCE and no open PR exists.
- **RCR changes:** Added tags=['LINKABLE_MORE_THAN_ONCE'] to :libpng in overlay/BUILD.bazel and bumped rules_cc/zlib to .rcr.0.
- **Upstream status:** Not merged in BCR (latest 1.6.59.bcr.1 lacks LINKABLE_MORE_THAN_ONCE); no open PR.

### `libspnav`

- **Staged version(s):** `1.2.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `1.2.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** 3Dconnexion SpaceNavigator 6-DOF input device client library; exposed via @rosdistro//cc:libspnav for the ROS spacenav package.
- **RCR changes:** From-scratch Bazel overlay (BUILD.bazel, MODULE.bazel) with genrule and cc_library depending on @libx11.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `libtins`

- **Staged version(s):** `4.5.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `4.5.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** High-level C++ network packet crafting and sniffing library; exposed via @rosdistro//cc:libtins for mola_input_ouster (Ouster LiDAR pcap parsing).
- **RCR changes:** From-scratch Bazel overlay (BUILD.bazel, MODULE.bazel) using cmake_configure_file to generate tins/config.h and building libtins cc_library against @libpcap.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `libtorch`

- **Staged version(s):** `2.14.1.rcr.0`, `2.14.1.rcr.1`, `2.14.1.rcr.2` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `2.14.1.rcr.2` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** PyTorch C++ core library (ATen, c10, TorchScript/JIT, optional CUDA/HIP/Vulkan/SYCL backends); exposed via @rosdistro//cc:torch for libtorch_vendor and torch_conversions.
- **RCR changes:** Extensive from-scratch Bazel overlay (2647L across BUILD.bazel, libtorch_codegen.bzl, libtorch_config.bzl, libtorch_hip.bzl, libtorch_sources.bzl, fatbin.lds, MinGW WinError.h, py_binary codegen tools, cc_shared_library, cuda_library) plus 3 patches (flatbuffers_25_12_19_mobile_bytecode.patch, glog_0_7_compat.patch, remove_placeholder_macros_h.patch).
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `libuuid`

- **Staged version(s):** `2.41.2.bcr.0.rcr.0` | **Upstream BCR latest:** `2.42.4.bcr.1`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `2.41.2.bcr.0.rcr.0` (via `bcr_staging:babeltrace@1.5.11.rcr.0`), `2.41.2.bcr.0.rcr.0` (via `bcr_staging:gz-gui@10.0.0.rcr.0`), `2.41.2.bcr.0.rcr.0` (via `bcr_staging:gz-sim@10.5.0.rcr.0`), `2.41.2.bcr.0.rcr.0` (via `bcr_staging:lttng-tools@2.14.0.rcr.0`), `2.41.2.bcr.0.rcr.1` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** On macOS, aliases :uuid to an empty :uuid_system target so util-linux uuid.h doesn't shadow Apple SDK <uuid/uuid.h> (uuid_string_t) in Objective-C++; BCR 2.42.4.bcr.1 still exports util-linux uuid.h on macOS and no open PR exists.
- **RCR changes:** Renamed :uuid to :uuid_bundled, added empty :uuid_system for macOS, and selected between them via :uuid alias in overlay/BUILD.bazel.
- **Upstream status:** Not merged in BCR (latest 2.42.4.bcr.1 still unconditionally exports util-linux uuid.h on macOS); no open PR.

### `libuvc`

- **Staged version(s):** `0.0.7.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `0.0.7.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Cross-platform USB Video Class (UVC) camera library; exposed via @rosdistro//cc:libuvc for pangolin.
- **RCR changes:** From-scratch Bazel overlay (BUILD.bazel) using expand_template for libuvc_config.h and building cc_library/cc_binary targets against @libusb and @libjpeg_turbo.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `libxcb`

- **Staged version(s):** `1.17.0.bcr.3.rcr.0` | **Upstream BCR latest:** `1.17.0.bcr.4`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** None
- **Why we carry it:** Adds patches/disjoint-extension-ids-across-libxcb-copies.patch to avoid extension cache ID aliasing when two libxcb copies share a connection; BCR 1.17.0.bcr.4 (PR #11902) only fixed private header leaking and has no patches (note: rcr_refs is empty in lyrical.2026-10-05.rcr.2).
- **RCR changes:** Added patches/disjoint-extension-ids-across-libxcb-copies.patch modifying src/xcb_ext.c.
- **Upstream status:** Not merged in BCR (1.17.0.bcr.4 has no patches); no open PR.

### `llvm`

- **Staged version(s):** `0.8.25.rcr.0` | **Upstream BCR latest:** `0.8.28`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `0.8.25.rcr.0` (via `bcr_staging:hip-stub@7.14.1.rcr.0`), `0.8.25.rcr.0` (via `bcr_staging:libtorch@2.14.1.rcr.2`), `0.8.25.rcr.0` (via `bcr_staging:rocm-device-libs@7.14.1.rcr.0`)
- **Why we carry it:** Carries 13 RCR patches (shared C++ runtime, LTO backend, sanitizer/MSan, Windows/macOS/MinGW fixes) that are not in upstream BCR 0.8.28, with no open BCR PR.
- **RCR changes:** 13 patches vs 0.8.25: header_search_paths, libcxx_split_buffer_pointer_swap, libcxxabi_windows_static_visibility, lto_backend_no_module_map_args, mingw_def_extra_tokens, msan_libcxx, osx_cryptex_frameworks, runtime_library_search_directories_dedup, sanitizer_runtime_libunwind, sanitizer_strip_foreign_source_paths, shared_cxx_runtime, windows_compiler_param_file, windows_pkg_dir_symlinks; plus rules_cc bump.
- **Upstream status:** Not merged in BCR 0.8.28 (verified patches such as libcxx-split-buffer-pointer-swap are absent in 0.8.28 tarball); no open BCR PR.

### `lttng-tools`

- **Staged version(s):** `2.14.0.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `2.14.0.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** LTTng tracing control library (liblttng-ctl) and sessiond/consumerd daemons; exposed via @rosdistro//cc:lttng_ctl and lttng_sessiond_bins for ROS 2 lttngpy tracing.
- **RCR changes:** From-scratch Bazel overlay (BUILD.bazel, static include/lttng_tools_config.h) building liblttng-ctl and sessiond/consumerd cc_binary targets (deps: lttng-ust, userspace_rcu, libxml2, libuuid, popt), plus 1 patch (sessiond_consumerd_exe_path.patch) for C++17+ compat and relocatable consumerd paths.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `lttng-ust`

- **Staged version(s):** `2.14.0.rcr.0`, `2.14.0.rcr.1` | **Upstream BCR latest:** `2.14.0`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `2.14.0.rcr.1` (via `bcr_staging:lttng-tools@2.14.0.rcr.0`), `2.14.0.rcr.1` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Adds Clang uatomic fix, shared-library SONAME patch, lttng-ust-ctl target, and Linux target_compatible_with; BCR is still at 2.14.0 with no open PR.
- **RCR changes:** Added fix_rculfhash_uatomic_or_clang.patch and soname_shared.patch; added lttng-ust-ctl cc_library and target_compatible_with = ['@platforms//os:linux'] in overlay/BUILD.bazel.
- **Upstream status:** Not merged (BCR latest is still 2.14.0); no open BCR PR.

### `mimick`

- **Staged version(s):** `0.9.0.rcr.1` | **Upstream BCR latest:** `0.9.0.bcr.0`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `0.9.0.rcr.2` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** BCR 0.9.0.bcr.0 merged mach_o_vm_protect.patch (PR #9692), but still lacks mach_o_plt_offsets_overflow.patch; no open BCR PR.
- **RCR changes:** Added mach_o_vm_protect.patch and mach_o_plt_offsets_overflow.patch vs 0.9.0.
- **Upstream status:** Partially merged in BCR 0.9.0.bcr.0 (PR #9692 included mach_o_vm_protect.patch, omitted mach_o_plt_offsets_overflow.patch); no open BCR PR. Note: rosdistro@lyrical.2026-10-05.rcr.13 references 0.9.0.rcr.2.

### `ogre`

- **Staged version(s):** `1.12.10`, `1.12.10.rcr.0`, `1.12.10.rcr.1` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `1.12.10.rcr.3` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** OGRE 1.12 3D rendering engine; historically exposed via @rosdistro//cc:RenderSystems for rviz_rendering (note: superseded/unreferenced in latest lyrical rosdistro lockfile).
- **RCR changes:** From-scratch Bazel overlay (980L BUILD.bazel, custom glx.h) using expand_template and genrules for OgreBuildSettings.h, cc_library, and cc_shared_library RenderSystems plugins (deps: freetype, imgui, libx11, libxcb, libxrandr, zziplib, zlib).
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `ogre-next`

- **Staged version(s):** `2.3.3.bcr.6.rcr.0` | **Upstream BCR latest:** `2.3.3.bcr.8`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `2.3.3.bcr.6.rcr.0` (via `bcr_staging:gz-gui@10.0.0.rcr.0`), `2.3.3.bcr.6.rcr.0` (via `bcr_staging:gz-sim@10.5.0.rcr.0`), `2.3.3.bcr.6.rcr.1` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** BCR 2.3.3.bcr.8 merged the NEON boolean mask patch, but still lacks RCR's C++23 string nullptr fix, macOS Metal patches (metal_view_no_spritekit, metal_hidden_window_view), and per-OS BUILD.bazel Metal/GL3Plus settings; no open BCR PR.
- **RCR changes:** 4 patches vs 2.3.3.bcr.6 (cxx23_string_nullptr.patch, fix_neon_boolean_mask.patch, metal_view_no_spritekit.patch, metal_hidden_window_view.patch) plus per-OS OGRE_BUILD_SETTINGS_SUBSTITUTIONS and Metal support in overlay/BUILD.bazel.
- **Upstream status:** Partially merged: BCR 2.3.3.bcr.8 has fix_neon_booleanmask.patch, but lacks the other 3 patches and macOS Metal BUILD.bazel changes; no open BCR PR. Note: rosdistro references 2.3.3.bcr.6.rcr.1 while gz-gui/gz-sim reference 2.3.3.bcr.6.rcr.0.

### `ois`

- **Staged version(s):** `1.5.1.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `1.5.1.rcr.0` (via `bcr_staging:webots@2025.0.0.rcr.0`), `1.5.1.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Object Oriented Input System (joystick/keyboard/mouse library); required by bcr_staging:webots.
- **RCR changes:** From-scratch Bazel overlay (BUILD.bazel, MODULE.bazel) using cmake_configure_file, genrule, and cc_library depending on @libx11.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `openal-soft`

- **Staged version(s):** `1.23.1.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `1.23.1.rcr.0` (via `bcr_staging:webots@2025.0.0.rcr.0`), `1.23.1.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Software implementation of the OpenAL 3D audio API; required by bcr_staging:webots.
- **RCR changes:** From-scratch Bazel overlay (BUILD.bazel, MODULE.bazel) using cmake_configure_file for config.h and building OpenAL cc_library, plus 1 patch (cxx23_to_address.patch) qualifying al::to_address() calls for C++20/23 ADL disambiguation.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `opencl-headers`

- **Staged version(s):** `2025.07.22.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `2025.07.22.rcr.0` (via `bcr_staging:sycl-stub@7.2.0.rcr.0`)
- **Why we carry it:** Khronos Group OpenCL C/C++ API headers; required by bcr_staging:sycl-stub (transitively for libtorch).
- **RCR changes:** Minimal from-scratch Bazel overlay (BUILD.bazel, MODULE.bazel) exposing OpenCL headers as a header-only cc_library.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `opencv`

- **Staged version(s):** `4.13.0.bcr.6.rcr.0` | **Upstream BCR latest:** `5.1.0.bcr.3`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `4.13.0.bcr.6.rcr.0` (via `bcr_staging:ffmpeg@7.1.1.bcr.beta.13.rcr.0`), `4.13.0.bcr.6.rcr.0` (via `bcr_staging:opencv_contrib@4.13.0.rcr.0`), `4.13.0.bcr.6.rcr.1` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Carries mjpeg_encoder_neon_int16_overflow.patch and Qt 6.10.2 (@qt/@qtbase) highgui integration + libwebp on OpenCV 4.13; BCR latest (5.1.0.bcr.3) has no patches and uses @rules_qt on OpenCV 5.x, with no open BCR PR.
- **RCR changes:** Added mjpeg_encoder_neon_int16_overflow.patch, @qt/@qtbase 6.10.2 highgui backend, libwebp dep, and test/qt6_smoke_test.cpp.
- **Upstream status:** Not merged in BCR 5.1.0.bcr.3 (no patches in source.json; different Qt module @rules_qt and major version 5.x); no open BCR PR. Note: rosdistro references 4.13.0.bcr.6.rcr.1.

### `opencv_contrib`

- **Staged version(s):** `4.13.0.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `4.13.0.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** OpenCV extra modules (aruco, ximgproc, rgbd, tracking, etc.); integrated via rosdistro for aruco_opencv, depth_image_proc, depthai_filters, image_proc, and stereo_image_proc.
- **RCR changes:** Large from-scratch Bazel overlay (1966L BUILD.bazel) with config_settings, write_file generated module headers, and per-module cc_library targets (deps: opencv, eigen, ceres-solver, glog, gflags).
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `openni2`

- **Staged version(s):** `2.2.0.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `2.2.0.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** OpenNI 2 depth-camera middleware (PrimeSense/Asus Xtion); exposed via @rosdistro//cc:openni2 for mrpt_hwdrivers and openni2_camera.
- **RCR changes:** From-scratch Bazel overlay (BUILD.bazel, MODULE.bazel) with genrule and cc_library (dep: libusb), plus 1 patch (linux-build.patch) guarding <libudev.h> behind HAVE_LIBUDEV.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `openssl`

- **Staged version(s):** `3.5.8.bcr.0.rcr.0`, `4.0.1.bcr.0.rcr.0` | **Upstream BCR latest:** `4.1.1.bcr.2`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `3.5.8.bcr.0.rcr.0` (via `bcr_staging:ffmpeg@7.1.1.bcr.beta.13.rcr.0`), `3.5.8.bcr.0.rcr.0` (via `bcr_staging:qtbase@6.10.2.rcr.0`), `3.5.8.bcr.0.rcr.0` (via `bcr_staging:qtmultimedia@6.10.2.rcr.0`), `4.0.1.bcr.0.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Carries 4 patches (perl_generation_default, perlasm_gnu_section_syntax, poly1305_sve2_hidden, windows_clang) and bazel/constants/*.bzl changes, none of which are present in BCR 4.1.1.bcr.2; no open BCR PR.
- **RCR changes:** 4 patches: perl_generation_default.patch (use-pregenerated default False), perlasm_gnu_section_syntax.patch (Windows clang GNU section syntax), poly1305_sve2_hidden.patch (.hidden poly1305_blocks_sve2), windows_clang.patch (OPENSSL_CONFIGDATA_DIR in batch_dofile.pl + Windows clang support), plus bazel/constants/*.bzl updates and rules_perl/rules_cc bumps.
- **Upstream status:** Not merged in BCR 4.1.1.bcr.2 (verified use-pregenerated still defaults to True, batch_dofile.pl lacks OPENSSL_CONFIGDATA_DIR, no patches in source.json); no open BCR PR.

### `openvdb`

- **Staged version(s):** `11.0.0.bcr.1.rcr.0` | **Upstream BCR latest:** `11.0.0.bcr.1`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `11.0.0.bcr.1.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Adds fix_nodemanager_template_keyword.patch for newer Clang C++ template-keyword diagnostics; BCR latest is still 11.0.0.bcr.1 with no open PR.
- **RCR changes:** Added fix_nodemanager_template_keyword.patch and bumped rules_cc to 0.2.26.rcr.0.
- **Upstream status:** Not merged (BCR latest is still 11.0.0.bcr.1); no open BCR PR.

### `pcl`

- **Staged version(s):** `1.15.1.bcr.3.rcr.0` | **Upstream BCR latest:** `1.15.1.bcr.4`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `1.15.1.bcr.3.rcr.1` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Adds VTK/QVTK visualization support (@vtk, @zlib, HAVE_PNG/HAVE_QVTK/HAVE_ZLIB/PCL_VISUALIZATION_AVAILABLE, modified pcl_config.diff); BCR 1.15.1.bcr.4 still builds without VTK (no-vtk.diff) and has no open PR.
- **RCR changes:** Added @vtk, @zlib, @rules_license deps; enabled HAVE_PNG=1, HAVE_QVTK=1, HAVE_ZLIB=1, PCL_VISUALIZATION_AVAILABLE=1; added Linux-only pcl::visualization targets in overlay/BUILD.bazel; updated pcl_config.diff.
- **Upstream status:** Not merged in BCR 1.15.1.bcr.4 (still has no-vtk.diff and no @vtk dependency); no open BCR PR. Note: rosdistro references 1.15.1.bcr.3.rcr.1.

### `phidget22`

- **Staged version(s):** `1.19.20240304.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `1.19.20240304.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Phidgets USB sensor/actuator driver library; exposed via @rosdistro//cc:phidget22 for the ROS libphidget22 package.
- **RCR changes:** From-scratch Bazel overlay (BUILD.bazel, MODULE.bazel, pre-generated include/libphidget22/phidget22.h) with genrule and cc_library depending on @libusb.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `popt`

- **Staged version(s):** `1.19.rcr.0` | **Upstream BCR latest:** `1.19`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `1.19.rcr.0` (via `bcr_staging:babeltrace@1.5.11.rcr.0`), `1.19.rcr.0` (via `bcr_staging:lttng-tools@2.14.0.rcr.0`), `1.19.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Adds _GNU_SOURCE and Linux HAVE_GLOB_PATTERN_P local_defines (fixing Clang >= 16 implicit vasprintf() and glibc glob_pattern_p() conflict) plus rules_license; BCR latest is still 1.19 with no open PR.
- **RCR changes:** Added _GNU_SOURCE and Linux-selected HAVE_GLOB_PATTERN_P in overlay/BUILD.bazel, plus rules_license metadata.
- **Upstream status:** Not merged (BCR latest is still 1.19); no open BCR PR.

### `pybind11_json`

- **Staged version(s):** `0.2.15.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `0.2.15.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Header-only bridge between pybind11 and nlohmann::json; exposed via @rosdistro//cc:pybind11_json for rmf_fleet_adapter_python.
- **RCR changes:** Minimal from-scratch Bazel overlay (BUILD.bazel, MODULE.bazel) exposing header-only cc_library depending on @nlohmann_json and @pybind11_bazel.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `qpmad`

- **Staged version(s):** `1.0.2.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `1.0.2.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Eigen-based active-set quadratic programming solver (ROS fork); exposed via @rosdistro//cc:qpmad for ROS control/optimization packages.
- **RCR changes:** From-scratch Bazel overlay (BUILD.bazel, MODULE.bazel) with 7 pre-configured headers under include/qpmad/ and header-only cc_library depending on @eigen.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `qt`

- **Staged version(s):** `6.10.2.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `6.10.2.rcr.0` (via `acado_vendor@1.0.0-8.rcr.3`), `6.10.2.rcr.0` (via `ackermann_msgs@2.0.2-7.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc_msgs@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_steering_controller@6.9.0-1.rcr.1`), ... (+5 more)
- **Why we carry it:** Bazel ruleset for Qt 6 (asymingt/qt_bazel) providing moc/uic/rcc/qsb/qmlcachegen macros and shared-library build rules; required by all 38 Qt 6.10.2 submodules, 51+ ROS GUI packages (rviz2, moveit_ros_visualization, mapviz, etc.), opencv, and vtk.
- **RCR changes:** Upstream qt_bazel ruleset with 3 RCR patches (forward_direct_dynamic_deps_libs.patch, hint_static_owners_only.patch, split_runfiles_linkable_hint.patch) fixing cc_shared_library dynamic_deps forwarding and LINKABLE_MORE_THAN_ONCE hints for @rules_cc runfiles.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `qt3d`

- **Staged version(s):** `6.10.2.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `6.10.2.rcr.0` (via `acado_vendor@1.0.0-8.rcr.3`), `6.10.2.rcr.0` (via `ackermann_msgs@2.0.2-7.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc_msgs@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_steering_controller@6.9.0-1.rcr.1`), ... (+5 more)
- **Why we carry it:** Qt 6 3D rendering and simulation framework; staged as part of the complete Qt 6.10.2 suite for ROS GUI/visualization packages.
- **RCR changes:** Large from-scratch Bazel overlay (3122L BUILD.bazel, MODULE.bazel, qt3d_config.bzl, stub googletest BUILD) building Qt63DCore/Render/Input/Logic/Extras via @qt rules (dep: assimp).
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `qt5compat`

- **Staged version(s):** `6.10.2.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `6.10.2.rcr.0` (via `acado_vendor@1.0.0-8.rcr.3`), `6.10.2.rcr.0` (via `ackermann_msgs@2.0.2-7.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc_msgs@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_steering_controller@6.9.0-1.rcr.1`), ... (+5 more)
- **Why we carry it:** Qt 5 compatibility APIs for Qt 6 (GraphicalEffects, QTextCodec, etc.); directly used by bcr_staging:gz-gui and gz-sim.
- **RCR changes:** From-scratch Bazel overlay (429L BUILD.bazel, MODULE.bazel) building Qt6Core5Compat and QML GraphicalEffects via @qt rules (dep: icu).
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `qtbase`

- **Staged version(s):** `6.10.2.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `6.10.2.rcr.0` (via `acado_vendor@1.0.0-8.rcr.3`), `6.10.2.rcr.0` (via `ackermann_msgs@2.0.2-7.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc_msgs@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_steering_controller@6.9.0-1.rcr.1`), ... (+6 more)
- **Why we carry it:** Qt 6 Core/GUI/Widgets/Network/SQL/DBus/OpenGL foundation module; directly used by 56+ ROS GUI packages (rviz2, moveit_ros_visualization, mapviz, nav2_rviz_plugins, etc.), gz-gui, gz-sim, webots, vtk, opencv, wxwidgets, and 37 Qt submodules.
- **RCR changes:** Massive from-scratch Bazel overlay (8309L BUILD.bazel + qtbase_config.bzl, qt_mime_database_gen.cc, stub AT-SPI/MoltenVK headers) wiring 30+ hermetic BCR/staging deps (dbus, glib, harfbuzz, icu, openssl, pcre2, wayland, xcb, xkbcommon-x11, etc.) via @qt rules.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `qtcharts`

- **Staged version(s):** `6.10.2.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `6.10.2.rcr.0` (via `acado_vendor@1.0.0-8.rcr.3`), `6.10.2.rcr.0` (via `ackermann_msgs@2.0.2-7.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc_msgs@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_steering_controller@6.9.0-1.rcr.1`), ... (+5 more)
- **Why we carry it:** Qt 6 2D charting widgets and QML types; directly used by bcr_staging:gz-gui and gz-sim.
- **RCR changes:** From-scratch Bazel overlay (527L BUILD.bazel, MODULE.bazel) building Qt6Charts/Qt6ChartsQml via @qt rules.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `qtcoap`

- **Staged version(s):** `6.10.2.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** None
- **Why we carry it:** Qt 6 CoAP (Constrained Application Protocol) IoT networking module; staged as part of the complete Qt 6.10.2 suite (not yet referenced in lyrical lockfile).
- **RCR changes:** From-scratch Bazel overlay (100L BUILD.bazel, MODULE.bazel) building Qt6Coap via @qt rules.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `qtconnectivity`

- **Staged version(s):** `6.10.2.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `6.10.2.rcr.0` (via `acado_vendor@1.0.0-8.rcr.3`), `6.10.2.rcr.0` (via `ackermann_msgs@2.0.2-7.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc_msgs@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_steering_controller@6.9.0-1.rcr.1`), ... (+5 more)
- **Why we carry it:** Qt 6 Bluetooth and NFC connectivity module; staged as part of the complete Qt 6.10.2 suite.
- **RCR changes:** From-scratch Bazel overlay (666L BUILD.bazel, MODULE.bazel) building Qt6Bluetooth and Qt6Nfc via @qt rules.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `qtdatavis3d`

- **Staged version(s):** `6.10.2.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `6.10.2.rcr.0` (via `acado_vendor@1.0.0-8.rcr.3`), `6.10.2.rcr.0` (via `ackermann_msgs@2.0.2-7.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc_msgs@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_steering_controller@6.9.0-1.rcr.1`), ... (+5 more)
- **Why we carry it:** Qt 6 3D data visualization (bars/scatter/surface plots); staged as part of the complete Qt 6.10.2 suite.
- **RCR changes:** From-scratch Bazel overlay (573L BUILD.bazel, MODULE.bazel) building Qt6DataVisualization via @qt rules.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `qtdeclarative`

- **Staged version(s):** `6.10.2.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `6.10.2.rcr.0` (via `acado_vendor@1.0.0-8.rcr.3`), `6.10.2.rcr.0` (via `ackermann_msgs@2.0.2-7.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc_msgs@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_steering_controller@6.9.0-1.rcr.1`), ... (+5 more)
- **Why we carry it:** Qt 6 QML and Qt Quick UI framework; directly used by qml_ros2_plugin, qml6_ros2_plugin, rqml_core, rqml_default_plugins, gz-gui, gz-sim, webots, and 24 Qt submodules.
- **RCR changes:** Massive from-scratch Bazel overlay (9965L BUILD.bazel + qtdeclarative_config.bzl, prebuilt bazel_prebuilt/yarr/RegExpJitTables.h) building QML/Quick libraries, qmlcachegen, and QML plugins via @qt rules.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `qtgraphs`

- **Staged version(s):** `6.10.2.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `6.10.2.rcr.0` (via `acado_vendor@1.0.0-8.rcr.3`), `6.10.2.rcr.0` (via `ackermann_msgs@2.0.2-7.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc_msgs@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_steering_controller@6.9.0-1.rcr.1`), ... (+5 more)
- **Why we carry it:** Qt 6 next-generation 2D/3D graphing module; staged as part of the complete Qt 6.10.2 suite.
- **RCR changes:** From-scratch Bazel overlay (807L BUILD.bazel, MODULE.bazel, qtgraphs_config.bzl) building Qt6Graphs/Qt6GraphsWidgets via @qt rules.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `qtgrpc`

- **Staged version(s):** `6.10.2.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `6.10.2.rcr.0` (via `acado_vendor@1.0.0-8.rcr.3`), `6.10.2.rcr.0` (via `ackermann_msgs@2.0.2-7.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc_msgs@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_steering_controller@6.9.0-1.rcr.1`), ... (+5 more)
- **Why we carry it:** Qt 6 Protobuf and gRPC client integration module; staged as part of the complete Qt 6.10.2 suite.
- **RCR changes:** From-scratch Bazel overlay (943L BUILD.bazel, MODULE.bazel, qtgrpc_config.bzl) building Qt6Protobuf/Qt6Grpc and protoc codegen plugins via @qt rules (dep: protobuf).
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `qthttpserver`

- **Staged version(s):** `6.10.2.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `6.10.2.rcr.0` (via `acado_vendor@1.0.0-8.rcr.3`), `6.10.2.rcr.0` (via `ackermann_msgs@2.0.2-7.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc_msgs@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_steering_controller@6.9.0-1.rcr.1`), ... (+5 more)
- **Why we carry it:** Qt 6 embedded HTTP server module; staged as part of the complete Qt 6.10.2 suite.
- **RCR changes:** From-scratch Bazel overlay (147L BUILD.bazel, MODULE.bazel) building Qt6HttpServer via @qt rules.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `qtimageformats`

- **Staged version(s):** `6.10.2.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `6.10.2.rcr.0` (via `acado_vendor@1.0.0-8.rcr.3`), `6.10.2.rcr.0` (via `ackermann_msgs@2.0.2-7.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc_msgs@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_steering_controller@6.9.0-1.rcr.1`), ... (+5 more)
- **Why we carry it:** Qt 6 extra image format plugins (TIFF, WebP, TGA, ICNS, etc.); staged as part of the complete Qt 6.10.2 suite.
- **RCR changes:** From-scratch Bazel overlay (265L BUILD.bazel, MODULE.bazel) building Qt imageformat plugins against @libtiff and @libwebp via @qt rules.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `qtlanguageserver`

- **Staged version(s):** `6.10.2.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `6.10.2.rcr.0` (via `acado_vendor@1.0.0-8.rcr.3`), `6.10.2.rcr.0` (via `ackermann_msgs@2.0.2-7.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc_msgs@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_steering_controller@6.9.0-1.rcr.1`), ... (+5 more)
- **Why we carry it:** Qt 6 Language Server Protocol and JSON-RPC implementation; required by qtdeclarative.
- **RCR changes:** From-scratch Bazel overlay (193L BUILD.bazel, MODULE.bazel) building Qt6JsonRpc/Qt6LanguageServer via @qt rules.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `qtlocation`

- **Staged version(s):** `6.10.2.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `6.10.2.rcr.0` (via `acado_vendor@1.0.0-8.rcr.3`), `6.10.2.rcr.0` (via `ackermann_msgs@2.0.2-7.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc_msgs@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_steering_controller@6.9.0-1.rcr.1`), ... (+5 more)
- **Why we carry it:** Qt 6 mapping, navigation, and place search QML/C++ module; directly used by bcr_staging:gz-gui and gz-sim.
- **RCR changes:** From-scratch Bazel overlay (615L BUILD.bazel, MODULE.bazel) building Qt6Location and geoservices plugins via @qt rules.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `qtlottie`

- **Staged version(s):** `6.10.2.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `6.10.2.rcr.0` (via `acado_vendor@1.0.0-8.rcr.3`), `6.10.2.rcr.0` (via `ackermann_msgs@2.0.2-7.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc_msgs@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_steering_controller@6.9.0-1.rcr.1`), ... (+5 more)
- **Why we carry it:** Qt 6 Lottie vector animation QML renderer; staged as part of the complete Qt 6.10.2 suite.
- **RCR changes:** From-scratch Bazel overlay (331L BUILD.bazel, MODULE.bazel) building Qt6Bodymovin/Qt6LottieVectorImage via @qt rules.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `qtmqtt`

- **Staged version(s):** `6.10.2.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** None
- **Why we carry it:** Qt 6 MQTT messaging protocol client; staged as part of the complete Qt 6.10.2 suite (not yet referenced in lyrical lockfile).
- **RCR changes:** From-scratch Bazel overlay (119L BUILD.bazel, MODULE.bazel) building Qt6Mqtt via @qt rules.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `qtmultimedia`

- **Staged version(s):** `6.10.2.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `6.10.2.rcr.0` (via `acado_vendor@1.0.0-8.rcr.3`), `6.10.2.rcr.0` (via `ackermann_msgs@2.0.2-7.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc_msgs@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_steering_controller@6.9.0-1.rcr.1`), ... (+6 more)
- **Why we carry it:** Qt 6 audio/video/camera multimedia framework; directly used by qml_ros2_plugin, qml6_ros2_plugin, rqml_default_plugins, and qtspeech.
- **RCR changes:** From-scratch Bazel overlay (1741L BUILD.bazel, MODULE.bazel, 34 vendored PulseAudio C headers for dlopen backend) using @ffmpeg/@eigen/@openssl via @qt rules, plus 1 patch (include_new_for_align_val_t.patch) adding missing <new> header.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `qtnetworkauth`

- **Staged version(s):** `6.10.2.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `6.10.2.rcr.0` (via `acado_vendor@1.0.0-8.rcr.3`), `6.10.2.rcr.0` (via `ackermann_msgs@2.0.2-7.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc_msgs@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_steering_controller@6.9.0-1.rcr.1`), ... (+5 more)
- **Why we carry it:** Qt 6 OAuth 1/2 network authentication module; staged as part of the complete Qt 6.10.2 suite.
- **RCR changes:** From-scratch Bazel overlay (163L BUILD.bazel, MODULE.bazel) building Qt6NetworkAuth via @qt rules.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `qtopcua`

- **Staged version(s):** `6.10.2.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** None
- **Why we carry it:** Qt 6 OPC UA industrial automation protocol module; staged as part of the complete Qt 6.10.2 suite (not yet referenced in lyrical lockfile).
- **RCR changes:** From-scratch Bazel overlay (350L BUILD.bazel, MODULE.bazel, qopcua_openssl_rename_p.h) building Qt6OpcUa against @openssl via @qt rules, plus 1 patch (provider_plugin_ownership.patch) fixing double-free of statically linked backend plugins at exit.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `qtpositioning`

- **Staged version(s):** `6.10.2.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `6.10.2.rcr.0` (via `acado_vendor@1.0.0-8.rcr.3`), `6.10.2.rcr.0` (via `ackermann_msgs@2.0.2-7.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc_msgs@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_steering_controller@6.9.0-1.rcr.1`), ... (+5 more)
- **Why we carry it:** Qt 6 GPS/positioning API; directly used by bcr_staging:gz-gui, gz-sim, and qtlocation.
- **RCR changes:** From-scratch Bazel overlay (496L BUILD.bazel, MODULE.bazel) building Qt6Positioning and positioning plugins via @qt rules.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `qtquick3d`

- **Staged version(s):** `6.10.2.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `6.10.2.rcr.0` (via `acado_vendor@1.0.0-8.rcr.3`), `6.10.2.rcr.0` (via `ackermann_msgs@2.0.2-7.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc_msgs@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_steering_controller@6.9.0-1.rcr.1`), ... (+5 more)
- **Why we carry it:** Qt 6 high-level 3D scene/QML rendering engine; required by qtgraphs, qtmultimedia, and qtquick3dphysics (part of the complete Qt 6.10.2 suite).
- **RCR changes:** Large from-scratch Bazel overlay (3657L BUILD.bazel, MODULE.bazel, qtquick3d_config.bzl, stub googletest BUILD) building Qt6Quick3D libraries/tools via @qt rules (dep: assimp).
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `qtquick3dphysics`

- **Staged version(s):** `6.10.2.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `6.10.2.rcr.0` (via `acado_vendor@1.0.0-8.rcr.3`), `6.10.2.rcr.0` (via `ackermann_msgs@2.0.2-7.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc_msgs@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_steering_controller@6.9.0-1.rcr.1`), ... (+5 more)
- **Why we carry it:** Qt 6 3D physics simulation module for Qt Quick 3D; staged as part of the complete Qt 6.10.2 suite.
- **RCR changes:** From-scratch Bazel overlay (1001L BUILD.bazel, MODULE.bazel) building Qt6Quick3DPhysics and bundled PhysX sources via @qt rules.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `qtquicktimeline`

- **Staged version(s):** `6.10.2.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `6.10.2.rcr.0` (via `acado_vendor@1.0.0-8.rcr.3`), `6.10.2.rcr.0` (via `ackermann_msgs@2.0.2-7.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc_msgs@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_steering_controller@6.9.0-1.rcr.1`), ... (+5 more)
- **Why we carry it:** Qt 6 timeline keyframe animation QML module; required by qtquick3d (part of the complete Qt 6.10.2 suite).
- **RCR changes:** From-scratch Bazel overlay (165L BUILD.bazel, MODULE.bazel) building Qt6QuickTimeline via @qt rules.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `qtremoteobjects`

- **Staged version(s):** `6.10.2.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `6.10.2.rcr.0` (via `acado_vendor@1.0.0-8.rcr.3`), `6.10.2.rcr.0` (via `ackermann_msgs@2.0.2-7.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc_msgs@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_steering_controller@6.9.0-1.rcr.1`), ... (+5 more)
- **Why we carry it:** Qt 6 IPC/remote object replication module; staged as part of the complete Qt 6.10.2 suite.
- **RCR changes:** From-scratch Bazel overlay (250L BUILD.bazel, MODULE.bazel) building Qt6RemoteObjects and repc compiler via @qt rules.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `qtscxml`

- **Staged version(s):** `6.10.2.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `6.10.2.rcr.0` (via `acado_vendor@1.0.0-8.rcr.3`), `6.10.2.rcr.0` (via `ackermann_msgs@2.0.2-7.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc_msgs@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_steering_controller@6.9.0-1.rcr.1`), ... (+5 more)
- **Why we carry it:** Qt 6 State Chart XML (SCXML) state machine engine; directly used by nav2_rviz_plugins and rmf_traffic_editor.
- **RCR changes:** From-scratch Bazel overlay (457L BUILD.bazel, MODULE.bazel) building Qt6Scxml/Qt6StateMachine and qscxmlc compiler via @qt rules.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `qtsensors`

- **Staged version(s):** `6.10.2.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `6.10.2.rcr.0` (via `acado_vendor@1.0.0-8.rcr.3`), `6.10.2.rcr.0` (via `ackermann_msgs@2.0.2-7.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc_msgs@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_steering_controller@6.9.0-1.rcr.1`), ... (+5 more)
- **Why we carry it:** Qt 6 hardware sensor access module; staged as part of the complete Qt 6.10.2 suite.
- **RCR changes:** From-scratch Bazel overlay (362L BUILD.bazel, MODULE.bazel) building Qt6Sensors and sensor plugins via @qt rules.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `qtserialbus`

- **Staged version(s):** `6.10.2.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `6.10.2.rcr.0` (via `acado_vendor@1.0.0-8.rcr.3`), `6.10.2.rcr.0` (via `ackermann_msgs@2.0.2-7.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc_msgs@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_steering_controller@6.9.0-1.rcr.1`), ... (+5 more)
- **Why we carry it:** Qt 6 CAN bus and Modbus industrial serial bus module; staged as part of the complete Qt 6.10.2 suite.
- **RCR changes:** From-scratch Bazel overlay (445L BUILD.bazel, MODULE.bazel) building Qt6SerialBus and SocketCAN/Modbus plugins via @qt rules.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `qtserialport`

- **Staged version(s):** `6.10.2.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `6.10.2.rcr.0` (via `acado_vendor@1.0.0-8.rcr.3`), `6.10.2.rcr.0` (via `ackermann_msgs@2.0.2-7.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc_msgs@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_steering_controller@6.9.0-1.rcr.1`), ... (+5 more)
- **Why we carry it:** Qt 6 serial port I/O module; required by qtpositioning and qtserialbus (part of the complete Qt 6.10.2 suite).
- **RCR changes:** From-scratch Bazel overlay (157L BUILD.bazel, MODULE.bazel) building Qt6SerialPort via @qt rules.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `qtshadertools`

- **Staged version(s):** `6.10.2.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `6.10.2.rcr.0` (via `acado_vendor@1.0.0-8.rcr.3`), `6.10.2.rcr.0` (via `ackermann_msgs@2.0.2-7.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc_msgs@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_steering_controller@6.9.0-1.rcr.1`), ... (+5 more)
- **Why we carry it:** Qt 6 cross-platform shader conditioning tool (qsb) and library; required by 7 Qt submodules including qtdeclarative, qtmultimedia, qt5compat, qt3d, qtquick3d, and qtgraphs.
- **RCR changes:** From-scratch Bazel overlay (342L BUILD.bazel, MODULE.bazel) building Qt6ShaderTools and the qsb compiler via @qt rules.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `qtspeech`

- **Staged version(s):** `6.10.2.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `6.10.2.rcr.0` (via `acado_vendor@1.0.0-8.rcr.3`), `6.10.2.rcr.0` (via `ackermann_msgs@2.0.2-7.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc_msgs@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_steering_controller@6.9.0-1.rcr.1`), ... (+5 more)
- **Why we carry it:** Qt 6 text-to-speech module; staged as part of the complete Qt 6.10.2 suite.
- **RCR changes:** From-scratch Bazel overlay (362L BUILD.bazel, MODULE.bazel, qtspeech_config.bzl, stub libspeechd.h and dlopen symbol loader) building Qt6TextToSpeech via @qt rules.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `qtsvg`

- **Staged version(s):** `6.10.2.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `6.10.2.rcr.0` (via `acado_vendor@1.0.0-8.rcr.3`), `6.10.2.rcr.0` (via `ackermann_msgs@2.0.2-7.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc_msgs@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_steering_controller@6.9.0-1.rcr.1`), ... (+5 more)
- **Why we carry it:** Qt 6 SVG rendering and widget support; directly used by 25+ ROS packages (moveit_ros_visualization, moveit_setup_assistant, mapviz, fuse_viz, etc.), gz-gui, gz-sim, and 4 Qt submodules.
- **RCR changes:** From-scratch Bazel overlay (302L BUILD.bazel, MODULE.bazel) building Qt6Svg/Qt6SvgWidgets and SVG icon/image plugins via @qt rules.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `qttools`

- **Staged version(s):** `6.10.2.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `6.10.2.rcr.0` (via `acado_vendor@1.0.0-8.rcr.3`), `6.10.2.rcr.0` (via `ackermann_msgs@2.0.2-7.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc_msgs@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_steering_controller@6.9.0-1.rcr.1`), ... (+5 more)
- **Why we carry it:** Qt 6 developer tools (lrelease, lupdate, Designer, Help, UiTools); directly used by bcr_staging:webots and qttranslations.
- **RCR changes:** Large from-scratch Bazel overlay (3126L BUILD.bazel, MODULE.bazel, qttools_config.bzl) building Qt6Designer/Qt6UiTools/Qt6Help and linguist host tools via @qt rules.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `qttranslations`

- **Staged version(s):** `6.10.2.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `6.10.2.rcr.0` (via `acado_vendor@1.0.0-8.rcr.3`), `6.10.2.rcr.0` (via `ackermann_msgs@2.0.2-7.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc_msgs@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_steering_controller@6.9.0-1.rcr.1`), ... (+5 more)
- **Why we carry it:** Qt 6 localization/translation (.qm) files; staged as part of the complete Qt 6.10.2 suite.
- **RCR changes:** From-scratch Bazel overlay (71L BUILD.bazel, MODULE.bazel) compiling .ts translation files with @qttools lrelease.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `qtvirtualkeyboard`

- **Staged version(s):** `6.10.2.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `6.10.2.rcr.0` (via `acado_vendor@1.0.0-8.rcr.3`), `6.10.2.rcr.0` (via `ackermann_msgs@2.0.2-7.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc_msgs@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_steering_controller@6.9.0-1.rcr.1`), ... (+5 more)
- **Why we carry it:** Qt 6 on-screen virtual keyboard framework; staged as part of the complete Qt 6.10.2 suite.
- **RCR changes:** From-scratch Bazel overlay (786L BUILD.bazel, MODULE.bazel) building Qt6VirtualKeyboard and input-method plugins via @qt rules.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `qtwayland`

- **Staged version(s):** `6.10.2.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `6.10.2.rcr.0` (via `acado_vendor@1.0.0-8.rcr.3`), `6.10.2.rcr.0` (via `ackermann_msgs@2.0.2-7.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc_msgs@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_steering_controller@6.9.0-1.rcr.1`), ... (+5 more)
- **Why we carry it:** Qt 6 Wayland client/compositor platform integration; staged as part of the complete Qt 6.10.2 suite for Wayland Linux desktops.
- **RCR changes:** Large from-scratch Bazel overlay (1766L BUILD.bazel, MODULE.bazel) generating Wayland protocol C/C++ bindings and building Qt6WaylandClient/Compositor via @qt rules (deps: wayland, xkbcommon, egl-registry).
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `qtwebchannel`

- **Staged version(s):** `6.10.2.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `6.10.2.rcr.0` (via `acado_vendor@1.0.0-8.rcr.3`), `6.10.2.rcr.0` (via `ackermann_msgs@2.0.2-7.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc_msgs@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_steering_controller@6.9.0-1.rcr.1`), ... (+5 more)
- **Why we carry it:** Qt 6 C++/QML-to-HTML/JS WebChannel bridge; staged as part of the complete Qt 6.10.2 suite.
- **RCR changes:** From-scratch Bazel overlay (254L BUILD.bazel, MODULE.bazel) building Qt6WebChannel via @qt rules.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `qtwebsockets`

- **Staged version(s):** `6.10.2.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `6.10.2.rcr.0` (via `acado_vendor@1.0.0-8.rcr.3`), `6.10.2.rcr.0` (via `ackermann_msgs@2.0.2-7.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc_msgs@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_steering_controller@6.9.0-1.rcr.1`), ... (+5 more)
- **Why we carry it:** Qt 6 WebSocket client/server module; directly used by plotjuggler, webots, qthttpserver, and qtmqtt.
- **RCR changes:** From-scratch Bazel overlay (215L BUILD.bazel, MODULE.bazel) building Qt6WebSockets via @qt rules.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `qtwebview`

- **Staged version(s):** `6.10.2.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `6.10.2.rcr.0` (via `acado_vendor@1.0.0-8.rcr.3`), `6.10.2.rcr.0` (via `ackermann_msgs@2.0.2-7.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_nlmpc_msgs@1.0.3-3.rcr.2`), `6.10.2.rcr.0` (via `ackermann_steering_controller@6.9.0-1.rcr.1`), ... (+5 more)
- **Why we carry it:** Qt 6 lightweight platform web view QML module; staged as part of the complete Qt 6.10.2 suite.
- **RCR changes:** From-scratch Bazel overlay (399L BUILD.bazel, MODULE.bazel, qtwebview_config.bzl) building Qt6WebView via @qt rules.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `rocm-device-libs`

- **Staged version(s):** `7.14.1.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `7.14.1.rcr.0` (via `bcr_staging:hip-stub@7.14.1.rcr.0`)
- **Why we carry it:** AMD ROCm LLVM AMDGPU device bitcode libraries (from ROCm/llvm-project); required by bcr_staging:hip-stub (transitively for libtorch).
- **RCR changes:** From-scratch Bazel overlay (BUILD.bazel, MODULE.bazel, rocm_device_libs.bzl, utils/link-builtins/link-builtins.cpp) building LLVM bitcode device libraries hermetically with @llvm.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `rocm-libraries-stub`

- **Staged version(s):** `7.14.1.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `7.14.1.rcr.0` (via `bcr_staging:libtorch@2.14.1.rcr.2`)
- **Why we carry it:** ROCm math/thrust/prim header and stub wrappers (rocThrust, rocPRIM, hipBLAS/rocBLAS, etc. from ROCm/rocm-libraries); required by bcr_staging:libtorch.
- **RCR changes:** From-scratch Bazel overlay (605L BUILD.bazel, MODULE.bazel, rocm_libraries.bzl) using expand_template and write_file to generate ROCm library headers/stubs (dep: hip-stub), plus 1 patch (rocthrust_libcxx_wrap_iter.patch) replacing removed libc++ _VSTD macro with std::__wrap_iter.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `rpm`

- **Staged version(s):** `0.0.0-20260917-1ab7b61.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** None
- **Why we carry it:** RPM Package Manager libraries and CLI tools; staged for RCR's emerging ROS binary packaging story (not yet referenced in lyrical rosdistro).
- **RCR changes:** From-scratch Bazel overlay (425L BUILD.bazel, MODULE.bazel) with write_file/genrule config generation and cc_library/cc_binary targets (deps: bzip2, libmagic, lua, openssl, popt, sqlite3, xz, zlib, zstd), plus 1 patch (dbiset_include_iterator.patch) adding missing <iterator>.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `rules_cc`

- **Staged version(s):** `0.2.26.rcr.0`, `0.2.29.rcr.0` | **Upstream BCR latest:** `0.2.31`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `0.2.26.rcr.0` (via `bcr_staging:asmjit@0.0.0-20250628-a3199e8.rcr.0`), `0.2.26.rcr.0` (via `bcr_staging:avahi@0.8.rcr.0`), `0.2.26.rcr.0` (via `bcr_staging:babeltrace@1.5.11.rcr.0`), `0.2.26.rcr.0` (via `bcr_staging:bluez@5.79.rcr.0`), `0.2.26.rcr.0` (via `bcr_staging:ceres-solver@2.2.0.rcr.0`), ... (+5 more)
- **Why we carry it:** BCR 0.2.31 merged LINKABLE_MORE_THAN_ONCE on //cc/runfiles, but still lacks shared_library_runtimes_runfiles.patch for Linux/macOS cc_shared_library runfiles; open PR #12232 is unrelated (adds a maintainer).
- **RCR changes:** 2 patches vs 0.2.29: runfiles_linkable_more_than_once.patch (tags = ['LINKABLE_MORE_THAN_ONCE'] on cc/runfiles) and shared_library_runtimes_runfiles.patch (merges cc_runtimes_toolchain shared libs into cc_shared_library runfiles unconditionally so Python extensions find libc++.so.1).
- **Upstream status:** Partially merged in BCR 0.2.31 (cc/runfiles/BUILD has LINKABLE_MORE_THAN_ONCE, but cc_shared_library_impl.bzl only copies runtimes under COPY_DYNAMIC_LIBRARIES_TO_BINARY, not into runfiles on Linux/macOS); open PR #12232 is unrelated.

### `rules_cc_autoconf`

- **Staged version(s):** `0.27.0.rcr.0` | **Upstream BCR latest:** `0.40.0`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `0.27.0.rcr.0` (via `bcr_staging:dbus@1.16.2.rcr.0`), `0.27.0.rcr.0` (via `bcr_staging:ffmpeg@7.1.1.bcr.beta.13.rcr.0`), `0.27.0.rcr.0` (via `bcr_staging:lely-core@2.3.5.rcr.0`), `0.27.0.rcr.0` (via `bcr_staging:libdc1394@2.2.7.rcr.0`), `0.27.0.rcr.0` (via `bcr_staging:libice@1.1.2.rcr.0`), ... (+3 more)
- **Why we carry it:** Adds macos_strip_dynamic_lookup.patch to strip -Wl,-undefined,dynamic_lookup from autoconf probe link flags; not present in BCR 0.40.0 and no open BCR PR.
- **RCR changes:** Added macos_strip_dynamic_lookup.patch (filters -Wl,-undefined,dynamic_lookup out of user_link_flags in autoconf/private/autoconf_config.bzl) and bumped rules_cc.
- **Upstream status:** Not merged in BCR 0.40.0 (verified dynamic_lookup is absent from autoconf/private/autoconf_config.bzl); no open BCR PR.

### `rules_cuda`

- **Staged version(s):** `0.3.0.rcr.0` | **Upstream BCR latest:** `0.4.0`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `0.3.0.rcr.0` (via `bcr_staging:kineto@0.0.0-20260805-15f4784.rcr.0`), `0.3.0.rcr.0` (via `bcr_staging:libtorch@2.14.1.rcr.2`), `0.3.0.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** BCR 0.4.0 merged clang host_defines, but still lacks cudart_static_archives_linkable_more_than_once.patch and multiplatform_redist.patch; no open BCR PR.
- **RCR changes:** 3 patches vs 0.3.0: clang_host_defines.patch, cudart_static_archives_linkable_more_than_once.patch (LINKABLE_MORE_THAN_ONCE on libcudadevrt.a/libculibos.a), and multiplatform_redist.patch (lazy multi-platform redist repos).
- **Upstream status:** Partially merged in BCR 0.4.0 (clang.bzl has host_defines, but BUILD.cudart lacks LINKABLE_MORE_THAN_ONCE and extensions.bzl lacks multiplatform_redist); no open BCR PR.

### `sdformat`

- **Staged version(s):** `16.1.0.rcr.0` | **Upstream BCR latest:** `17.0.0-pre2`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `16.1.0.rcr.1` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Adds private_urdf_parser.patch to hide vendored urdf_parser symbols/headers and avoid ABI clash with ROS 2 urdfdom; not present in BCR 17.0.0-pre2, and open PR #12047 is unrelated (sdformat@15.5.0).
- **RCR changes:** Added private_urdf_parser.patch (-fvisibility=hidden, -fvisibility-inlines-hidden, URDFDOM_STATIC, implementation_deps on vendored urdf_parser).
- **Upstream status:** Not merged in BCR 17.0.0-pre2 (verified BUILD.bazel lacks URDFDOM_STATIC, -fvisibility=hidden, and implementation_deps); open PR #12047 is unrelated (older 15.5.0 branch). Note: rosdistro references 16.1.0.rcr.1.

### `sleef`

- **Staged version(s):** `3.8.0.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `3.8.0.rcr.0` (via `bcr_staging:libtorch@2.14.1.rcr.2`), `3.8.0.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** SIMD Library for Evaluating Elementary Functions (vectorized math); required by bcr_staging:libtorch (exposed via @rosdistro//cc:torch for libtorch_vendor and torch_conversions).
- **RCR changes:** Substantial from-scratch Bazel overlay (890L BUILD.bazel, MODULE.bazel, sleef.bzl, bazel/concat.c, bazel/tool_main.c) running SLEEF's C codegen tools as cc_binary targets to generate SIMD headers/sources across x86/ARM architectures.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `sycl-stub`

- **Staged version(s):** `7.2.0.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `7.2.0.rcr.0` (via `bcr_staging:libtorch@2.14.1.rcr.2`)
- **Why we carry it:** Intel DPC++/SYCL headers and runtime stub library (from intel/llvm); required by bcr_staging:libtorch to compile XPU/SYCL paths hermetically.
- **RCR changes:** From-scratch Bazel overlay (BUILD.bazel, MODULE.bazel, bazel/sycl_stub.cc, bazel/sycl_symbols.bzl) with Python symbol generation and stub cc_library (deps: hip-stub, opencl-headers).
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `systemd`

- **Staged version(s):** `260.1.bcr.2.rcr.0` | **Upstream BCR latest:** `260.1.bcr.2`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `260.1.bcr.2.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Adds Linux target_compatible_with and disables HAVE_EPOLL_PWAIT2 for glibc 2.34 hermetic toolchain; BCR latest is still 260.1.bcr.2 with no open PR.
- **RCR changes:** Added target_compatible_with = ['@platforms//os:linux'] to 7 targets in overlay/BUILD.bazel and set #define HAVE_EPOLL_PWAIT2 0 in overlay/config.h.
- **Upstream status:** Not merged (BCR latest is still 260.1.bcr.2); no open BCR PR.

### `tinyxml`

- **Staged version(s):** `2.6.2.bcr.1.rcr.0` | **Upstream BCR latest:** `2.6.2.bcr.1`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `2.6.2.bcr.1.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Replaces hardcoded netcologne.dl.sourceforge.net mirror URL with downloads.sourceforge.net; BCR latest is still 2.6.2.bcr.1 with the netcologne mirror and no open PR.
- **RCR changes:** Changed source.json URL from netcologne.dl.sourceforge.net to downloads.sourceforge.net and bumped rules_cc to 0.2.26.rcr.0.
- **Upstream status:** Not merged (BCR 2.6.2.bcr.1 still uses netcologne.dl.sourceforge.net); no open BCR PR.

### `uncrustify`

- **Staged version(s):** `0.82.0.rcr.0` | **Upstream BCR latest:** `0.82.0`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `0.82.0.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Adds missing_algorithm_include.patch; BCR latest is still 0.82.0 with no open PR.
- **RCR changes:** Added missing_algorithm_include.patch (plus buildifier attribute sort in overlay/BUILD.bazel and rules_cc bump).
- **Upstream status:** Not merged (BCR latest is still 0.82.0); no open BCR PR.

### `volk`

- **Staged version(s):** `1.4.341.0.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `1.4.341.0.rcr.0` (via `bcr_staging:libtorch@2.14.1.rcr.2`)
- **Why we carry it:** Meta-loader for Vulkan API entry points; required by bcr_staging:libtorch for Vulkan backend support.
- **RCR changes:** Minimal from-scratch Bazel overlay (BUILD.bazel, MODULE.bazel) exposing volk cc_library depending on @vulkan_headers.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `vtk`

- **Staged version(s):** `9.3.1.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `9.3.1.rcr.1` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Visualization Toolkit (3D computer graphics, image processing, and visualization); exposed via @rosdistro//cc:vtk for rtabmap and rtabmap_viz, and used by bcr_staging:pcl (unreferenced in latest lyrical lockfile snapshot).
- **RCR changes:** Large from-scratch Bazel overlay (1990L BUILD.bazel, MODULE.bazel, vtk_gen.py) generating VTK config/module/Qt MOC files via Python/genrules and building modular VTK cc_library targets (deps: qt, qtbase, eigen, freetype, libglvnd, pugixml, etc.), plus 1 patch (cxx23_compat.diff) fixing nullptr ostream streaming and C++23 incompatibilities.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `vulkan-memory-allocator`

- **Staged version(s):** `3.3.0.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `3.3.0.rcr.0` (via `bcr_staging:libtorch@2.14.1.rcr.2`)
- **Why we carry it:** AMD Vulkan Memory Allocator (VMA) header-only library; required by bcr_staging:libtorch for Vulkan backend support.
- **RCR changes:** Minimal from-scratch Bazel overlay (BUILD.bazel, MODULE.bazel) exposing header-only cc_library.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `webots`

- **Staged version(s):** `2025.0.0.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `2025.0.0.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Cyberbotics Webots open-source robot simulator and C/C++/Python controller libraries; exposed via @rosdistro//cc:webots for webots_ros2_driver.
- **RCR changes:** Massive from-scratch Bazel overlay (3075L across 8 BUILD.bazel files) building controller C/C++/Python libraries, Qt 6 GUI/robot windows, and simulator binaries (deps: assimp, freetype, glm, glu, libglvnd, ois, openal-soft, qtbase/qtdeclarative/qttools/qtwebsockets, stb, svox-pico), plus 1 patch (bazel_compat.patch) for relocatable WEBOTS_HOME/runfiles paths.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `websocketpp`

- **Staged version(s):** `0.8.2.bcr.1.rcr.0` | **Upstream BCR latest:** `0.8.2.bcr.6`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `0.8.2.bcr.1.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Adds boost_1_87_asio_io_context.patch for Boost 1.87+/Asio io_context compatibility; BCR 0.8.2.bcr.6 has no patches in source.json and no open BCR PR.
- **RCR changes:** Added boost_1_87_asio_io_context.patch and bumped rules_cc/zlib in MODULE.bazel.
- **Upstream status:** Not merged in BCR 0.8.2.bcr.6 (source.json has no patches at all, only overlay/BUILD.bazel with use_boost flag); no open BCR PR.

### `wxwidgets`

- **Staged version(s):** `3.3.4.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `3.3.4.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Cross-platform C++ GUI toolkit (built with Qt 6 backend); exposed via @rosdistro//cc:wxwidgets for mrpt_gui, mrpt_apps_gui, mrpt_libapps_gui, mrpt_examples_cpp, and mrpt_path_planning_apps.
- **RCR changes:** From-scratch Bazel overlay (827L across BUILD.bazel, wx_files.bzl, 3rdparty/pcre/BUILD.bazel, src/zlib/BUILD.bazel, static include/wx/setup.h) building wxWidgets cc_library targets on top of @qtbase and image/GL deps.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `xkbcommon-x11`

- **Staged version(s):** `1.9.2.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `1.9.2.rcr.0` (via `bcr_staging:qtbase@6.10.2.rcr.0`)
- **Why we carry it:** X11/XCB extension library of libxkbcommon (libxkbcommon-x11); required by bcr_staging:qtbase for XCB platform plugin keyboard handling.
- **RCR changes:** From-scratch Bazel overlay (BUILD.bazel, MODULE.bazel, config.h.in) reusing @xkbcommon//:xkbcommon_config_checks.bzl with rules_cc_autoconf (autoconf/autoconf_hdr) and building xkbcommon-x11 cc_library against @libxcb.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `xlink`

- **Staged version(s):** `0.5.0.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `0.5.0.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Luxonis XLink USB/PCIe host-device communication library for DepthAI/OAK cameras; exposed via @rosdistro//cc:xlink for depthai and depthai_ros_driver.
- **RCR changes:** From-scratch Bazel overlay (BUILD.bazel, MODULE.bazel, static include/XLink/XLinkExport.h) building XLink cc_library against @libusb.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `zbar`

- **Staged version(s):** `0.23.93.rcr.0` | **Upstream BCR latest:** Not in BCR
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `0.23.93.rcr.0` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Barcode and QR code scanning library; exposed via @rosdistro//cc:zbar for zbar_ros.
- **RCR changes:** From-scratch Bazel overlay (BUILD.bazel, static bazel/config.h) building libzbar cc_library against @libjpeg_turbo.
- **Upstream status:** Not yet submitted to BCR (no open PR found)

### `zenoh-c`

- **Staged version(s):** `1.8.0.bcr.1.rcr.0` | **Upstream BCR latest:** `1.10.1.bcr.2`
- **`lyrical.2026-10-05.rcr.2` `.rcr.` references:** `1.8.0.bcr.1.rcr.1` (via `rosdistro@lyrical.2026-10-05.rcr.13`)
- **Why we carry it:** Switches zenohc_static to rust_library + ring_core_archive + ring CFLAGS=-fno-lto for ThinLTO (--features=thin_lto); BCR 1.10.1.bcr.2 (PR #11768) fixed linkstatic via cc_import but still uses rust_static_library without the ThinLTO/ring_core fix, and no open BCR PR exists.
- **RCR changes:** Changed zenohc_static from rust_static_library to rust_library, added rust_build_script_archive/ring_core target in overlay/BUILD.bazel and features.bzl, and added crate.annotation(crate='ring', build_script_env={'CFLAGS': '-fno-lto'}) in MODULE.bazel for ThinLTO compatibility.
- **Upstream status:** Not merged: BCR PR #11768 (1.10.1.bcr.2) addressed linkstatic=True via cc_import, but still uses rust_static_library and lacks the ThinLTO rust_library + ring_core + CFLAGS=-fno-lto fix; no open BCR PR. Note: rosdistro@lyrical.2026-10-05.rcr.13 references 1.8.0.bcr.1.rcr.1.
