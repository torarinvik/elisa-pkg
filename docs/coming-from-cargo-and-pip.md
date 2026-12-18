# Coming from Cargo or pip

elisapkg follows Cargo's model: a manifest, a lockfile, named targets and
commands that resolve, build and run in one step. This page maps the Cargo and
pip commands you know to elisapkg, then lists what works differently and what
elisapkg does not do yet.

## Commands

| Task | Cargo | pip | elisapkg |
| --- | --- | --- | --- |
| Create a project in a new directory | `cargo new app` | — | `elisapkg new app` |
| Create a project here | `cargo init` | — | `elisapkg init` |
| Add a dependency | `cargo add name` | `pip install name` | `elisapkg add name` (newest release) or `add name@^1.2.0` |
| Add a local dependency | `cargo add --path ../lib` | `pip install -e ../lib` | `elisapkg add --path ../lib` |
| Add a dependency from Git | `cargo add --git URL --tag v1` | `pip install git+URL@v1` | `elisapkg add --git URL --tag v1` |
| Add a test-only dependency | `cargo add --dev name` | — | `elisapkg add name --dev` |
| Remove a dependency | `cargo remove name` | `pip uninstall name` | `elisapkg remove name` |
| Update the lockfile | `cargo update [-p name]` | — | `elisapkg update [name...] [--dry-run]` |
| Write the lockfile only | `cargo generate-lockfile` | `pip freeze > requirements.txt` | `elisapkg resolve` |
| Download dependencies | `cargo fetch` | `pip download` | `elisapkg fetch` |
| Show the dependency graph | `cargo tree` | `pipdeptree` | `elisapkg tree` |
| Why is a package locked | `cargo tree -i name` | — | `elisapkg why name` |
| Newer releases available | `cargo outdated` (plugin) | `pip list --outdated` | `elisapkg outdated` |
| Search the registry | `cargo search q` | — | `elisapkg search q` |
| Show a package's versions | `cargo info name` | `pip index versions name` | `elisapkg info name` |
| Machine-readable metadata | `cargo metadata` | `pip inspect` | `elisapkg metadata` |
| Type-check without building | `cargo check` | — | `elisapkg check` |
| Build | `cargo build [--release]` | — | `elisapkg build [--release]` |
| Build every target | `cargo build --all-targets` | — | `elisapkg build --all-targets` |
| Build and run | `cargo run [-- args]` | — | `elisapkg run [-- args]` |
| Run tests | `cargo test` | `pytest` | `elisapkg test` |
| Run one test program | `cargo test --test name` | `pytest tests/test_name.py` | `elisapkg test name` |
| Remove build outputs | `cargo clean` | — | `elisapkg clean` |
| Remove unused downloads | `cargo clean gc` (unstable) | `pip cache purge` | `elisapkg cache gc`, for one project |
| Package a release | `cargo package [--list]` | `python -m build` | `elisapkg package [--list]` |
| Check a release before publishing | `cargo publish --dry-run` | `twine check` | `elisapkg publish --dry-run` |
| Install a program | `cargo install --path .` | `pip install .` | `elisapkg install --path .` |
| Install into another folder | `cargo install --path . --root dir` | `pip install --prefix dir .` | `elisapkg install --path . --root dir` |
| Uninstall a program | `cargo uninstall name` | `pip uninstall name` | `elisapkg uninstall name` |
| List installed programs | `cargo install --list` | `pip list` | `elisapkg install --list` |
| Manage compilers | `rustup` | — | `elisapkg toolchain` |
| Diagnose the setup | — | `pip debug` | `elisapkg doctor` |
| Shell completions | `rustup completions` | `pip completion` | `elisapkg completions bash\|zsh\|fish` |

Shared options work as in Cargo: `--manifest-path`, `--locked`, `--offline`,
`--frozen`, `--quiet`, `--verbose`, `--color`, `--workspace` and `--package` (`-p`),
except that `update` takes no `-p`. The short forms `-q`, `-v` and `-r` (for `--release`) work too, as do `b`, `c`, `r` and
`t` for `build`, `check`, `run` and `test`. An option's value may follow a space
or an equals sign: `--bin app` or `--bin=app`. `--quiet`,
`--verbose` and `--color` may come before the command, as in
`elisapkg -q build`. Misspelled commands and options get a "did you mean"
suggestion, and commands elisapkg names differently, such as `pip list` or
`pip freeze`, point to the one to use. As with Cargo, commands work from any
directory inside a project.

## Concepts

- **Manifest.** `elisapkg.json` is the `Cargo.toml` equivalent: package name and
  version, `targets` (each `bin`, `lib` or `test`, like Cargo's `[[bin]]`,
  `[lib]` and `[[test]]`), `dependencies` and `dev-dependencies`. See
  [the manifest](manifest.md).
- **Lockfile.** `elisapkg.lock` is always written and should be committed, for
  libraries as well as programs. It records exact versions and the digests of
  every source, so a changed dependency fails `--locked` builds instead of
  being picked up silently. See [the lockfile](lockfile.md).
- **Profiles.** `debug` and `release`, selected with `--profile` or
  `--release`. Outputs go to `.elisapkg/build/` and
  `.elisapkg/build/release/`, like `target/debug` and `target/release`.
- **Using a dependency.** A library's `src/lib.elisa` holds a module named
  after the package in CamelCase, so the `my-lib` package is `MyLib`. Call its
  public functions as `MyLib::add(1, 2)`, with no `use` or `import` line. The
  standard library comes in with `include "std:elisacore_runtime.elisa"`,
  which provides `print`.
- **Workspaces.** `elisapkg-workspace.json` lists member packages, and `new` and
  `init` add to the list. `--workspace` runs a command in each member, and
  `-p NAME` in one. In the workspace's own directory, `build`, `test` and similar
  commands cover every member, as in Cargo, and `metadata` describes them all.
- **Version requirements.** SemVer ranges: `^1.2.0` allows compatible
  updates, `~1.2.0` allows patch updates, and comparators such as
  `>=1.0.0, <2.0.0` give explicit bounds. Unlike Cargo, a bare `1.2.0` means
  exactly that version, as `=1.2.0` does in Cargo; write `^1.2.0` for Cargo's
  default.

## What works differently

- **Every build runs in a sandbox.** The compiler runs without network access
  and can read only private copies of the sources it was given, checked
  against the lockfile. There are no build scripts (`build.rs`) or procedural
  macros, so building a dependency never runs its code. See
  [security](security.md).
- **Registry releases are signed, and builds never download.** `fetch`
  verifies each release's signed metadata and archive digest and caches it.
  `build`, `run`, `test` and `install` then use only what `fetch` verified and
  stop with "run `elisapkg fetch`" when something is missing, like
  `cargo build --offline` would.
- **Package names are unique in a project.** A local package and a registry
  package may not share a name, not even deep in the graph.
- **A Git dependency is one commit.** `add --git` looks up the branch or tag once
  and writes the commit to `elisapkg.json`, so `update` does not move it. Run
  the same `add` command again to do that. See
  [Git dependencies](manifest.md#git-dependencies).
- **`install` builds from sources**: the current project, `--path PATH` or
  `--git URL`. Installing a program by name (`cargo install name`) needs a network registry.

## Not available yet

| Cargo or pip feature | Status |
| --- | --- |
| Network registry (crates.io, PyPI) | elisapkg reads a signed, file-backed registry. A network registry follows the [TUF profile](tuf-profile.md), whose release requirements (independent test vectors, fuzzing and review) come first. |
| Publishing (`cargo publish`, `twine upload`) | `publish --dry-run` checks a release; uploading needs the network registry. |
| Optional features (`[features]`) | Needs the compiler to accept package-defined `static if` names. |
| Formatter (`cargo fmt`) | The compiler's format mode drops comments, so it cannot rewrite sources yet. |
| Documentation (`cargo doc`) | The compiler's documentation mode drops comments and lists private functions. |
| Unit tests inside source files (`#[test]`) | `test` runs `test` targets. Running `@test` functions needs the compiler to place its work directory inside the build sandbox. |
| Benchmarks (`cargo bench`) | Not planned yet. |
