# Copyright 2026 Open Source Robotics Foundation, Inc.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Build-time enforcement that `ament_package` targets stay at the edge of the graph.

An `ament_package` bundles *everything* a ROS package exports -- including
every transitive dependency's `ament_package` -- for downstream install trees
(see ament_package.bzl). If an ordinary build target (a `cc_library`,
`cc_binary`, `py_binary`, test, launch target, ...) references one, that
whole bundle leaks into the target's link line or runfiles, and with it any
GPL/LGPL-licensed code that the target itself never asked for.

So `ament_package` targets may only be referenced from the `deps` attribute of
another `ament_package` (plus the two packaging-only consumers that exist to
turn them into tarballs: the `:tar` the `ament_package` macro declares next to
each one, and `ament_underlay`). Anything else should depend on the package's
`:ament_index` (as `data`) or on its library/binary targets directly.

`ament_package_check_aspect` checks this for every target it reaches. Apply it
to a build with

    build --aspects=@rosdistro//ament:ament_package_check.bzl%ament_package_check_aspect

and it propagates along every attribute, failing analysis at the first
offending edge.
"""

load(":providers.bzl", "AmentPackageInfo")

# Rule kind -> attributes that are allowed to reference `ament_package`s.
_ALLOWED_ATTRS = {
    "ament_package_rule": ["deps"],
    "ament_underlay_files": ["deps"],
}

# Packaging rules that may reference an `ament_package` declared in their own
# Bazel package (the `:tar` the `ament_package` macro declares next to it).
_SAME_PACKAGE_ALLOWED_ATTRS = {
    "pkg_tar_impl": ["srcs"],
}

def _targets(value):
    """Yields every Target held by an attribute value, whatever its shape."""
    if type(value) == "Target":
        return [value]
    if type(value) == "list":
        return [v for v in value if type(v) == "Target"]
    if type(value) == "dict":
        return [k for k in value.keys() if type(k) == "Target"] + \
               [v for v in value.values() if type(v) == "Target"]
    return []

def _same_package(a, b):
    return a.repo_name == b.repo_name and a.package == b.package

def _ament_package_check_aspect_impl(target, ctx):
    kind = ctx.rule.kind
    allowed = _ALLOWED_ATTRS.get(kind, [])
    same_package_allowed = _SAME_PACKAGE_ALLOWED_ATTRS.get(kind, [])
    violations = []
    for attr_name in dir(ctx.rule.attr):
        if attr_name in allowed:
            continue
        for dep in _targets(getattr(ctx.rule.attr, attr_name)):
            if AmentPackageInfo not in dep:
                continue
            if attr_name in same_package_allowed and _same_package(dep.label, target.label):
                continue
            violations.append("  {} = [{}]".format(attr_name, dep.label))
    if violations:
        fail((
            "{label} ({kind}) references ament_package target(s):\n{violations}\n" +
            "ament_package targets may only be listed in the `deps` of another " +
            "ament_package; referencing one from any other target pulls the whole " +
            "transitive package bundle (and its GPL/LGPL code) into it. Depend on " +
            "the package's :ament_index (as data) or on its library/binary targets " +
            "instead."
        ).format(
            label = target.label,
            kind = kind,
            violations = "\n".join(violations),
        ))
    return []

ament_package_check_aspect = aspect(
    implementation = _ament_package_check_aspect_impl,
    attr_aspects = ["*"],
    doc = "Fails the build if any target references an ament_package other than " +
          "through another ament_package's `deps`.",
)
