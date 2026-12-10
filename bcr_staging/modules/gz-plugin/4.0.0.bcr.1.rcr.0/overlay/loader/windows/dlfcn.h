// Copyright 2026 Open Source Robotics Foundation, Inc.
//
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at
//
//     http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
// See the License for the specific language governing permissions and
// limitations under the License.

// Minimal <dlfcn.h> shim for Windows (clang-mingw). gz-plugin's Loader.cc uses
// the POSIX dlopen/dlsym/dlclose/dlerror API unconditionally; Windows has no
// <dlfcn.h>, so this maps that surface onto the Win32 loader (LoadLibraryEx /
// GetProcAddress / FreeLibrary). Only the flags and functions Loader.cc
// actually references are provided. This header is placed on the loader
// target's include path on Windows only (see the staged BUILD patch), so on
// Linux/macOS the real system <dlfcn.h> is used instead.

#ifndef GZ_PLUGIN_LOADER_WINDOWS_DLFCN_H_
#define GZ_PLUGIN_LOADER_WINDOWS_DLFCN_H_

#ifdef _WIN32

#include <stdint.h>
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>

// POSIX dlopen() mode flags. Values are arbitrary distinct bits; only
// RTLD_NOLOAD changes behavior here (query-without-loading).
#define RTLD_LAZY 0x0001
#define RTLD_NOW 0x0002
#define RTLD_GLOBAL 0x0004
#define RTLD_LOCAL 0x0000
#define RTLD_NODELETE 0x1000
#define RTLD_NOLOAD 0x0008

static inline void *dlopen(const char *_filename, int _flags) {
  // dlopen(NULL) returns a handle to the main program.
  if (!_filename)
    return reinterpret_cast<void *>(GetModuleHandleW(NULL));

  if (_flags & RTLD_NOLOAD) {
    // Return an existing handle without changing the reference count,
    // mirroring dlopen(RTLD_NOLOAD).
    HMODULE handle = NULL;
    GetModuleHandleExA(
        GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT, _filename, &handle);
    return reinterpret_cast<void *>(handle);
  }

  return reinterpret_cast<void *>(LoadLibraryExA(_filename, NULL, 0));
}

static inline void *dlsym(void *_handle, const char *_name) {
  return reinterpret_cast<void *>(reinterpret_cast<uintptr_t>(
      GetProcAddress(reinterpret_cast<HMODULE>(_handle), _name)));
}

static inline int dlclose(void *_handle) {
  return FreeLibrary(reinterpret_cast<HMODULE>(_handle)) ? 0 : -1;
}

static inline char *dlerror(void) {
  static char buffer[256];
  DWORD err = GetLastError();
  if (err == 0)
    return NULL;
  DWORD n = FormatMessageA(
      FORMAT_MESSAGE_FROM_SYSTEM | FORMAT_MESSAGE_IGNORE_INSERTS, NULL, err, 0,
      buffer, sizeof(buffer), NULL);
  if (n == 0)
    return NULL;
  SetLastError(0);
  return buffer;
}

#endif  // _WIN32

#endif  // GZ_PLUGIN_LOADER_WINDOWS_DLFCN_H_
