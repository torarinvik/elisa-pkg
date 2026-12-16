# The elisapkg home

Everything elisapkg keeps for a user lives in one directory, the elisapkg
home: `$ELISAPKG_HOME` when it is set, otherwise `$HOME/.elisapkg`. On Windows
the user folder, `%USERPROFILE%`, takes the place of `$HOME`, also in an MSYS2
shell, whose own `$HOME` is elsewhere.
`ELISAPKG_HOME` must be an absolute path without `.` or `..` components.
Project files stay in each project's own `.elisapkg/` directory and are not
part of the home.

| Path | Contents |
| --- | --- |
| `bin/` | Binaries installed by `install --local`, and the `elisapkg` and `elisac-stage1` launchers of an installed toolchain bundle. Add it to your `PATH` to run them by name. |
| `receipts/` | One installation receipt per binary in `bin/`, which `uninstall` checks before removing anything. |
| `lang/elisac/NAME/` | One registered Elisa toolchain. A linked checkout has a single `toolchain` record file. |
| `lang/bundled/` | The compiler and `elisapkg` of a toolchain bundle installed with `install-toolchain.py`, linked as the `bundled` toolchain. |
| `lang/settings.json` | Language settings. `default-toolchain` names the toolchain builds use. |
| `lang/packages/` | Reserved for Elisa libraries. |
| `agent/runtime` | The agent runtime in use: the core installed by `elisapkg agent install`, or the checkout linked with `elisapkg agent link PATH`. |
| `agent/core/VERSION/` | The Python environment of one installed agent core release. |
| `agent/source/VERSION/` | The files of that release at its recorded commit, which the core was installed from. |
| `agent/` (the rest) | The Elisa agent's own files, managed by its `elisa-agent` command: `store/` holds shared content-addressed objects, `blobs/` holds large weight and data files by digest, `index/` is its copy of the package index, and `agents/NAME/` holds each agent's lock and its spawned instances. |
| `git/` | Git's copies of what `install --git` downloaded, so that a newer version comes quicker. You can delete it at any time. |
| `trust/` | Registry rollback state, one `<sha256-of-registry-root>.state` file per registry. |

```sh
export PATH="$HOME/.elisapkg/bin:$PATH"
```

## The Elisa agent

The Elisa agent is a separate Python system with its own `elisa-agent`
command. elisapkg installs a released agent core, or links a local checkout,
and forwards commands to it:

```sh
elisapkg agent install
elisapkg agent add nca-example
elisapkg agent create demo
elisapkg agent list
elisapkg agent spawn demo -- python host.py
```

`agent install [VERSION]` reads the release's record from the agent package
index, which pins the core to a git commit, creates a Python environment in
`agent/core/VERSION`, and installs the core and its Python dependencies there.
When the record names a lock, the dependencies are exactly those pinned by the
release's hashed requirements file: the file must match the SHA-256 in the
record, every download must match a hash in the file, and nothing else is
resolved. A release without a lock still installs, with a line saying that its
dependencies are not pinned.
Without a version it installs the highest release; installing another version
switches the runtime to it. It needs `git`, and either `uv` or a `python3` of
3.11 or newer with its `venv` module, on `PATH`. elisapkg downloads neither of
those: when both are missing it stops and says so. The environment takes
several hundred megabytes, most of it PyTorch. `ELISA_AGENT_INDEX` names
another index, as an `https` address or an absolute path.

To work on the agent itself, link a checkout instead:

```sh
elisapkg agent link /absolute/path/to/elisa-agent
elisapkg agent unlink
```

`link` needs a Python environment in the checkout's `.venv` and its
`src/nca/agents.py`, and downloads or installs nothing. `install` never
replaces a linked checkout: run `agent unlink` first. `unlink` removes only
the record and keeps the agents and any installed core.

`agent add` is the agent's own command: it downloads a package's code and
files as its index record pins them, into the runtime's environment. Every
command line after `agent` other than `install`, `link` and `unlink` is passed
unchanged, with the caller's environment, to the runtime's interpreter, and
its exit status becomes elisapkg's. Agents and their state are run with your
account's permissions; elisapkg does not sandbox them.

## Trust

elisapkg creates the home and every directory below it that it needs with mode
`0700`. Before it reads or writes a file there, every directory from `/` down
must be owned by root or the current user and must not be writable by anyone
else, and no component may be a symlink. Otherwise the command fails closed
with a security error.

## Overrides

- `--root PATH`, given to `install`, `install --list` or `uninstall`, uses
  another folder for that one command. Binaries then go to `PATH/bin` and
  receipts to `PATH/share/elisapkg/receipts`, so a shared folder such as
  `/usr/local` keeps elisapkg's own files below `share/`. The path may be
  relative, and links in it are followed before the folder's trust is checked.
- `ELISAPKG_INSTALL_PREFIX` does the same for every command, and takes a full
  path. `--root` wins when both are given.
- `ELISAPKG_TRUST_STATE` names one trust-state file to use in place of `trust/`.
- `ELISAPKG_COMPILER` selects a compiler without using `lang/elisac`; see
  [toolchains](toolchains.md).

## Moving from older releases

Releases before the elisapkg home kept registry trust state in
`$HOME/.local/share/elisapkg/trust`. When `ELISAPKG_HOME` is unset and
`$HOME/.elisapkg/trust` does not exist yet, the first command that uses trust
state moves that directory into the home with a single rename, so its files
keep their modes and no partial copy is ever visible. If the old directory is
untrusted or cannot be moved, the command fails closed rather than starting
with empty rollback state. Once `$HOME/.elisapkg/trust` exists it is used and
the old directory is left alone.

Binaries installed into `$HOME/.local/bin` by older releases stay there. Remove
them by naming that folder:

```sh
elisapkg uninstall app --root "$HOME/.local"
```
