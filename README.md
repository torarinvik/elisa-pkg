# elisapkg

**elisapkg** is the package manager for the Elisa programming language. It
creates projects, builds, runs and tests them, and keeps track of the packages
they use. If you know Cargo, it will feel familiar; see
[coming from Cargo or pip](docs/coming-from-cargo-and-pip.md).

```console
$ elisapkg new hello
created binary package `hello` in hello
$ cd hello
$ elisapkg run
built .elisapkg/build/hello in 0.81s
Hello, world!
```

- **Repeatable builds.** A lockfile records exactly what a project is built from.
- **Sandboxed compilation.** The compiler runs with limited access to your
  computer.
- **Local packages and workspaces.** Use a library from a folder, and work on
  several packages together.
- **Signed registries.** Every release and every list of releases is checked
  against keys you trust.

## What works today

Projects, dependencies from folders and Git repositories, workspaces, tests and
installing local programs work on macOS (Apple Silicon), Linux and Windows
(x86-64 and arm64). Every change is tested on all of these except arm64 Linux.

**There is no public registry yet.** Until there is, `elisapkg add --git URL`
uses a package from its Git repository, and you can
[use a copy of a signed registry](docs/using-a-signed-registry.md) in a folder.
Downloading from a registry and publishing to one stay switched off until the
signature checks have passed the official conformance tests and an independent
security review.

## Install

On macOS and Linux you need LLVM 23.1, Python 3 and Git, and on macOS also the
Xcode Command Line Tools. Then:

1. Open the [latest release](https://github.com/torarinvik/elisa-pkg/releases/latest)
   and find the `elisa-toolchain` archive for your computer. It holds elisapkg
   and the Elisa compiler.
2. Run this with the archive's address and the SHA-256 listed beside it:

```sh
git clone https://github.com/torarinvik/elisa-pkg.git
cd elisa-pkg
python3 scripts/install-toolchain.py install ARCHIVE_ADDRESS --sha256 SHA256
export PATH="$HOME/.elisapkg/bin:$PATH"
elisapkg doctor
```

Add the `export` line to your shell's startup file. `doctor` shows whether
everything is in place.

[The installation guide](docs/installation.md) covers Windows, upgrading,
removing and building from source.

## Use

| Task | Command |
| --- | --- |
| Create a project | `elisapkg new app`, or `new --lib tools` for a library, or `new --wasm site` for a web page |
| Build and run it | `elisapkg run` |
| Check it without building | `elisapkg check` |
| Run its tests | `elisapkg test` |
| Get its packages after cloning it | `elisapkg fetch` |
| Use a library from a folder | `elisapkg add --path ../tools` |
| Use a library from a Git repository | `elisapkg add --git URL` |
| See what it depends on | `elisapkg tree` |
| Install its program | `elisapkg install --path .` |
| Build a WebAssembly module for the web | `elisapkg build --wasm web` |

[Getting started](docs/getting-started.md) goes through these step by step, and
the [command reference](docs/commands.md) lists the rest. If something goes
wrong, see [troubleshooting](docs/troubleshooting.md).

**`run` and `test` start package code with your own permissions.** The sandbox
covers only compilation, so run only code you trust. See the
[security model](docs/security.md), and [SECURITY.md](SECURITY.md) to report a
problem.

## Documentation

| Page | Covers |
| --- | --- |
| [Installation](docs/installation.md) | Every way to install elisapkg on macOS, Linux and Windows |
| [Getting started](docs/getting-started.md) | A first project, a library, tests, sharing, installing and a workspace, step by step |
| [Command reference](docs/commands.md) | Every command, JSON output and exit statuses |
| [Troubleshooting](docs/troubleshooting.md) | Common problems and what to do about them |
| [Manifest](docs/manifest.md) and [lockfile](docs/lockfile.md) | JSON schemas, targets, dependencies, and lockfile formats |
| [Architecture](docs/architecture.md) and [decisions](docs/decisions.md) | Elisa modules, public interfaces, and the private POSIX FFI boundary |
| [Compiler compatibility](docs/compatibility.md) | Bootstrap paths, host support, and toolchain constraints |
| [Coming from Cargo or pip](docs/coming-from-cargo-and-pip.md) | The Cargo and pip commands you know, mapped to elisapkg, and what is not available yet |
| [Toolchains](docs/toolchains.md) | Linking compiler checkouts, how builds select a compiler, and planned toolchain installs |
| [The elisapkg home](docs/elisapkg-home.md) | What elisapkg keeps in `~/.elisapkg`, its overrides, and moving from older releases |
| [CI and regression checks](docs/ci.md) | Development checks and host requirements |
| [Using a signed registry](docs/using-a-signed-registry.md) | Trusting one, and using its packages in a project |
| [Publishing to a signed registry](docs/publishing-to-a-signed-registry.md) | Adding and withdrawing releases, step by step |
| [Running a signed registry](docs/running-a-signed-registry.md) | Creating one, adding packages, accepting releases, and renewing its files |
| [TUF profile](docs/tuf-profile.md) | Requirements for future production registry support |

## Development

Source lives in `src/`. Build and regression tooling lives in `scripts/`. With the toolchain configured, `make build` builds the CLI, `make lint` checks layout and Elisa semantics, and `make test` runs the regression suite on macOS or Linux. On Windows, `scripts/windows_smoke.sh` covers the platform layer from an MSYS2 clang shell.

[CONTRIBUTING.md](CONTRIBUTING.md) explains how to contribute, and the
[changelog](CHANGELOG.md) lists what changed in each version. elisapkg is
available under the [Zero-Clause BSD license](LICENSE).
