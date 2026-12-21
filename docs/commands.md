# Command reference

`elisapkg help` lists every command, and `elisapkg help COMMAND` shows the
options of one. This page groups the commands by what you want to do.

## Commands

| I want to… | Command | What it does |
| --- | --- | --- |
| Start a package | `new app`, or `init` in a folder that exists | Writes `elisapkg.json`, `src/main.elisa` and a `.gitignore` that leaves out `.elisapkg/`. `--lib` makes a library with a first test instead, and `--wasm` a WebAssembly module at `src/web.elisa` with an `index.html` that loads it. As with Cargo, a Git repository is started in the folder unless it is already inside one; `--vcs none` starts none. |
| Add a registry package | `add json-lite` | Adds the newest stable release that is not yanked as `^VERSION`. Give `--version RANGE` to choose the range yourself. `add json-lite text-tools@^2.0.0` adds several at once, or none if one fails. |
| Add a sibling library | `add --path ../my-lib` | Adds a local dependency under the name in its manifest; `add my-lib --path ../my-lib` also checks that name. The path starts where you run the command; `elisapkg.json` stores it relative to the project. Local dependency builds require exactly one library target per dependency. |
| Add a package from a Git repository | `add --git https://example.com/me/util.git --tag v1.0.0` | Downloads the repository with your `git` and adds the package in it, at the exact commit the tag names now. Use `--branch` or `--rev COMMIT` instead, or none of them for the newest commit. If the repository holds several packages, name one: `add util --git URL`. Run it again to move to a newer commit. See [Git dependencies](manifest.md#git-dependencies). |
| Use a library only in tests | `add --path ../my-probe --dev` | Adds it to `dev-dependencies`, locks it with the other dependencies, compiles it into `test` targets, and leaves it out of `bin` and `lib` builds. Those who use your package never need them. |
| Remove a dependency | `remove my-lib` | Removes it from `dependencies` or `dev-dependencies` and resolves the lockfile again. With `--dev`, as in Cargo, every name must be a dev-dependency. |
| Update the lockfile | `update`, or `update json-lite` for one package | Resolves every locked dependency again, or only the named one and what it needs, then lists each package it updated, added or removed. `update --dry-run` only shows what would change. A package from Git stays at its commit, and `update` shows the `add --git` command that moves it. |
| Review dependency selections | `tree` or `why my-lib` | Updates `elisapkg.lock` if needed, as `build` does, then draws the locked packages as a tree, each under the packages that declare it, with its source; or prints the chain of dependencies that brings a package in, such as `app -> http -> url`. Registry packages are nested once `fetch` has cached their metadata; until then they are listed under the root as `indirect`. Dev-dependencies are marked `dev`. `tree --depth 1` draws only the direct dependencies. `tree --json` gives each package's version, its source, and the names of its dependencies, or `null` while a registry package's metadata is not cached. |
| Find a registry package | `search json` | Lists the registry packages whose names contain `json`, each with its newest stable release, as `name = "1.2.0"`, followed by the start of the description that release gives, as `# A JSON parser`. A name is listed only when its signed index verifies; a note counts the ones left out. It needs no project. |
| See a package's releases | `info json-lite` | Lists the versions in its signed index, newest first, and marks yanked releases and prereleases. The newest stable release's description comes first. It needs no project. |
| Find newer releases | `outdated` | Lists locked registry packages whose signed index has a newer stable release that is not yanked. It changes nothing. `update NAME` moves to the newest release your version requirement allows; for a newer one, change the requirement in `elisapkg.json` first. |
| Check a committed lockfile | `resolve --frozen` | Verifies the lockfile without rewriting it. |
| Verify locked dependencies | `fetch --locked` | Without `--locked` or `--frozen`, first writes a missing `elisapkg.lock`, or updates one that locks only local and Git packages, as `build` does. Checks local sources, downloads missing Git dependencies, and verifies signed releases from the configured file-backed registry. Use `fetch --offline` to check cached registry releases. Builds use only fetched releases and never contact the registry. |
| Describe the project to a tool | `metadata` | Prints the project's folder, package fields, targets and dependencies as one line of JSON. In a workspace's own directory it describes every member, as `{"workspace": {"root": ..., "members": [{"path": "app", ...}]}}`. |
| Build everything | `build`, or `build --all-targets` to include tests | Builds every `bin`, `lib` and `wasm` target in manifest order, stopping at the first failure. Name one target with `--bin`, `--lib`, `--test` or `--wasm`. |
| Build for the web | `build --wasm web` | Builds the `wasm` target `web` into `.elisapkg/build/web.wasm`, with `web.mjs`, the JavaScript module that loads it, and its TypeScript types. Needs LLVM's `wasm-ld`; see [Build for the web](getting-started.md#build-for-the-web). |
| Check without building | `check`, or `check --all-targets` to include tests | Type-checks and verifies the same targets `build` would compile, in the build sandbox. It writes no artifact, and skips a target that already passed a check or a build unchanged. |
| Build and run a program | `run`, or `run --bin app -- ARGS` | Builds the default binary target, then runs it in the directory you ran `elisapkg` from, passing the arguments after `--`. The command exits with the program's status, and says so on standard error when it is not 0. |
| Build a release binary | `build --bin app --release` | Places the binary under `.elisapkg/build/release/`. |
| Run the tests | `test`, or `test app-tests` for one | Builds and runs every test target declared in the manifest, or only those named after `test`, printing `test NAME ... ok` for each, or `FAILED` with its exit status or `(did not build)`, then `test result: ok. 2 passed; 0 failed`. A failing target does not stop the others, and the command exits with the first failure's status. |
| Install a local binary | `install --local`, or `install --local --bin app` for one of several | Builds the first `bin` target, or the named one, and installs it under `$HOME/.elisapkg/bin` by default. The program gets the target's name and is a release build; `--profile debug` installs a debug build. `install --path PATH` installs the project at PATH. `--root PATH` installs into `PATH/bin` instead. Installing again replaces the earlier version. |
| Install a program from a Git repository | `install --git https://example.com/me/tool.git` | Downloads the repository with your `git`, builds its program and installs it as `install --local` does. Choose the commit with `--tag`, `--branch` or `--rev COMMIT`; without them, it is the newest. If the repository holds several packages, name one: `install tool --git URL`. Run it again to get a newer version. |
| List installed binaries | `install --list` | Shows each installed program with its version and path. Add `--root PATH` for programs installed there. |
| Remove that installation | `uninstall app` | Removes the binary only if it matches its installation receipt. Needs the same `--root PATH` it was installed with. |
| Use the Elisa agent | `agent install`, then `agent ARGS` | Installs a released Elisa agent core, or with `agent link PATH` uses a local checkout, and runs its `elisa-agent` command. See [the elisapkg home](elisapkg-home.md#the-elisa-agent). |
| Manage compilers | `toolchain link NAME PATH`, `toolchain list`, `toolchain default NAME` | Registers Elisa compiler checkouts and picks the one builds use, like `rustup`. See [toolchains](toolchains.md). |
| Check a signed registry | `registry trust NAME ROOT`, `registry check NAME FOLDER [PACKAGE...]` | Verifies a copy of a signed registry in a folder, with its packages. Nothing is downloaded. See [the TUF profile](tuf-profile.md). |
| Use packages from a signed registry | `registry trust primary ROOT`, then `add`, `fetch` and `build` | Reads the copy in the folder that `ELISAPKG_REGISTRY_DIR` names, and checks every signature, also in each later build. See [the guide](using-a-signed-registry.md). |
| Prepare a signed release | `registry release NAME FOLDER ARCHIVE OUTPUT`, then `registry sign` | Writes the exact bytes that a publisher signs, and adds the signature. `registry yank`, `unyank` and `revoke` change an earlier release. elisapkg never sees the private key and uploads nothing. See [the guide](publishing-to-a-signed-registry.md). |
| Create a signed registry | `registry create`, `registry targets NAME FOLDER OUTPUT PACKAGE KEY` | Prepares a root file from the public keys of its roles, and lists packages with the keys that may publish them. See [the guide](running-a-signed-registry.md). |
| Change the keys of a signed registry | `registry add-key`, `registry remove-key`, `registry root` | Replaces the key of a role or a package without a moment in which clients refuse the registry, and renews the root file. |
| Remove a package from a signed registry | `registry remove NAME FOLDER OUTPUT PACKAGE` | Hides every release of the package. The name stays protected: only a key that signed its releases can bring it back. |
| Run a signed registry | `registry snapshot`, `registry timestamp`, then `registry update` | Accepts signed releases into a registry in a folder, and renews its files before they expire. An update is checked as a whole before anything is stored. See [the guide](running-a-signed-registry.md). |
| Diagnose the setup | `doctor` | Shows the elisapkg home and whether its installed programs are on `PATH` (and, if not, the line that adds them), which compiler builds select, which build sandbox this host provides, and which `wasm-ld` links `wasm` targets. Exits with status 7 when builds have no compiler they can use; a missing `wasm-ld` does not change the status. |
| Check the project's cache | `cache verify` | Checks the cached verification records. |
| Remove unused files from the cache | `cache gc`, or `cache gc --dry-run` | Removes the downloaded and packaged archives in `.elisapkg/cache` that neither `elisapkg.lock` nor the current package uses, and the sources of Git commits that the lockfile does not name. With `--dry-run`, only lists them. |
| Remove generated build outputs | `clean` | Removes known local build and package outputs and extracted registry releases, or says there is nothing to clean; the verified download cache is kept. |
| Complete commands in the shell | `completions bash` | Prints a completion script for bash, zsh or fish; `elisapkg help completions` says where each shell loads it from. |
| Check release inputs | `publish --dry-run` | Validates release inputs and deterministic archive contents without uploading. |

## Choosing the project

Run project commands from anywhere inside a project. elisapkg looks for
`elisapkg.json` in the current directory, then in each parent, and stops at a
workspace or at a directory that other users can write to.
`--manifest-path PATH` selects another project by its directory or its
`elisapkg.json`. In a [workspace](getting-started.md#work-on-several-packages-at-once),
`-p NAME` selects one package by its name, and `--workspace` runs a command in
all of them. In the workspace's own directory, `build`, `test` and the other
commands that fit every package do so without `--workspace`, and `run` starts
the program of the one member that has a program, or the one `--bin NAME` names.

## Messages and output

- A failure prints an `error:` line that says why, usually with what to do next.
  A misspelled command gets a suggestion.
- Progress lines such as `built …` go to standard error, so standard output holds
  only a command's result or, for `run`, the program's own output.
- Labels such as `error:` are colored in a terminal. `--color always|never`
  overrides that, and `NO_COLOR` turns colors off.
- Compiler messages about code outside your project are hidden, unless a failed
  compile has no message about your own code. `--verbose` shows them, with the
  target, compiler files and sandbox a build uses.

## Using elisapkg in scripts

`--json` prints one JSON document with a `"schema-version"`
field instead of text. It works with `check-manifest`, `info`, `metadata`,
`outdated`, `publish --dry-run`, `resolve`, `search`, `tree` and `why`; other
commands reject it rather than print text a script would fail to parse.

elisapkg uses exit status `0` for success, `2` for usage errors
(including a project command run outside any project, and an invalid
`elisapkg.json`),
`3` for resolution failures, `4` for source failures, `5` for verification or
security failures, `6` for build failures, `7` for operation failures, and
`130` for cancellation. Once a program starts through `run` or `test`, a
normal exit returns the program's status, and a program stopped by a signal
returns 128 plus the signal number, such as `139` for a segmentation fault.
