# Getting started

This page goes from an empty folder to an installed program. It expects
`elisapkg` on your `PATH`; [installing elisapkg](installation.md) explains how.
If you built elisapkg yourself, run this first:

```sh
alias elisapkg="$ELISAPKG"
```

## Create and inspect a project

Pick an unused directory name. Run these commands from a directory where you want to create the project.

```sh
elisapkg new hello
cd hello
elisapkg check-manifest
elisapkg resolve
elisapkg resolve --frozen
elisapkg tree
```

- `src/main.elisa` is the starter program. `elisapkg run` builds it and prints `Hello, world!` through the standard library's `print`, which its first line, `include "std:elisacore_runtime.elisa"`, brings in.
- `elisapkg.json` is the **manifest**. It describes the package, targets, and dependencies you want. Add a `description` and a `license` under `package` before you publish; `package` and `publish --dry-run` warn when they are missing.
- `elisapkg.lock` is the **lockfile**. It records the resolved inputs. Commit it alongside the manifest. After an intentional input change, run `resolve` and review the lockfile diff.
- `.elisapkg/` holds generated state and artifacts. `new` and `init` write a `.gitignore` that excludes it, unless the directory already has one.

`new` creates the directory, and `init` creates a package in a directory that already exists, the current one by default. The package and its binary target are named after the directory, `hello`; `--name NAME` chooses another name, and `--lib` creates a library in `src/lib.elisa` instead, with a first test in `tests/main.elisa` that `elisapkg test` runs. Like `cargo init`, `init` keeps an existing `src/main.elisa` or `src/lib.elisa` as the package's entry, and makes a library of a directory that has only `src/lib.elisa`. A name starts with a lowercase letter and has lowercase letters, digits and single hyphens.

## Build and run

```sh
elisapkg build --bin hello
elisapkg run --bin hello --
```

The default build produces `.elisapkg/build/hello`, or `hello.exe` on Windows. Put program arguments after `--`. Run `elisapkg doctor` to see which build sandbox this host provides.

Like Cargo, elisapkg finds the project from any directory inside it: it looks for `elisapkg.json` in the current directory, then in each parent. It stops at a directory that another user owns or can write to, such as `/tmp`, so a manifest placed there by someone else is never used. `run` starts the program in the directory you ran it from.

## Use a library

A library is a package whose `src/lib.elisa` holds a module named after the package, in CamelCase: `greeting` becomes `Greeting`. Create one next to `hello` and add it as a local dependency:

```sh
cd ..
elisapkg new greeting --lib
cd hello
elisapkg add --path ../greeting
```

A dependency's public functions are available in your code without an `include` line. Change `src/main.elisa` to call the library's `add`:

```elisa
include "std:elisacore_runtime.elisa"

def main() -> i64:
    print("Hello, world!")
    Greeting::add(2, 3) - 5
```

`elisapkg run` prints the greeting and exits with status 0, the value `main` returns. `include "std:..."` names a file of the Elisa standard library, here the core runtime with `print`.

## Preview and create a package archive

```sh
elisapkg package --list
elisapkg package
elisapkg cache verify
```

The preview shows which source files will ship. Packaging writes `.elisapkg/package.tar` and a verification receipt. Creating the archive does not compile or upload it.

## Install and remove a local binary

From the example project directory, install the program into a folder of its own with `--root`, run it, and remove it again.

```sh
elisapkg install --local --bin hello --root "$HOME/.elisapkg-example"
"$HOME/.elisapkg-example/bin/hello"
elisapkg uninstall hello --root "$HOME/.elisapkg-example"
```

A program is installed under the name of its `bin` target, so a package with several programs can have them all installed. Without `--root`, the binary goes under `$HOME/.elisapkg/bin` in the [elisapkg home](elisapkg-home.md). On Windows, that is in your user folder, `%USERPROFILE%`. Use the full path to run it if that directory is missing from your `PATH`. Give `uninstall` the same `--root` so it can find the receipt and check that the installed file still matches.

## Work on several packages at once

A workspace groups packages that are developed together. Put an `elisapkg-workspace.json` next to them:

```json
{"schema-version": 1, "members": ["app", "util"]}
```

`elisapkg new` and `elisapkg init` inside a workspace add the new package to that list.

To work on one package from anywhere in the workspace, name it with `-p`:

```sh
elisapkg run -p app
```

In the workspace's own directory, commands such as `build`, `check`, `test` and `clean` run in every member, in the listed order:

```sh
elisapkg build
elisapkg test
```

Inside a member, the same commands work on that member. Add `--workspace` there to run them in every member.

Each member is an ordinary package with its own `elisapkg.json` and `elisapkg.lock`. A note on standard error names each member before its output. The command stops at the first member that fails and exits with that member's status. `run`, `install`, `uninstall` and `publish` name one package, so they don't accept `--workspace`; `add` and `remove` edit one manifest, so choose it with `-p`, and `update` accepts `--workspace` only without package names.

The [command reference](commands.md) describes every command, and
[the manifest reference](manifest.md) every field of `elisapkg.json`.
