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

// The Media Foundation backend (src/mf) links mfuuid, Sensorsapi and
// PortableDeviceGuids for the GUIDs its headers declare. MinGW provides none
// of those libraries, so define the GUIDs here: with <initguid.h> included
// first, DEFINE_GUID emits (selectany) definitions instead of declarations.

#include <initguid.h>

#include <windows.h>

#include <ks.h>
#include <ksmedia.h>
#include <mfapi.h>
#include <mfidl.h>
#include <mfreadwrite.h>
#include <PortableDevice.h>
#include <sensors.h>
#include <Sensorsapi.h>

// MinGW declares these kernel streaming categories (DEFINE_GUIDEX) without
// any library defining them. Values from the Windows SDK's ks.h/ksmedia.h.
#pragma push_macro("KSCATEGORY_CAPTURE")
#pragma push_macro("KSCATEGORY_SENSOR_CAMERA")
#undef KSCATEGORY_CAPTURE
#undef KSCATEGORY_SENSOR_CAMERA
extern "C" const GUID KSCATEGORY_CAPTURE = {
  0x65E8773D, 0x8F56, 0x11D0, {0xA3, 0xB9, 0x00, 0xA0, 0xC9, 0x22, 0x31, 0x96}};
extern "C" const GUID KSCATEGORY_SENSOR_CAMERA = {
  0x24E552D7, 0x6523, 0x47F7, {0xA6, 0x47, 0xD3, 0x46, 0x5B, 0xF1, 0xF5, 0xCA}};
#pragma pop_macro("KSCATEGORY_SENSOR_CAMERA")
#pragma pop_macro("KSCATEGORY_CAPTURE")
