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

// MinGW-w64 ships no ATL. The Media Foundation backend (src/mf) only uses
// ATL's CComPtr, so this provides the subset of it that those sources use:
// construction and assignment from T* (NULL, nullptr) / CComPtr, ->, & (for out
// parameters), the public `p` member, conversion to T* and Release().

#ifndef LIBREALSENSE_MINGW_ATLCOMCLI_H
#define LIBREALSENSE_MINGW_ATLCOMCLI_H

#include <windows.h>
#include <unknwn.h>

#include <cstddef>
#include <memory>
#include <string>

template <class T>
class CComPtr
{
public:
  CComPtr() noexcept : p(nullptr) {}
  CComPtr(T * other) noexcept : p(other)  // NOLINT
  {
    if (p) {
      p->AddRef();
    }
  }
  CComPtr(const CComPtr & other) noexcept : CComPtr(other.p) {}
  CComPtr(CComPtr && other) noexcept : p(other.p) {other.p = nullptr;}
  ~CComPtr() {Release();}

  CComPtr & operator=(T * other) noexcept
  {
    if (other) {
      other->AddRef();
    }
    Release();
    p = other;
    return *this;
  }
  CComPtr & operator=(const CComPtr & other) noexcept {return *this = other.p;}
  CComPtr & operator=(CComPtr && other) noexcept
  {
    if (this != std::addressof(other)) {
      Release();
      p = other.p;
      other.p = nullptr;
    }
    return *this;
  }

  operator T *() const noexcept {return p;}  // NOLINT
  T & operator*() const noexcept {return *p;}
  T * operator->() const noexcept {return p;}
  // Like ATL's, for out parameters: the pointer must be empty.
  T ** operator&() noexcept {return &p;}  // NOLINT
  bool operator!() const noexcept {return p == nullptr;}

  void Release() noexcept
  {
    T * tmp = p;
    if (tmp) {
      p = nullptr;
      tmp->Release();
    }
  }

  T * Detach() noexcept
  {
    T * tmp = p;
    p = nullptr;
    return tmp;
  }

  T * p;
};

// ATL's CW2A (from <atlconv.h>, which ATL headers pull in): converts a wide
// string to the ANSI code page for the lifetime of the object.
class CW2A
{
public:
  CW2A(LPCWSTR wide)  // NOLINT
  {
    if (wide) {
      const int size = WideCharToMultiByte(CP_ACP, 0, wide, -1, nullptr, 0, nullptr, nullptr);
      if (size > 0) {
        str_.resize(static_cast<size_t>(size));
        WideCharToMultiByte(CP_ACP, 0, wide, -1, &str_[0], size, nullptr, nullptr);
        str_.resize(static_cast<size_t>(size - 1));
      }
    }
  }
  operator const char *() const noexcept {return str_.c_str();}  // NOLINT

private:
  std::string str_;
};

#endif  // LIBREALSENSE_MINGW_ATLCOMCLI_H
