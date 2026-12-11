---
name: update-dev-workspace
description: Build a ROS distribution with Bazel from upstream development branches using the distros/ dev workspace tooling - set up a workspace for a distribution and variant, fix Bazel files or code in place, roll the fixes up into recipes, and move repositories to newer upstream commits. Use this for anything under distros/ (recipes, rosdep proxy modules, layered .repos pins), and when CI or an agent job needs to re-pin, rebase, fix, test and open a pull request.
---

The dev workspace builds packages straight from the upstream development
branches pinned in `distros/<distro>/repos/*.repos`, plus the recipes in
`distros/<distro>/recipes/<repo>/` that make each repository build with Bazel.
Read `distros/README.md` for the design. This skill is the procedure; every
step is non-interactive and works the same for a person and an agent.

All commands run from the repository root.

## 1. Set up a workspace

```shell
bazel run //tools/dev:setup_workspace -- --distro lyrical --variant ros_core --report /tmp/setup.json
cd workspace_dev && bazel build --config=ros_core
```

- Variants are the layer names: `ros_core`, `ros_base`, `desktop`,
  `perception`, `simulation`, `desktop_full`, `rosdistro`.
- Each repository under `workspace_dev/src/` is a git clone on a local
  `rcr/<distro>` branch: the upstream pin, one `rcr: add Bazel files` commit,
  then one commit per recipe patch.
- Repositories the Bazel files need but the variant doesn't name (e.g. the
  protobuf type supports) are added automatically; those outside rosdistro
  are pinned in `distros/<distro>/repos/bazel.repos`.
- A package with no Bazel files yet is listed in the report. Seed its recipe
  from `./modules` with `bazel run //tools/dev:import_recipes -- --distro lyrical
  --repo <repo>`, then run `setup_workspace` again.
- The command exits non-zero if a patch doesn't apply or a clone needs
  attention; the report says which and why.

## 2. Fix things in place

Edit files in `workspace_dev/src/<repo>/` and build or test from
`workspace_dev/`. Follow the build-file principles in the `edit-module` skill
(no `@@` labels, explicit file lists, minimal deps, launch targets depend on
the nodes they launch, licences declared).

- **Third-party dependencies** use rosdep proxies: `@rosdep-<key>//:<target>`,
  never `@rosdistro//cc:<target>`. Proxies live in `distros/rosdep/` and are
  edited there directly (they are `local_path_override`s). To give a new
  `@rosdistro//cc` target a proxy, add it to `distros/rosdep/keys.yaml` and run
  `bazel run //tools/dev:generate_rosdep -- write`.
- **Compact dependency chains:** an `:ament_package` target may only appear in
  the `deps` of another `ament_package`. Use `:ament_index` (or the library
  target itself) everywhere else.
- **Upstream code fixes** go in their own commits with a clear message (and a
  link to the upstream pull request if there is one); each becomes a patch.
- **New Bazel files** don't need committing; anything that doesn't exist
  upstream is saved as overlay.

## 3. Roll the changes into recipes

```shell
bazel run //tools/dev:save_recipes -- --distro lyrical [--repo <repo> ...] --report /tmp/save.json
git diff distros/
```

- Uncommitted changes to upstream files are refused; commit them, or pass
  `--message "<pkg>: <what and why>"` to commit them in one go.
- A clone mid-`git am` or mid-rebase is refused until that finishes.

## 4. Move a repository to a newer upstream commit

```shell
bazel run //tools/dev:update_distros -- --distro lyrical --repo <repo>
bazel run //tools/dev:setup_workspace -- --distro lyrical --variant ros_core --rebase --repo <repo>
# resolve any conflict in workspace_dev/src/<repo> with `git rebase --continue` or `git am --continue`
bazel run //tools/dev:save_recipes -- --distro lyrical --repo <repo>
```

Then build and test the affected packages and everything that depends on them.
Commit the `.repos` change and the recipe change together: one commit, or one
pull request per upstream repository.

## 5. Check before committing or opening a pull request

```shell
bazel run //tools/dev:check_recipes -- --distro lyrical --apply   # every PIN matches and every recipe applies
bazel run //tools/dev:check_deps -- --distro lyrical              # no new compactness violations
bazel test //tools/dev/...
```

Then follow the `setup-pull-request` skill (sign-off, lint, PR template).

## Releases

The dev workspace is the source of truth; registry modules in `modules/` are
rendered from it for each rosdistro release (a release workspace at the
released commits, fixed in place, then `render_modules` in a pull request).
That tooling is planned, not built yet: see "Releases: rendering registry
modules" in `distros/README.md`. Until it exists, registry modules are still
patched with the `edit-module` workflow.

## Guard rails

- Never hand-edit `distros/<distro>/repos/*.repos` or `recipes/<repo>/PIN`;
  `update_distros` and `save_recipes` own them.
- Never edit files under `distros/<distro>/recipes/` directly; edit the clone
  and run `save_recipes`, so patches stay valid `git format-patch` output.
- `setup_workspace` never resets a clone with unsaved work unless given
  `--force`; don't pass `--force` unless the work is meant to be thrown away.
- `check_deps` tolerates the violations listed in
  `distros/<distro>/compactness_baseline.txt`. Fixing one means removing it
  (`--update-baseline`); never add entries to hide a new violation.
