# Continuous integration

`.github/workflows/macos-ci.yml` is the required supported-host CI workflow. Its
`test` job runs the complete `scripts/test.sh` suite on an Apple Silicon macOS
15 runner and sets `ELISAPKG_REQUIRE_SANDBOX_TESTS=1`, so unavailable Seatbelt
application or a failed network-denial/callback probe fails the job rather than
silently skipping those checks. The test job has read-only repository
permissions, checks out without persistent credentials, and has no package
publishing or signing credentials.

`.github/workflows/linux-ci.yml` runs the same suite on an Ubuntu 24.04 x64
runner, also with `ELISAPKG_REQUIRE_SANDBOX_TESTS=1`, so the Landlock and
seccomp build sandbox, the POSIX ACL trust checks and the Linux FFI layouts are
exercised on every pull request. It follows the macOS job's steps with the same
compiler and core revisions. LLVM 23, the major those revisions build
against (`ELISA_LLVM_MAJOR`), comes from apt.llvm.org after the toolchain
installer checks the archive key's fingerprint, and Z3 from its release archive
checked against a pinned SHA-256 digest. The pinned core's `make build` keeps
only a few environment variables, so cgo uses `gcc` and `g++`; the job points
those names at LLVM's clang, as they already are on macOS. The installer's
`bootstrap` is not used here because it needs a newer core (see
[toolchains](toolchains.md#building-a-bundle-from-source-on-linux)).

Repository rules must require the `Seeded toolchain and required sandbox
tests` and `Linux seeded toolchain and required sandbox tests` checks before
merging to `main`, restrict who can update `main`, and
limit bypasses. The workflow cannot inspect or enforce those settings. Until
the rules are enabled in repository settings, this job reports failures but
does not prevent a merge. The attestation job runs after a successful test job
on a push to `refs/heads/main`; it does not run on pull requests.

For qualifying main-branch pushes, the test job creates a build candidate
manifest and normalized tar archive. Bootstrap builds publish the executable
with mode `0755` regardless of the build umask. The job then uploads those files and the tested
executable as a 90-day Actions artifact. A separate Ubuntu job downloads and
validates the candidate. It does not check out the repository or execute the
candidate binary. Only this job receives `id-token: write` and
`attestations: write`; pull-request code runs only in the read-only test job.
GitHub's `actions/attest` action creates a provenance attestation for the
executable, manifest, archive, and checksum file. The candidate is not a
published release asset.

The machine-readable manifest binds the source repository, commit, main-branch
workflow and run attempt, compiler and core commits, Go and LLVM versions,
toolchain executable digests, runner identity, and executable digest. The
attestation job checks those identities against the active workflow run and
validates the archive, including its full gzip checksum trailer, normalized
tar members, executable bytes, and sidecar checksum.

## Verify a candidate

To verify a downloaded candidate online, use GitHub CLI with the repository
that created the attestation. Run this for each of the four subject files:

```sh
gh attestation verify elisapkg -R OWNER/REPOSITORY \
  --signer-workflow OWNER/REPOSITORY/.github/workflows/macos-ci.yml \
  --source-ref refs/heads/main
gh attestation verify elisapkg.provenance.json -R OWNER/REPOSITORY \
  --signer-workflow OWNER/REPOSITORY/.github/workflows/macos-ci.yml \
  --source-ref refs/heads/main
gh attestation verify elisapkg-macos-arm64.tar.gz -R OWNER/REPOSITORY \
  --signer-workflow OWNER/REPOSITORY/.github/workflows/macos-ci.yml \
  --source-ref refs/heads/main
gh attestation verify elisapkg-macos-arm64.tar.gz.sha256 -R OWNER/REPOSITORY \
  --signer-workflow OWNER/REPOSITORY/.github/workflows/macos-ci.yml \
  --source-ref refs/heads/main
```

The checksum file is itself attested; verify the archive's digest against it as
an additional check. GitHub CLI verification validates the GitHub attestation,
expected workflow identity, and main-branch source ref. It does not establish that the compiler is
trustworthy, make the build byte-reproducible, authorize an Elisa package
publisher, or provide a signature format that the current `elisapkg` client
understands. The client does not yet consume or verify these attestations.
Artifact Attestations are available for public repositories on current GitHub
plans; private or internal repositories require GitHub Enterprise Cloud. An
unsupported repository plan makes the attestation job fail closed.

## Pinned toolchain

The workflow builds its toolchain from exact source revisions instead of
using whatever compiler happens to be installed on the runner:

| Input | Pinned identity |
| --- | --- |
| Elisa compiler | `ef056c60ec3c0cb0f65abc2001f8dd4d3a50fea0` |
| Elisa core / stage0 | `f7a1e3d4bce07e5a7faebb6b0985fcacd9ca1958` |
| Go | Newest stable release at run time (not pinned); the exact version is recorded in the build manifest |
| LLVM | `23.1.7`, the version of Homebrew's `llvm` formula on the runner, checked after installation |
| `actions/checkout` | `9c091bb21b7c1c1d1991bb908d89e4e9dddfe3e0` |
| `actions/setup-go` | `b7ad1dad31e06c5925ef5d2fc7ad053ef454303e` (v7.0.0) |
| `actions/upload-artifact` | `043fb46d1a93c77aae656e7c1c64a875d1fc6a0a` (v7.0.1) |
| `actions/download-artifact` | `634f93cb2916e3fdff6788551b99b062d0335ce0` (v5.0.0) |
| `actions/attest` | `1e69f48acb82d1966a394da916b4c1698aa569d6` (v4.2.2) |

Each Stage0 and Stage1 rebuild runs through
`scripts/compiler_rebuild_timeout.py`, which terminates the rebuild process
group on cancellation, kills the rebuild's entire process group at its
wall-clock deadline, and reports elapsed wall time on success. The deadline is
30 seconds unless `--limit-seconds` sets another. `--resume-status 75` reruns a
build that saved a checkpoint and exited with status 75, under the same single
deadline.

CI checks that the pinned toolchain builds from empty caches; it does not
enforce rebuild speed. A hosted macOS runner is several times slower than a
developer machine: a cold Stage0 Go build takes about two minutes there, and a
cold Stage1 seed takes four or five resumed attempts. The job therefore allows
Stage0 10 minutes and Stage1 30 minutes. The pinned core's `make build` limits
its Go build to five seconds through an overridable timeout hook. CI sets that
hook to `scripts/stage0_rebuild_hook.py`, which runs the build as its child so
the supervisor's limit applies. A cold build asks that parent for a longer
limit with SIGUSR1; the hook lets the request pass, since the supervisor's
limit governs. The hook refuses to run outside the supervisor.
Stage1 likewise skips its wrapper's own five-second limit under the supervisor.
Stage1 gets a new empty SMT proof cache, and the job disables the retained
analysis server, so every seed starts cold. Measure rebuild speed locally,
where the compilers' own limits still apply.

To update a pin, review the upstream source and compatibility notes, update the
workflow and this table together, then run the clean seed/build/test sequence
on the supported host. An LLVM formula change intentionally fails the version
check until the new compiler/runtime combination has been validated. Go is
deliberately not pinned: each run installs the newest stable Go release, so a
new Go release can fail CI before a developer meets it. The job records the
selected version, checks that the core module builds with it rather than
switching toolchains, and the attestation job checks the manifest against that
recorded version. Go module dependency changes are constrained by the pinned
core `go.sum` and `GOFLAGS=-mod=readonly`. The job sets `GOTOOLCHAIN=auto`, Go's default, after
`actions/setup-go` exports `local`: core's `make build` clears the environment,
so the Stage0 receipt records the default, and the Stage1 seed rejects a Stage0
whose recorded build context differs from its own.

This is an initial attested CI candidate, not a production client release. A
release still needs consumer-side verification, a supported distribution and
recovery process, independent provenance review, publisher authorization, and
the signed TUF metadata chain. This workflow also cannot prove that repository
branch rules or organization-level Actions settings are correctly configured.

GitHub references: [artifact attestations](https://docs.github.com/en/actions/how-tos/secure-your-work/use-artifact-attestations/use-artifact-attestations) and [the `actions/attest` action](https://github.com/actions/attest).

## Strict Elisa lint

The macOS workflow checks the repository layout, FFI boundary, and rebuild
timeout supervisor before fetching or rebuilding the compiler. After seeding
Stage1 from the pinned sources, it runs `make lint`, so a strict never-leak
finding fails the workflow before the regression suite runs.

Run `make lint` to check the 600-line source limit and 20-file directory limit
before checking Elisa semantics. The layout check also runs independently with
`python3 scripts/check_source_layout.py`.

The semantic step, `scripts/build.sh --check`, needs a Stage1 toolchain that
supports `-Werror=never-leak=strict` and `-emit check`; the pinned compiler
does. It checks the full package-manager source graph without linking an
executable and treats every strict never-leak finding as an error. Use
`scripts/build.sh --strict` to produce `build/elisapkg-strict` with the same
diagnostics reported as warnings. The source tree checks clean under
`-Wnever-leak=strict`; keep new code warning-free.

## Windows

`.github/workflows/windows-ci.yml` runs elisapkg on Windows, on x86-64 and arm64. The
compiler compiles itself for Windows on another machine, and Windows links the
result, as the compiler's `docs/development/windows.md` describes:

1. An Ubuntu job builds Stage0 and seeds Stage1 from source, as the Linux
   workflow does and at the same pinned revisions. It then compiles the
   compiler, its runtime and elisapkg for both processors, and uploads the
   compiler and runtime objects.
2. A `windows-latest` (x86-64) and a `windows-11-arm` job install MSYS2's
   CLANG64 or CLANGARM64 clang, lld, LLVM and Z3, and
   link the compiler in a checkout of the same compiler commit. Each job checks
   that the compiler builds and runs a program, builds elisapkg, and runs
   `scripts/windows_smoke.sh`. Last, it packs a toolchain bundle, installs it in
   the user folder, and uses the installed elisapkg from PowerShell.

On GitHub's arm64 machines a service account owns the drive that holds the
checkout, and elisapkg refuses projects below another account's folder. The job
gives that drive to the administrators first.

The full `scripts/test.sh` suite depends on POSIX permission bits and does not
run on Windows. The smoke test covers creating and building projects, path
dependencies, source snapshots, the low-integrity build sandbox, packaging, the
cache, installing and uninstalling, and workspaces.

MSYS2's packages are the current ones at run time, like Go. A compiler linked on
Windows has no seed record, so the job sets `ELISA_ALLOW_STALE_STAGE1=1`.

| Action | Pinned identity |
| --- | --- |
| `msys2/setup-msys2` | `3c51bf698df1e37b2261f53cb67797b97761185c` (v2.34.0) |
| `actions/upload-artifact` | `cf430e030ddbb5b0abf93d22962f4752f3646cd9` (v7.0.2) |
| `actions/download-artifact` | `9000827ccba6bdab643e8b6fd33ac0654aef8333` (v8.0.2) |
