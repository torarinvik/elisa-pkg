# Changelog

What changed for people who use elisapkg, newest first. Versions follow
[Semantic Versioning](https://semver.org); before 1.0.0, a minor version may
change behaviour.

## 0.2.0 (not released yet)

### Added

- WebAssembly targets. A target of kind `wasm` builds into
  `.elisapkg/build/NAME.wasm`, beside `NAME.mjs`, the JavaScript module that
  loads it, its TypeScript types and a description of its exports, so a web
  page or Node.js can use it. `build --wasm NAME` and `check --wasm NAME` name
  one. elisapkg finds LLVM's `wasm-ld` beside `clang`, from Homebrew's `lld`
  formula or a Linux distribution, or where `WASM_LD` says. A build is reused
  only while all five files are unchanged. `new --wasm` and `init --wasm` start
  a package with such a target at `src/web.elisa` and an `index.html` that
  loads it.
- `install-toolchain.py bootstrap` builds and installs a toolchain from source
  on macOS too, with LLVM, Go and Z3 installed with Homebrew. Before, it
  refused every host but Linux. `--provision` still installs tools on Linux
  only.
- `help new`, `add`, `remove`, `run`, `test` and `install` end with examples,
  each with a comment saying what it does, as Cargo's help pages do.
- `remove --dev NAME` removes a dev-dependency, as `cargo remove --dev` does,
  and refuses a normal dependency instead of removing it. `--dev` used to be
  taken for a package name.
- `metadata` in a workspace's own directory describes every member in one JSON
  document, as `cargo metadata` does, instead of asking for `-p NAME`. Each
  member has its `path` in the workspace and the fields `metadata` gives for
  one package.
- `search` and `info` show what a package is for: the `description` of its
  newest stable release, as `cargo search` does. `registry release` signs the
  description with each release, in schema version 2 of the release metadata,
  and clients still accept version 1.
- `tree --depth N` draws only N levels of dependencies below the root, as
  `cargo tree --depth` does.
- `new` and `init` start a Git repository in the package, as Cargo does, unless it
  is already inside one or Git is not installed. `--vcs none` starts none.
- A dependency can come from a Git repository: `add --git URL`, with `--tag`,
  `--branch` or `--rev` to choose the commit. `elisapkg.json` records the exact
  commit, and `cache gc` removes the ones no longer used.
- `run` in a workspace's own directory starts the program of the one member that has
  one, or of the member whose program `--bin NAME` names, as in Cargo.
- `test NAME...` runs the test targets with those names, as `--test NAME` does for one.
- `install --git URL` installs a program from a Git repository.
- Both find a package by name in a repository that holds several.
- The installer tries a download again when the connection fails.
- `-p NAME` or `--package NAME` runs a command on one package of a workspace, from
  anywhere inside it.
- In a workspace's own directory, `build`, `check`, `test`, `clean` and similar
  commands run in every package, as in Cargo. Before, they found no project there.
- `new` and `init` inside a workspace add the package to `elisapkg-workspace.json`.
- A project can have local and registry dependencies together, and its local
  packages can use registry packages. Such projects get lockfile version 4,
  which older versions of elisapkg cannot read.
- Packages with `dev-dependencies` can be packaged and published.
- `add --path PATH` works without the package name, as in Cargo.
- `new --lib` and `init --lib` write a first test, so `elisapkg test` works in a
  new library.
- `install --path PATH` installs the project at PATH, as in Cargo.
- `scripts/install-toolchain.py` packs and installs toolchain archives on Windows.
- `scripts/install-toolchain.py install` upgrades an older installation, and
  `uninstall` removes it. Before, you had to delete its files by hand.
- `tree --json` gives each package's source and the names of its dependencies.
- `install --list` shows the programs elisapkg installed.
- `--root PATH` chooses the folder for `install`, `install --list` and
  `uninstall`, as in Cargo.
- Cargo options that elisapkg does not have, such as `-j` and `--features`, say
  what to do instead, and `install .` points to `install --path .`.
- `cache gc` removes downloaded and packaged archives the project no longer uses;
  before, only `cache gc --dry-run` worked, and it never listed anything.
- `--help COMMAND` shows that command's help, `version --json` prints JSON, and
  `-vv` means `-v`.
- `registry trust` and `registry check` verify a copy of a signed registry in a
  folder.
- Projects can use packages from a signed registry in a folder: `add`, `search`,
  `info`, `resolve`, `update`, `fetch`, `build`, `outdated`, `tree` and `why`
  read it. Builds check every signature again. Such projects get lockfile
  version 5, which older versions of elisapkg cannot read.
- `registry release`, `yank`, `unyank`, `revoke` and `sign` prepare and sign a
  package's next release list. elisapkg never sees the private key.
- `registry add-key` and `remove-key` change the keys of a signed registry or of
  a package in it, `keys` lists them, and `root` renews the root file.
- `registry remove` takes a package out of a signed registry. Its name can only
  come back with a key that signed its releases, so nobody else can take it over.
- `registry renew` renews a release list without changing a release, also after
  it has expired.
- `registry create`, `sign-root` and `targets` create a signed registry and add
  packages to it.
- `registry snapshot`, `timestamp` and `update` accept signed releases into a
  registry in a folder, and renew its files before they expire.
- Cargo's short flags `-q`, `-v` and `-r`, and `--quiet`, `--verbose` and
  `--color` before the command.
- `init` keeps an existing entry file.
- `update` lists the packages it updated, added or removed, and `test` reports
  each target's result.
- `doctor` shows the elisapkg home and whether installed programs are on
  `PATH`.
- `add NAME@RANGE` is short for `add NAME --version RANGE`, as in Cargo.
- `--workspace` works from inside a member, as in Cargo.
- `metadata` also prints the project's folder, package fields, targets and
  dependencies.
- Commands known from Cargo and pip, such as `list` and `freeze`, say what to
  run instead.

### Changed

- When `add --git` cannot get a tag or branch, it shows the `git ls-remote`
  command that lists the repository's tags or branches.
- An `elisapkg.json` with single quotes or a `//`, `/* */` or `#` comment
  now says so, instead of only "it is not valid JSON".
- `new --lib` and `init --lib` refuse a name whose module Elisa's standard
  library already declares, such as `fs` or `json`, and `add` warns about a
  dependency named so. Such a library passed its own tests, but every program
  that used it failed with "module `Fs` is already declared".
- `doctor` exits with status 7 when builds have no compiler they can use, so a
  setup script can check it; it still writes every line. When installed
  programs are not on `PATH`, it shows the `export PATH=...` line to add, as
  `install` does.
- Compiler errors in a dependency's files name them from the project, such as
  `../util/src/lib.elisa:4:17`, as the project's own files are named, instead
  of by their full path.
- `new PATH` and `init PATH` where PATH is a file say so. `new` used to
  suggest `init`, which cannot use a file, and `init` gave a vague message
  about links.
- Adding a package that is already a dev-dependency says "already a
  dev-dependency" instead of "already a dependency".
- When the program `run` starts exits with a status other than 0, `run` says
  `error: the program exited with status N`, as Cargo does, instead of
  ending silently. It still exits with that status.
- `remove`, `update` and `why` suggest the declared dependency a misspelled
  name is close to, as misspelled commands and options already do.
- `uninstall` no longer reads the project it runs in, so it works inside a
  broken project. It refuses project options such as `--locked`, which it
  used to ignore, and its help no longer lists them.
- When a project has no test or program target of the name given to `test`,
  `run --bin` or `build --test`, the error shows the `targets` entry that
  would declare one.
- When a local dependency's package was renamed, the error says how to follow
  the rename: `remove` the old name, `add --path` it again, and call the
  library's module by its new name.
- A manifest or workspace file that is not valid JSON gets plainer words for
  the common mistakes: an empty file, a file that ends early (a closing `}` or
  `]` may be missing), and a comma before `}` or `]`, which JSON does not
  allow. The comma's own line and column are given.
- `toolchain list` notes when `ELISAPKG_COMPILER` chooses the compiler instead of
  the toolchains it lists.
- `fetch` writes a missing elisapkg.lock, and brings one that locks only local
  and Git packages up to date first, as `build` and `cargo fetch` do, instead of
  asking for `elisapkg resolve`. A lock of registry releases is still only
  checked, and `--locked` and `--frozen` still refuse to change any lock.
- `package` does the same, so a new library can be packaged right away, as with
  `cargo package`.
- On a terminal, `build`, `run`, `check`, `test` and `install` show
  `compiling NAME (KIND)...` while the compiler runs, and replace it with the
  result. Pipes and logs get the same lines as before.
- `check` skips a target that passed a check or a build with the same sources,
  dependencies, toolchain and profile, and says `checked NAME (KIND) (cached)`,
  as `build` does for an unchanged artifact. `clean` removes what it notes.
- `package --list` and `publish --dry-run` end with a note on what they did not do
  and what does it, in place of "signing is required before publish".
- `add --path ../a ../b` suggests `add --path ../a --path ../b`, as each folder
  needs its own `--path`, instead of calling `../b` an invalid package name.
- `add --git` and `install --git` take the folder of a repository on this
  computer, such as `../util`, as `git clone` does, and record it as a `file://`
  address. A relative folder starts where `elisapkg` was started.
- Installing a toolchain bundle no longer needs `export ELISA_ALLOW_STALE_STAGE1=1`:
  the `elisapkg` and `elisac-stage1` commands the installer writes set it. Earlier
  installations get the new commands when they are upgraded.
- A workspace that lists no package yet says to create one with `elisapkg new NAME`,
  and `new` in a workspace whose file it cannot change says what is wrong with it.
- `update` replaces an `elisapkg.lock` that a Git merge left with conflict markers,
  as it selects every version again anyway. Other commands still refuse it and
  now suggest `update`.
- A failed test says why on its own line, `test NAME ... FAILED (exit status 3)` or
  `FAILED (did not build)`, instead of in a separate error before it.
- On macOS, `build`, `run` and `tree` take a fraction of the time when nothing has
  to be compiled and the project uses local packages: about 0.15 s instead of
  0.5 s with six of them. Finding a package's real path no longer reads every
  directory above it.
- `new` on a directory that already holds a package says so instead of suggesting
  `init`, and a bad `--name` is no longer blamed on the directory.
- `elisapkg help` groups the commands by task, and several summaries say more plainly
  what a command does.
- When a build fails because a test does not include its own library, or because code
  outside the tests uses a dev-dependency, a note says so and what to do.
- `install` makes a release build, as `cargo install` does. `--profile debug` installs a
  debug build.
- Messages give more precise help: a misspelled key in `elisapkg.json` names the key
  it resembles, `add NAME@1` shows how to write that range, and `install` shows the
  line that puts its programs on `PATH`.
- `fetch` and `resolve` name the Git packages they download, and `update` and
  `outdated` show how to move them to a newer commit.
- `run --manifest-path PATH` starts the program in your directory instead of the
  project's, as `run` already did without it.
- A public key file with anything after the key, such as a second key, is refused
  instead of read up to the first one.
- `toolchain use`, `toolchain install`, `cache clean` and `add` with a web address
  or an unfinished version say what to do instead.
- The README is a short introduction; installation, a tutorial, the command
  reference and troubleshooting have pages of their own.
- `elisapkg.json` names the license in LICENSE, Zero-Clause BSD.
- Messages link to the documentation on the web, and `publish` says how to add a
  release to a signed registry in a folder.
- `run` starts programs in the foreground with your environment and terminal,
  and without a time limit.
- `run` and `test` say when a signal stopped a program, and exit with 128 plus
  its number instead of always 130.
- Build progress goes to standard error, so standard output holds only the
  program's.
- `tree`, `why` and `outdated` bring the lockfile up to date first.
- `why` shows the whole chain of dependencies.
- `--json` is accepted only by commands that print JSON.
- `check` checks every `bin` and `lib` target, as `build` compiles them, instead
  of only the default one. `check --all-targets` adds the tests.
- elisapkg is faster, most of all in projects with many files: with 480 files,
  a build took 0.9 seconds instead of 3, and one with nothing to do 0.3 instead
  of 1.4.
- Builds on macOS no longer print two linker warnings. Programs are marked as
  built for this computer's macOS version, as the compiler's runtime already
  was, instead of macOS 11.
- When `ELISAPKG_REGISTRY_DIR` names no directory, the error says so.
- `package.description` can contain any text, including quotes and backslashes.
- When a local dependency cannot be used, the error names the package or file
  and says why: the folder moved, the manifest is missing or invalid, the
  package has another name, or packages depend on each other in a circle.
- A build without a compiler says how to set one up, and `doctor` shows only
  what depends on this computer.
- `test --test NAME` lists the test targets when NAME is not one.
- A failed test says which status its program exited with.
- Installing a program again replaces the version elisapkg installed earlier.
  It used to require `uninstall` first. Other files are still never replaced.
- `uninstall NAME` no longer needs `--local`.
- An invalid `elisapkg.json` gives exit status 2 from every command. Some gave
  3, 5 or 6.
- `install` in a package without a `bin` target exits with 6 instead of 7.
- `.elisapkg` is created only when a command needs it.
- Toolchain bundles install into the elisapkg home, `~/.elisapkg`.
- Compiler errors are labelled and show the source line, and messages about
  the standard library are hidden.

### Fixed

- After `brew upgrade llvm`, the `elisapkg` and `elisac-stage1` commands of an
  installed bundle find LLVM through Homebrew's stable `opt/llvm` link. They
  named the versioned folder that the upgrade removes, and then found no LLVM.
  Install the bundle again to get the new commands.
- `add --git FOLDER` works when the folder's path holds a space or a letter
  outside ASCII, as `~/My Projects/util` does. The folder's address in
  `elisapkg.json` spells such bytes as `%20` and similar, which Git reads
  back.
- `add --git FOLDER` with a folder that does not exist says "there is no
  folder at `FOLDER`" instead of calling it an invalid address.
- On Windows, environment variables holding letters outside ASCII are read and
  set correctly. elisapkg used the C library's code-page functions, so a
  profile folder such as `C:\Users\Jürgen`, or a project in a folder named
  with such letters, reached elisapkg and Git spelled differently, and Git
  dependencies failed there.
- When the project's lock file cannot be opened, the error says so instead of
  blaming another elisapkg command.
- When `new` or `init` refuses a folder that other users can change, the message
  names the folder and how to fix it; `new` used to say that the destination
  already exists. The note about a workspace that cannot list the package does so too.
- On Windows, builds use the clang for the processor elisapkg was built for, when
  MSYS2 has several.
- On Windows, the elisapkg home is in your user folder in every shell. In an MSYS2
  shell it was in `C:\msys64`, where elisapkg refuses to keep anything because
  every account can change it.
- On Windows, projects outside your home folder, such as in `C:\projects`, can be
  built. Their folders must belong to you, as Git requires too.
- On Windows, `install` no longer warns that its folder is not on `PATH` when it is.
- On Windows, messages and `metadata` show paths such as `C:\tools`, not `/C:/tools`.
- On Windows, installed programs are named `NAME.exe`, so Windows can run them,
  and `install --root` accepts paths such as `C:\tools`.
- On Windows, `new`, `init`, `add --path` and `--manifest-path` accept paths with
  `\`, such as `..\library`.
- When other users can change a project's folder, or one above it, the error names
  the folder and how to fix it. It used to say that the entry file was missing.
- `install` names the folder it does not trust, instead of only stating the rule.
- On Windows, a program or compiler that crashes or lacks a DLL is reported as
  such, instead of as stopped by signal 9.
- `clean` works in a read-only project that was never built.
- `--manifest-path` and `install --path` accept a path with `..` or a symbolic
  link in it, such as `../app`.
- A command run in a workspace folder no longer picks up an unrelated project
  further up; it says to add `--workspace`.
- Editing `elisapkg.json` without changing dependencies no longer stops builds
  of a project with registry packages until you run `elisapkg resolve`.
- A damaged `elisapkg.lock`, or one with merge conflicts, is an error. It used to
  be replaced without a word, which could select other versions.
- An `elisapkg.json` that cannot be read stops the command. It used to be
  passed over, so a project in a parent directory could be used instead.
- `add`, `remove` and `build` say which file they could not write in a
  read-only project. They used to fail without a message.
- `update --dry-run` shows what an update would change without changing it.
- `--manifest-path` can also come before the command.
- `ignore` in `elisapkg.json` leaves files and folders such as `node_modules`
  or large data sets out of builds and packages.
- `update` without a name now updates every registry dependency to the newest
  release its requirement allows. It kept all locked versions and said that the
  lockfile was up to date; only `update NAME` worked.
- `why` no longer says that a locked package is not locked when the registry
  package that needs it is not fetched yet. It says to run `fetch`.
- Options accept their value after an equals sign, as in `--bin=app`, and `b`,
  `c`, `r` and `t` are short for `build`, `check`, `run` and `test`.
- `update --workspace` updates every member of a workspace.
- `uninstall` takes several names. One that cannot be removed is named and does
  not stop the others.
- `update` takes several names, as in `update one two`, and `remove one one`
  reports the removal once.
- A manifest or workspace file that starts with a byte order mark is refused with
  a message that names the mark, instead of a position that looks correct.
- `add` takes several packages at once, as in `add one two@^2.0.0` or
  `add --path ../one --path ../two`. If one cannot be added, none is.
- `install` gives a program the name of its `bin` target instead of the package's,
  so installing a package's second program no longer replaces the first.
- Stopping a build with Ctrl-C also stops the compiler, which used to keep running
  and could write files that `clean` had just removed.
- A build no longer fails now and then, without a reason, after another build was
  killed. The killed compiler's file in `/tmp` was in the way of a later one.
- A compiler that ends without a message is reported with its exit status or
  signal, instead of a pointer to messages that are not there.
- The copies of the sources that interrupted builds left in `.elisapkg/build` are
  removed by the next build and by `clean`.
- `publish --dry-run` refuses a package with a local dependency, which nobody
  else could build, and `package` warns about it.
- Commands started side by side in one project wait for each other instead of
  failing, and `build` no longer rewrites a lockfile that is already current.
- An `include` that cannot be read is reported at the project's own file, also in
  a project with dependencies, with a note on how to use a dependency.
- An invalid `elisapkg-workspace.json` is explained: which member is wrong, and
  where the JSON breaks.
- `add` and `resolve` refuse a local package without a library, or with several,
  and say so. Only `build` used to fail, with an unrelated message.
- A project can have up to 4096 files. Building one with more than 512 failed
  with an unrelated message.
- A project can hold files with any name, such as `blåbær.txt`. One with a
  letter outside ASCII used to stop every build.
- `package` and `publish --dry-run` say which file cannot be packaged, and why.
  They failed without a message, also for files the package leaves out.
- `new` and `init` accept paths with `..`, such as `elisapkg new ../app`.
- `install --local` accepts `--release` and `--profile`, which its help always
  listed.
- A program deleted by hand can be installed or uninstalled again.
- `add --path` takes a path from the current directory, also in a subdirectory
  of the project, and accepts absolute paths.
- Editing your own sources no longer makes `elisapkg.lock` out of date, so
  `--locked` and `--frozen` fail only when the manifest or a dependency
  changed. Run `elisapkg resolve` once to update a lock from an older version.
- Projects of one user can use different releases of the same registry
  package. The second project used to fail with "registry metadata rollback
  detected".
- Errors name what is wrong: the first problem in `elisapkg.json`, with the
  line and column of a JSON mistake or unknown key, a missing
  registry package or version, why a lockfile was refused, and why a
  dependency, option value or package name was rejected.

## 2026-12-10, 2026-12-02 and 0.1.0

Earlier releases all report version 0.1.0. Their notes are on the
[releases page](https://github.com/torarinvik/elisa-pkg/releases).
