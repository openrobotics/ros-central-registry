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

#include <filesystem>
#include <fstream>
#include <memory>
#include <string>

#include <gtest/gtest.h>

#include "rules_cc/cc/runfiles/runfiles.h"

using rules_cc::cc::runfiles::Runfiles;

class AmentIndexCcTest : public ::testing::TestWithParam<std::string> {
 protected:
  void SetUp() override {
    std::string error;
    runfiles_.reset(Runfiles::CreateForTest(&error));
    ASSERT_NE(runfiles_, nullptr) << error;
  }

  bool Exists(const std::string& path) const {
    return std::filesystem::exists(runfiles_->Rlocation("_main/" + path));
  }

  std::unique_ptr<Runfiles> runfiles_;
};

TEST_P(AmentIndexCcTest, RegistersInterfacePackage) {
  const std::string package = GetParam();
  EXPECT_TRUE(Exists("share/ament_index/resource_index/packages/" + package));
  EXPECT_TRUE(Exists("share/ament_index/resource_index/rosidl_interfaces/" + package));
  EXPECT_TRUE(Exists("share/" + package + "/package.xml"));
}

TEST_P(AmentIndexCcTest, LibrariesFollowLinkMode) {
  const std::string library = "lib/lib" + GetParam() + "__rosidl_typesupport_cpp.so";
#ifdef STATIC_LINKING
  EXPECT_FALSE(Exists(library));
#else
  EXPECT_TRUE(Exists(library));
#endif
}

TEST_P(AmentIndexCcTest, InstallsInterfaceDefinitions) {
  const std::string package = GetParam();
  std::ifstream marker(
      runfiles_->Rlocation("_main/share/ament_index/resource_index/rosidl_interfaces/" + package));
  ASSERT_TRUE(marker.is_open());
  int definitions = 0;
  for (std::string line; std::getline(marker, line);) {
    if (!line.empty()) {
      EXPECT_TRUE(Exists("share/" + package + "/" + line)) << line;
      ++definitions;
    }
  }
  EXPECT_GT(definitions, 0);
}

INSTANTIATE_TEST_SUITE_P(InterfacePackages, AmentIndexCcTest,
                         ::testing::Values("base_msgs", "derived_msgs"));
