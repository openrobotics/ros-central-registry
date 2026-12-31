# Examples

This folder contains a collection of examples demonstrating how to use the RCR (ROS Central Registry) Bazel rules to generate interfaces and build ROS 2 nodes in multiple languages (C, C++, and Python).

## Overview

The examples showcase a full vertical slice of ROS 2 development with Bazel:
1. **Custom Message Definition**: Defining a custom ROS 2 message (`ExampleMessage`) that locally depends on standard ROS 2 messages (`sensor_msgs/CompressedImage` and `std_msgs/String`).
2. **Interface Generation**: Generating language-specific bindings for the custom message using:
   - `c_ros_library` for C language bindings
   - `cc_ros_library` for C++ language bindings
   - `py_ros_library` for Python language bindings
   - `cc_proto_ros_library` for generating Protobuf support from ROS files
3. **Node Implementation**: Implementing publisher and subscriber nodes to communicate using the generated custom message across different ROS 2 client libraries:
   - **C**: Using `rclc`
   - **C++**: Using `rclcpp`
   - **Python**: Using `rclpy`
4. **Protobuf Pipeline**: Demonstrating how to publish and subscribe using the Protobuf pipeline in C++, and how to use Python Protobuf bindings.

## Structure

- `msg/`: Contains the custom `ExampleMessage.msg` definition and the `ros_interface` Bazel target.
- `src/`: Contains the source code for all the publisher and subscriber nodes.
- `BUILD.bazel`: Contains the Bazel targets that tie everything together, generating the artifacts and building the binaries.

## Running the Examples

> [!IMPORTANT]
> All Bazel commands must be run from within the `examples/` directory.

You can run any of the publisher or subscriber nodes using standard Bazel commands. For instance, to start the C++ publisher:

```bash
bazel run //:example_ros_publisher_cc
```

And in another terminal, run a subscriber in a different language, such as Python:

```bash
bazel run //:example_ros_subscriber_py
```

Other available Bazel targets include:

- `//:example_ros_publisher_c`
- `//:example_ros_subscriber_c`
- `//:example_ros_publisher_cc`
- `//:example_ros_subscriber_cc`
- `//:example_ros_publisher_py`
- `//:example_ros_subscriber_py`

### Protobuf Pipeline Targets
- `//:example_proto_publisher_cc`
- `//:example_proto_subscriber_cc`
- `//:example_proto_py_export` (demonstrates importing the generated Python Protobuf bindings)

## Selecting the Middleware Implementation

By default, RCR compiles with a dynamic middleware selection (`--@rosdistro//:rmw=dynamic`). This builds `rmw_implementation` as a shared library that dynamically loads the RMW implementation specified by the `RMW_IMPLEMENTATION` environment variable at runtime.

You can override this compile-time setting to statically compile a specific RMW implementation directly into your nodes by passing the `--@rosdistro//:rmw` flag.

The supported middleware implementations are:
- `rmw_cyclonedds_cpp`
- `rmw_fastrtps_cpp`
- `rmw_fastrtps_dynamic_cpp`
- `rmw_zenoh_cpp`

> [!IMPORTANT]
> When compiling with a specific static middleware implementation (e.g., `--@rosdistro//:rmw=rmw_fastrtps_cpp`), you can configure Bazel to link client libraries, middleware, and typesupports statically by passing `--config static` (`--dynamic_mode=off`, plus a define Windows needs; see [`.bazelrc`](.bazelrc)). For example:
>
> ```bash
> bazel run //:example_ros_publisher_cc --@rosdistro//:rmw=rmw_cyclonedds_cpp --config static
> ```
>
> Doing so ensures that all client libraries, middleware implementations, and typesupport dependencies are linked statically.

To run it with Zenoh:

```bash
bazel run //:example_ros_publisher_cc --@rosdistro//:rmw=rmw_zenoh_cpp --config static
```

### Note on Zenoh

When using the Zenoh middleware (`rmw_zenoh_cpp`), your nodes will require a Zenoh router to communicate correctly. You can easily start a Zenoh router using its provided Bazel target:

```bash
bazel run @rmw_zenoh_cpp//:rmw_zenohd
```

Make sure to leave the router running in the background before starting your ROS 2 publisher and subscriber nodes.

# Cross-compiling for Jetson

We have existing profiles for Jetson boards...

| Platform | JetPack / Ubuntu | Constraint | Verified `CppCompile` sysroot |
| --- | --- | --- | --- |
| `jetson_xavier` | JetPack 5 / Ubuntu 20.04 | `@llvm//constraints/libc:gnu.2.31` | `glibc_headers_aarch64-linux-gnu.2.31` |
| `jetson_orin` | JetPack 6 / Ubuntu 22.04 | `@llvm//constraints/libc:gnu.2.35` | `glibc_headers_aarch64-linux-gnu.2.35` |
| `jetson_thor` | JetPack 7 / Ubuntu 24.04 | `@llvm//constraints/libc:gnu.2.39` | `glibc_headers_aarch64-linux-gnu.2.39` |

Here's how you statically cross-compile a publisher and subscriber for a Jetson Orin board:

```
# Cross-compile a portable publisher
bazel build --config portable --platforms //platforms:jetson_orin //:example_ros_publisher_cc

# Cross-compile a portable subscriber
bazel build --config portable --platforms //platforms:jetson_orin //:example_ros_subscriber_cc

# Send the publisher and subscriber to the board
scp bazel-bin/example_ros_subscriber_cc <board_uri>
scp bazel-bin/example_ros_subscriber_cc <board_uri>

# SSH into the board and run them ...
```