# Getting started

This page goes from an empty folder to an installed program. It expects
`elisapkg` on your `PATH`; [installing elisapkg](installation.md) explains how.
If you built elisapkg yourself, run this first:

```sh
alias elisapkg="$ELISAPKG"
```

## Create a project and run it

```sh
elisapkg new hello
cd hello
elisapkg run
```

The last command builds the program and starts it, and it prints `Hello, world!`.
`new` wrote these files:

- `src/main.elisa` is the program. Its first line,
  `include "std:elisacore_runtime.elisa"`, brings in the standard library's `print`.
- `elisapkg.json` is the **manifest**. It names the package and lists what it builds
  and which packages it uses.
- `.gitignore` keeps `.elisapkg/` out of Git. That folder holds what elisapkg builds.

`new` also started a Git repository in `hello`, as `cargo new` does, unless the
folder was already inside one. Give `--vcs none` to start none.

`run` also wrote `elisapkg.lock`, the **lockfile**. It records exactly what the
project was built from, so that it builds the same way on another computer. elisapkg
keeps it up to date, and you never edit it.

Other commands you will use often:

| Command | What it does |
| --- | --- |
| `elisapkg check` | Looks for mistakes without building, which is faster |
| `elisapkg build` | Builds the program as `.elisapkg/build/hello`, or `hello.exe` on Windows |
| `elisapkg run --release` | Builds an optimized program and starts it |
| `elisapkg run -- one two` | Starts the program with the arguments `one` and `two` |

They work from any folder inside the project. To make a package of a folder that
already exists, run `elisapkg init` in it.

## Use a library

A library is a package that other packages call. Create one next to `hello`, and tell
`hello` to use it:

```sh
cd ..
elisapkg new greeting --lib
cd hello
elisapkg add --path ../greeting
```

The library's code is in `src/lib.elisa`, in a module named after the package:
`greeting` becomes `Greeting`, and `my-lib` would become `MyLib`. Your program can call
its public functions without an `include` line. Change `src/main.elisa` to this:

```elisa
include "std:elisacore_runtime.elisa"

def main() -> i64:
    print("Hello, world!")
    Greeting::add(2, 3) - 5
```

`elisapkg run` still prints the greeting. The program ends with the status that `main`
returns, here 0, which means that all went well.

A library can also come from a Git repository:

```sh
elisapkg add --git https://example.com/someone/parser.git
```

`elisapkg.json` then names the exact commit, so the library changes only when you run
`add` again. `elisapkg tree` shows every package your project uses, and
`elisapkg remove NAME` removes one.

## Test it

A test is a small program that passes when its `main` returns 0. `new --lib` wrote a
first one for `greeting` in `tests/main.elisa`. Run it:

```sh
cd ../greeting
elisapkg test
```

It ends with `test result: ok. 1 passed; 0 failed`. To add another test, write
`tests/zero.elisa`:

```elisa
include "../src/lib.elisa"

def main() -> i64:
    0 if Greeting::add(0, 0) == 0 else 1
```

Then list it under `targets` in `elisapkg.json`:

```json
{"name": "zero", "kind": "test", "entry": "tests/zero.elisa"}
```

`elisapkg test` now runs both, and `elisapkg test zero` runs only the new one.

## Build for the web

A `wasm` target compiles to WebAssembly, which a web page or Node.js runs. It is
linked by LLVM's `wasm-ld`; on macOS, `brew install lld` installs it. In `hello`,
write `src/web.elisa`:

```elisa
def add(a: i32, b: i32) -> i32:
    a + b

export fn add_wasm(a: i32, b: i32) -> i32 = add
```

`export fn` gives JavaScript the function `add` under the name `add_wasm`. List the
target under `targets` in `elisapkg.json`, and build it:

```json
{"name": "web", "kind": "wasm", "entry": "src/web.elisa"}
```

```sh
elisapkg build --wasm web
```

Beside `.elisapkg/build/web.wasm`, the build writes `web.mjs`, the JavaScript module
that loads it, with its TypeScript types in `web.d.ts`. From a script beside
`.elisapkg`:

```js
import load from "./.elisapkg/build/web.mjs";

const web = await load();
console.log(web.add_wasm(40, 2)); // 42
```

Node runs the script as it is. A browser runs it from a page served over HTTP, such
as one that `python3 -m http.server` serves, since it loads no modules from files.
`elisapkg build` builds the `wasm` targets with the others; `run` and `install` are
for programs only.

A project that is only a web page can start that way. `elisapkg new site --wasm`
writes `src/web.elisa` with one exported function, and an `index.html` that loads
the module and calls it. Build it, serve the folder, and open the page:

```sh
cd site
elisapkg build
python3 -m http.server
```

## Share the project

Commit everything that `.gitignore` does not leave out, including `elisapkg.lock`.
Somebody who clones the project runs:

```sh
elisapkg fetch
elisapkg run
```

`fetch` downloads the packages that come from Git. elisapkg never downloads anything
during a build, so a project without such packages does not need it. A library added
with `--path` has to be in the same place on the other computer too.

## Install the program

This builds an optimized `hello` and installs it as a command:

```sh
cd ../hello
elisapkg install --path .
hello
elisapkg uninstall hello
```

Programs go to `~/.elisapkg/bin`, which on Windows is in your user folder. If that
folder is not on your `PATH`, `install` says how to add it. `--root FOLDER` installs
somewhere else; give `uninstall` the same folder.

## Make a package archive

```sh
elisapkg package --list
elisapkg package
```

The first command lists the files that a release would hold, and the second writes
them to `.elisapkg/package.tar`. Nothing is uploaded. Add a `description` and a
`license` under `package` in `elisapkg.json` first; `package` warns when they are missing.
A registry signs the description with the release, and `search` and `info` show it.

## Work on several packages at once

A workspace groups packages that are developed together. Put an `elisapkg-workspace.json` next to them:

```json
{"schema-version": 1, "members": ["app", "util"]}
```

`elisapkg new` and `elisapkg init` inside a workspace add the new package to that list.
So a workspace can start with an empty list, `{"schema-version": 1, "members": []}`,
and `elisapkg new app` in its folder fills it.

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

Each member is an ordinary package with its own `elisapkg.json` and `elisapkg.lock`. A note on standard error names each member before its output. The command stops at the first member that fails and exits with that member's status. `metadata` there describes every member in one JSON document. `run`, `install` and `publish` name one package, so they don't accept `--workspace`. In the workspace's own directory, `run` uses the one member that has a program, or the member whose program `--bin NAME` names; `add` and `remove` edit one manifest, so choose it with `-p`, and `update` accepts `--workspace` only without package names.

The [command reference](commands.md) describes every command, and
[the manifest reference](manifest.md) every field of `elisapkg.json`.
