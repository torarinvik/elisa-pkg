# `elisapkg.json` schema version 1

The package manifest is a UTF-8 JSON object. Its schema version is the integer
`1`; writers emit canonical two-space JSON with LF line endings. The package
manager rejects NUL bytes, escaped object-key spellings, missing required
members, invalid package names, invalid SemVer versions, duplicate required
keys, unsupported build scripts/plugins, and entries larger than 1 MiB.
Version strings accept the numeric major/minor/patch form with an optional
prerelease suffix and are limited to 128 UTF-8 bytes. SemVer build metadata
(`+...`) is outside the v1 version grammar because lock identities retain
precedence fields only.
The optional `package.elisa` field must use the stable requirement grammar
described below. It is currently syntax-checked only; builds do not compare it
with the selected compiler's version or capabilities.

An example package manifest is:

```json
{
  "schema-version": 1,
  "package": {
    "name": "hello-app",
    "version": "0.1.0",
    "description": "A small Elisa program",
    "license": "MIT",
    "elisa": ">=0.1.0 <1.0.0"
  },
  "targets": [
    {"name": "hello-app", "kind": "bin", "entry": "src/main.elisa"}
  ],
  "dependencies": {},
  "dev-dependencies": {},
  "include": ["src/**", "elisapkg.json", "elisapkg.lock", "README.md", "LICENSE"]
}
```

The `dependencies` and `dev-dependencies` objects can be omitted when empty.
`elisapkg add` creates `dependencies` on the first successful add, and `add --dev` creates `dev-dependencies`. `remove NAME` removes a dependency or a dev-dependency.

## Names and versions

- **Package names** are 1–64 bytes. They start with a lowercase ASCII letter and
  contain lowercase ASCII letters, digits, and single hyphens between them.
- **A library's module** is named after its package: `my-lib` declares
  `MyLib`. `new` and `init` therefore refuse library names whose module Elisa's
  standard library already declares, such as `fs` (`Fs`), `json` (`Json`) or
  `posix-file` (`PosixFile`), because a program could not use both. `add` warns
  about a dependency named so. A program may take these names.
- **Versions** use `major.minor.patch` with an optional prerelease suffix, at most
  128 bytes. Build metadata (`+...`) is not accepted.

## Targets

Each entry of `targets` is something to build:

- **`name`** is unique and follows the package name rules.
- **`kind`** is `bin` (a program), `lib` (a library), `test` (a test program) or
  `wasm` (a WebAssembly module).
- **`entry`** is an existing regular file inside the package. Absolute paths,
  `..`, names starting with `.`, backslashes and symbolic links are refused.

`build` builds the first target, or the one `--bin NAME`, `--lib NAME`,
`--test NAME` or `--wasm NAME` names. Programs and tests are written to
`.elisapkg/build/NAME`, and libraries to `.elisapkg/build/NAME.o`. A WebAssembly
module is written to `.elisapkg/build/NAME.wasm`, with the JavaScript module that
loads it in `NAME.mjs`, its TypeScript types in `NAME.d.ts` and `NAME.d.mts`, and a
description of its exports in `NAME.json`. It is linked with LLVM's `wasm-ld`, which
`WASM_LD` can name; otherwise elisapkg looks beside the selected `clang` and where
Homebrew's `lld` formula or a Linux distribution installs it. `run --bin NAME` and `install` need a `bin`
target, and `test --test NAME` a `test` target. Compiler flags of a target are not
passed on to packages that depend on it.

## Choosing the files of a package

`include` and `exclude` are arrays of patterns, written without JSON escapes. `*`
matches within one folder name, and `**` across folders. A path that `exclude`
matches is left out even when `include` matches it too.

Some files are always handled the same way:

- `elisapkg.json` and `elisapkg.lock` are always in the package.
- Version-control and state folders are always left out, and so are credential
  stores and files: `.ssh`, `.aws`, `.kube`, `.docker`, `.config/gcloud`,
  `.config/gh`, `.npmrc`, `.pypirc`, `.env*`, and private-key files. These rules
  apply to every folder name on a path, and a package whose own folder has such a
  name is refused.

A package works on every system, so a path in it has at most 99 characters, all
of them ASCII, and no `\` or `:`. `package` names the first selected file that
breaks this rule: rename it, or leave it out with `exclude`. Files that are not
selected can have any name, and so can every file of a project you only build.
A package holds at most 512 files and 64 MiB.

`ignore` lists files and folders that are not part of the package at all, such
as `node_modules` or a large data set:

```json
"ignore": ["web/node_modules", "data"]
```

elisapkg does not open them: they are not copied for builds, a change in them
does not cause a rebuild, they are never packaged, and they do not count
towards the limit of 4096 files and 256 MiB (64 MiB per file) for a project you
build. The program being compiled cannot use them either. Each entry is a path
from the package root, without wildcards or a final `/`; there can be at most
256. Write letters such as `å` directly, since JSON escapes are refused. A target's entry file, `elisapkg.json` and `elisapkg.lock` cannot be
ignored. Use `exclude` instead for files that the build needs but the published
package does not. Versions of elisapkg before `ignore` was added refuse a
manifest that has it.

Include/exclude evaluation shares a fixed budget of 16,777,216 work units and
65,536 dynamic-programming rows across one package walk. Exceeding either bound
fails packaging with an explicit error instead of silently omitting files.

## Dependencies

Each entry of `dependencies` names exactly one source:

- **A local package**: `{"path": "../sibling"}`, a relative path from the manifest
  that declares it. Its own local dependencies are followed too. The lockfile
  records the path with `.` and `..` resolved, and the real folder is checked
  before it is used.
- **A registry release**: `{"registry": "primary", "version": "^1.2.0"}`. It is
  accepted only when the signed registry in a folder vouches for every package it
  brings in. A registry release may depend only on other registry releases.
- **A Git repository**: see [Git dependencies](#git-dependencies) below.

A project, and each of its local packages, may use local and registry packages
together; [the lockfile](lockfile.md) describes how each combination is recorded.

A `version` requirement is a stable exact version, a caret (`^1.2.0`) or tilde
(`~1.2.0`) range, one comparison such as `>=1.2.0`, or a lower and upper bound
such as `>=1.2.0 <2.0.0`, at most 128 bytes. Malformed numbers, numbers that
overflow and numbers with leading zeros are refused. So are a name given twice,
an entry with two sources, values that are not strings, and unknown fields.

Others do not have your folders, so `package` warns about a local dependency, and
`publish --dry-run` refuses it. Network registries are not available yet, and
setting a URL never skips a signature check.

### Dev-dependencies

`dev-dependencies` uses the same entries, for packages that only the test targets
of this package need. A name may not appear in both lists.

- They are resolved and locked together with `dependencies`, so `build --frozen`
  and `test --frozen` check one lockfile.
- A `test` target is compiled with every locked package. `bin` and `lib` targets
  are compiled only with the packages that `dependencies` brings in.
- A dependency's own dev-dependencies are ignored.
- A release archive keeps `dev-dependencies` as written, but its signed release
  metadata lists only the normal dependencies, so people who use the release
  never need them (D-019).

### Git dependencies

```json
"dependencies": {
  "util": {"git": "https://example.com/me/util.git", "rev": "00e10f199a6927422a5f83af5e320710ac7a3f96"}
}
```

`elisapkg add --git URL` writes such an entry for you. `--tag v1.0.0` or
`--branch main` chooses the commit; without either, it is the newest one.

- **`rev` is a full commit hash**, with 40 digits. A tag or branch can be moved to
  other code, so the manifest never names one. To move to a newer commit, run the
  same `add` command again.
- **`git` is an `https://`, `ssh://` or `file://` address** without a user name or
  password (for `ssh://`, a user name is allowed). A `file://` address names a
  folder on this computer, as in `file:///home/me/util`, not on a server.
  `add --git` and `install --git` also take the folder itself, such as
  `../util`, and record it as a `file://` address. Private repositories work when
  `git clone` can reach them without asking you for a password.
- **`path` names the package's folder**, such as `"path": "libs/util"`. Leave it out
  for a package in the repository's top folder. For a repository with several
  packages, `elisapkg add util --git URL` finds `util` among those that its
  `elisapkg-workspace.json` lists, and writes the folder for you.
- **A package may use others from the same repository** by `path`, but nothing
  outside it.
- **`fetch`, `resolve`, `add` and `update` download** what is missing into
  `.elisapkg/git/COMMIT`. Builds never download. If a file there is changed, the
  build stops, and `fetch` restores it.
- **Submodules are left out, and a link becomes a plain file** that holds the name
  it pointed to.
- **A registry does not accept a package that has one.** `package` warns about it,
  and `publish --dry-run` refuses it.

Versions of elisapkg before Git dependencies were added refuse such a manifest.

### How dependencies are built

Builds compile fully validated local packages and registry releases that
`fetch` verified and cached (D-020), in one graph when a project has both
(D-022).
Every transitive dependency must declare exactly one `lib` target; that target
is included before its dependents in a deterministic dependency-first aggregate
source. The build receipt binds the ordered logical dependency target paths
along with the lock and source digests. The compiler receives a separate
aggregate of validated absolute includes into the verified snapshots, created
in private compiler scratch and checked unchanged before publication. Local dependency
manifests, target entries, and source-tree digests are revalidated from the
canonical lock identities. Registry releases are extracted from their verified
cached archives into `.elisapkg/sources/<archive-digest>/` and then follow the
same path; a build never contacts a registry.
Fixtures: `scripts/local_dependency_build_regression.py`,
`scripts/registry/registry_dependency_build_regression.py` and
`scripts/registry/mixed_dependency_build_regression.py`.

## How the manifest is read

The current Elisa decoder validates value grammar with a bounded iterative stack (64 containers), including separators, literals, number syntax, and every JSON string escape form. It requires valid UTF-8, tokenizes quoted keys (so text inside descriptions cannot spoof fields), rejects duplicate keys in every JSON object, checks root/package object ownership, permits arbitrary names only as direct dependency keys, and rejects unknown execution fields. Required manifest field lookup remains byte-exact, so those fields must use their documented spelling rather than escaped key equivalents. It does not provide a decoded value tree.

`description` is free text and can contain any JSON string, with escapes such as `\"`. Every other string field must be written without escapes. An invalid manifest is reported with the first problem found, and JSON mistakes with their line and column.

Prerelease package versions may use dotted identifiers. Dependency requirements containing prereleases are rejected until the requirement model preserves their complete identity; stable ranges exclude prerelease candidates.
