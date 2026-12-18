# Elisa module architecture

The executable entry point is intentionally tiny: the global `main` function delegates to the public `Cli::run` contract. Command behavior remains in the Elisa source; the module boundary prevents the operating-system seam and trust policy from becoming implicit CLI behavior.

The current source units are:

| Module | Public surface | Private state | Boundary rule |
| --- | --- | --- | --- |
| `Platform` | Namespaced wrappers for the small libc/process seam, including byte-wise C-string comparison | File modes and future platform policy | Only platform wrappers may refer to foreign declarations; reads, temporary files, directory creation, path mutations, and bounded process waits use no-follow or monotonic-deadline primitives. |
| `Model` | `Version` and `CommandOptions` value contracts | Schema-policy constants and future normalized records | No handles, credentials, or unverified source bytes cross the model API. |
| `Trust` | Verification result codes, policy contract, diagnostics, metadata prechecks, and exact-byte detached verification | Provider status mapping and private comparison helpers | Prechecks cover expiry, rollback, namespace, and algorithm policy; the provider is reached only after key/signature shape checks. |
| `Tuf` | Pinned TUF spec-version, metadata JSON, SHA-256 hash-map, signature-key-ID prechecks, authenticated checkpoint decisions, and canonical sorted checkpoint-batch validation | Integer-only metadata number checks, digest/role/version grammar, key-ID syntax, duplicate detection, checkpoint comparison, and flat-list comparison | Checkpoint decisions reject rollback and same-version digest equivocation after the verifier authenticates a role. The module does not parse TUF schemas or authenticate metadata. Remote operations remain disabled until the full TUF workflow passes conformance and review. |
| `CanonicalJson` | The exact bytes a TUF signature covers, in the OLPC dialect | Member ordering and string escaping | The document must have passed the metadata precheck, so fractions, duplicate members and escaped names never reach it. |
| `TufSignatures` | Whether one metadata file carries enough valid signatures for its role | Reading signatures, and counting the distinct keys that made a valid one | A public key counts once, even under several key IDs, and unknown or invalid signatures never count. It does not check versions, expiry, or what the role may say. No command uses it yet. |
| `TufRoleKeys`, `TufMembers`, `TufHeader`, `TufTimestamp` | Which keys may sign for a role, member lookup in checked metadata, and each file's type, version and expiry | Key ID lists and calendar arithmetic | A key is usable only when it is Ed25519 and its ID is the hash of its own content. Metadata expires at its expiry time, not after it. |
| `TufRoot` | Whether a root follows the profile, and whether it may replace the trusted one | Role, key and threshold rules | A successor has the next version and enough signatures from both roots. Where the first root came from, and whether the last one has expired, are the caller's to check. |
| `TufChain`, `TufReferences` | Whether the timestamp, snapshot and targets follow from a trusted root, and whether a snapshot may follow the previous one | File descriptions and version comparison | A described file's length and digest are compared before its content is read. All steps of a refresh use one time, and the checks run in order: each takes the already checked file before it. |
| `TufDelegations` | Whether the targets file gives every package a role of its own, and whether a package's file is signed by that role | Role names, paths and duplicate detection | The targets file publishes no package itself. A role covers exactly its own package's path, ends the search there, and cannot pass its rights on. |
| `TufReleases` | Whether every release in a package's checked file follows the profile | Path, digest, identity, dependency and duplicate checks | The path, digest and version must agree with each other, a version has one archive, and an unknown member makes the release invalid. It checks the list; choosing a release is the resolver's job. |
| `TufRefresh` | One refresh as a sequence of wanted files: newer roots, timestamp, snapshot, targets and a package | Order of steps and comparison with the files trusted before | It reads and writes nothing itself, so a folder and a network can serve it alike. New timestamp or snapshot keys drop the old version floors, so a registry can recover from a stolen key that used up the highest versions. |
| `TufStore` | The root, timestamp and snapshot that a client trusts, and the time of the last refresh | One lock per registry, first root only by enrolment, and durable replacement of each file | The timestamp and snapshot are named after the keys that sign them. After a newer root replaces those keys, the old files stop applying even if the refresh was interrupted. |
| `TufLocation` | One file of a registry, read from a folder or downloaded from a server | Running curl, reading its answer and removing the temporary files | Commands create only folder locations, so nothing is downloaded yet. A file is absent only when the server says 404 |
| `TufClient` | One refresh of a registry from a folder of metadata files, with the release list of every package that a project may need, or of the packages that someone looks up | Holding the lock, following dependencies within one snapshot, saving each newer root at once, and saving the rest only after every file is good | A refused refresh hands back no packages. A dependency that the registry does not have is left to the solver, since an older release may do without it. No command uses it yet. |
| `TufResolution` | The releases chosen for a project's requirements, with the archive of each | Combining one refresh, the solver and the releases of an earlier lock | It chooses and reports. Writing a lockfile and fetching archives are not part of it. |
| `TufLock` | The lockfile records of releases from a signed registry | Writing them, and reading only locks that are exactly as it writes them | A locked version whose archive or dependencies differ from the registry's is reported as changed, since a release never changes. No command uses it yet. |
| `TufProject` | The releases and lockfile of a project that uses a signed registry | Combining local packages with one refresh of the registry | A trusted root for `primary`, or a version 5 lock, decides that signatures are required. What lies in the folder never does |
| `TufArchives` | The archive of one release, read from a registry's targets folder | Size and digest first, then the archive's form, then the manifest inside | It hands out bytes only when the name, version and dependencies in the manifest are those that were signed. `RegistryArchive` does that comparison for both kinds of registry. |
| `TufPublication` | The next version of a package's release list, in the exact form that is signed | Adding the release in an archive, and yanking, restoring or revoking one | Everything about a release is read from its archive. A list is handed out only if the client's own checks accept it. It does not sign or upload, and `publish` stays disabled. |
| `TufSigning` | Putting a publisher's signature on a release list | Finding which of the role's keys made a signature, adding it, and saying whether enough keys have signed | Never sees a private key: signatures are made with another tool and checked before they are added. No command uses it yet. |
| `TufPublicKey`, `TufAuthority` | Reading an Ed25519 public key, and the files that say whose signatures count: the first root and the list of packages | PEM decoding, key IDs and package roles | One key is enough for each role that elisapkg writes. |
| `TufKeyChanges` | The next root or list of packages with one key more or less, and whether the files in use keep enough signatures | Which keys a role still needs, and rewriting a role without losing its other fields | A role keeps its threshold. `TufUpdate` checks the files in use again. |
| `TufMaintenance` | The next snapshot and timestamp of a registry, in the exact form that is signed | Describing files byte for byte, and checking that each list is the next one of its package | Nothing is prepared that clients would refuse. |
| `TufUpdate` | An update of a registry in a folder | Checking all its files together as a client reads them, then storing them with the timestamp last | It never replaces a file except the timestamp, so an interrupted update changes nothing for clients and can be repeated. |
| `TufCatalog` | The releases of a package that the solver may choose, why another version may not be used, and how to fetch and check one | Leaving out revoked releases, and passing yanked ones on as yanked | A release that depends on another registry's package is left out, because the solver knows packages by name only and could pick this registry's package of the same name. |
| `Security` | Fail-closed statuses and user-facing denial messages | TUF profile state and provider status | The TUF v1.0.36 protocol is selected, but remote operations stay disabled until its verifier and provider pass review. |
| `Archive` | Bounded archive writing, verification, embedded entry reads, and staged extraction | selected-path serialization and read orchestration | Embedded bytes become available only after the full archive is validated. Native extraction uses the same format rules. |
| `UstarFields` | Normalized header encoding and validation, entry path checks, and payload boundaries | Octal parsing, checksum calculation, and zero-range checks | Writer and readers share the ustar format limits. |
| `Manifest` | Manifest schema and entry-path policy | Key and path rules | Filesystem validation stays with callers that know the project root. |
| `ManifestDiagnosis` | The first problem in a rejected manifest, as a sentence | Per-section checks in the validator's order | Runs only after validation has failed; it never decides whether a manifest is valid. |
| `ProjectWorkspace` | Reads `elisapkg-workspace.json` into its member directories | Member-string parsing and duplicate detection | Members must be distinct safe relative paths, at most 256; the file must be schema version 1. `--workspace` in `main` runs a command once per member from that member's directory (D-018). |
| `WorkspaceEdits`, `NewMember` | Lists a package that `new` or `init` created in the workspace file | Finding the layout of the list | The rest of the file keeps its bytes. The result is read again before it is written. |
| `MemberSelection` | Finds the member that `--package` names and passes its directory on as `--manifest-path` | Argument checks and the search through the members | Members are entered by the rules of `--workspace`, so a link is refused. |
| `WholeWorkspace` | Decides whether a command runs in every member: `--workspace` asks for it, or it was run in a workspace outside every package | The list of commands that cover every package | A command whose arguments name a package or target, or ask for JSON, never covers every member by itself. |
| `ManifestTargets` | Target selection and output names | Target field and suffix helpers | Cleanup plans output names before removing files and works after source files are removed. |
| `PackageSelection` | Include and exclude matching and archive path policy | Matcher and shared work budget accounting | Selection remains bounded across the full package walk. |
| `PackageReceipt`, `InstallRecords` | Local archive receipts and installation record codecs | Record format and field validation | An invalid install journal yields no parsed fields. |
| `InstallPrefix` | Installation prefix configuration (default: the elisapkg home), receipt directory, and directory trust | Prefix validation and native path conversion | Missing directory components are created relative to trusted parent descriptors. |
| `Build`, `Toolchain` | Build output locations, include emission, and executable lookup | Include path validation and compiler path helpers | Compiler lookup and child environment share the same search path. |
| `UserData` | The [elisapkg home](elisapkg-home.md) (`ELISAPKG_HOME`, else `$HOME/.elisapkg`), its data directories, and the one-rename move of legacy directories | Path validation and per-directory creation | Every directory from the home down is created with mode `0700` and must pass the trusted-directory policy. Trust state, toolchains, and default installs share it. |
| `AgentRuntime`, `AgentCommand` | The Elisa agent runtime record and forwarding of `agent` command lines to it | Record parsing and the launcher program | The record is replaced atomically and read through a trusted no-follow walk; forwarding replaces the process and passes arguments unchanged. Linking downloads nothing, and the agent is not sandboxed. |
| `AgentInstallCommand`, `AgentCoreRecord`, `AgentTools` | Installing a released agent core from its index record into `agent/core/VERSION` | Record parsing, version ordering, and the git, uv and Python command lines | The core is installed at the recorded commit; when its record names a lock, the lock file must match the recorded SHA-256 and only what it pins by hash is installed. The runtime record is written only after the agent's command imports. uv and Python are found on `PATH` and never downloaded, and a linked checkout is never replaced. |
| `ToolchainStore` | Toolchain names, record encoding, and the `default-toolchain` setting | Record field parsing, settings parsing, and listing | Records are published exclusively, settings are replaced atomically, and both are read only through trusted no-follow walks; a malformed record is never used and a symlinked toolchain is never followed. |
| `GitSource`, `GitRecord` | What a Git dependency may say, where its sources are kept, and the digests they were recorded with | Address and commit syntax, the record format | A package from Git reaches only folders of its own commit. Sources that differ from their record are neither locked nor built. |
| `GitDependencies`, `GitCheckout`, `GitFolders`, `GitCommand` | Downloads every Git dependency a project reaches and removes unused ones, with the host's `git` | The Git command lines, settings and environment, and the order in which a checkout appears | Files get the exact bytes of the commit; no hook, filter or submodule of the repository is used. The user's own repository and index are never touched. |
| `GitRequest`, `GitPackages` | What `add --git` and `install --git` share: the commit that the options choose, and the package of a given name in it | Messages about addresses, names and workspace members | Only the top folder and the members of the repository's workspace file are searched. |
| `SourceFingerprint`, `BuildSnapshots` | Source tree identity and verified sandbox inputs | Byte budgets, staging names, and snapshot cleanup | Fingerprints bind logical paths to file digests. The build uses a copied tree only after its fingerprint matches and the selected entry resolves to a regular file. The caller cleans every registered staging directory on success or failure. |
| `RegistrySources` | Extracts an authenticated release archive into `.elisapkg/sources/<archive-digest>/` and returns its canonical root and fresh fingerprint | Staging-directory creation, tree comparison, and replacement | Every call extracts the archive bytes afresh into a private staging directory; an existing tree at the destination is kept only when its fingerprint matches and is replaced otherwise (D-020). |
| `BuildPlan`, with `LocalBuildPlan` and `RegistryBuildPlan` | The verified, dependency-first package graph a target compiles, from the local and registry records of a lock | Lock record reading, manifest identity checks, and graph byte and edge budgets | Local packages are re-fingerprinted where they live; registry releases come only from cached archives whose bytes hash to the locked digest, after `FetchOffline` verified the lock. Both feed the same aggregate, snapshot, and receipt path. |
| `Json` | Bounded JSON syntax validation, duplicate-key rejection, direct field lookup, and reading containers entry by entry | Lexical cursors and seen-key tables | It bounds document size, nesting, object-key count, and duplicate-key comparison work; callers still own schema and type validation. |
| `SemVer` | Version precedence and initial range matching | Requirement parser helpers and grammar constants | Resolver code receives parsed bounds instead of interpreting range text itself. |
| `Resolve` | Bounded in-memory candidate selection | Catalog cursors and duplicate tracking | Selection is pure and deterministic; providers must authenticate metadata before constructing a catalog. |
| `Registry` | Local fixture metadata and archive resolution, plus locked read and atomic persistence of TUF checkpoint batches | Fixture trust-root configuration, protected state paths, bounded JSON field extraction, and path assembly | The provider verifies only the local detached-Ed25519 fixture; its checkpoint store is a persistence primitive and does not implement TUF authentication or a remote adapter. |
| `NewestRelease` | The newest stable, unyanked release in a package's signed index | Line-by-line reading of the version list and its yanked flags | Reads the index without recording trust state, so it never changes rollback evidence. `outdated`, `add NAME`, `info NAME` and `search` use it. |
| `CheckpointRecords` | On-disk scoped checkpoint record format and bounded merge | Row decoding, sorted role keys, and monotonic version and digest checks | The caller supplies authenticated checkpoints. The registry validates batch format and owns locking, clock checks, and persistence. |
| `Solver` | Bounded backtracking over authenticated candidates | Candidate ordering, trails, and decision limits | It accepts metadata records only; source acquisition, signature checks, and filesystem effects remain outside the solver. |
| `SolverBudget` | The deterministic work budget and charged byte comparisons shared by solver steps | Prefix comparison | Every solver comparison, constraint check, and parser call charges one budget, so a hostile graph cannot run unbounded. |
| `Integrity` | SHA-256 bytes and hexadecimal encoding | Compression/hash implementation details | Digests are content claims; `Trust` still decides whether authenticated metadata authorizes them. |
| `Cache` | Digest-addressed paths, verified byte reads, quarantine, and registry receipt codecs | Bounded file reads, path construction, and receipt fields | Blob reads return the bytes that passed SHA-256 verification. The CLI coordinates publication. |
| `Cli` | `run(argc, argv)` | None | The public command surface delegates to private command helpers. |

## Command modules

`Cli::run` dispatches to command modules in `src/cli/`. Each command keeps its
orchestration short and delegates each phase to a focused module:

| Module | Responsibility |
| --- | --- |
| `CliArguments`, `CliOutput`, `CliStatus`, `ProjectContext` | Argument grammar, output policy (quiet mode and the colors of the `error:`, `warning:` and `note:` labels), exit statuses, and project discovery |
| `CliHelp`, `CliProblem`, `CliCompletions` (`src/cli/messages/`) | The command overview, one help page per command and the nearest command to a misspelled one; the `error:` lines for invalid arguments, package names and manifests, followed by the command's usage; and the bash, zsh and fish completion scripts, built from the same command table |
| `FamiliarOptions` (`src/cli/messages/`) | What to use instead of an option that people know from Cargo and elisapkg does not have |
| `BuildCommand` | Orders a build: read the project, prepare inputs, reuse a cached artifact, or compile. `check` runs the same steps with `-emit check` and publishes nothing |
| `BuildTargetsCommand` (`src/cli/commands/`) | Chooses what `build` compiles and `check` checks: one named target, every `bin` and `lib` target, or with `--all-targets` the tests too |
| `BuildTarget` | Reads the manifest and selects the compiled target |
| `BuildInputs`, `BuildSources` | Resolves the lock without contacting a registry, verifies a registry lock's cached evidence offline, fingerprints the inputs bound to a build receipt, and prepares the private source tree |
| `BuildToolchainSetup` | Selects the compiler from `ELISAPKG_COMPILER` or the default toolchain, and fingerprints every component |
| `BuildWorkspace` | Owns the private scratch files of one build and removes them on every path |
| `BuildLeftovers` | Removes the private files of builds that were interrupted, unless a build is running |
| `BuildExecution`, `CompilerProcess` | Runs the sandboxed compiler and verifies and publishes its output |
| `DiagnosticPaths` (`src/cli/messages/`) | Shows the compiler's messages with each private source snapshot replaced by the directory it was copied from: project files relative to the project, and dependency files from the project too, such as `../util/src/lib.elisa` |
| `FetchCommand`, `FetchRelease`, `FetchOffline` | Fetches registry releases online, or verifies a registry lock against the authenticated offline cache; builds run the same offline verification quietly |
| `ResolutionCommand` | Resolves, edits, and presents dependency locks |
| `DependencyAddition` | Checks the packages `add` was given and declares them in one manifest edit |
| `FamiliarCommands` (`src/cli/messages/`) | Points a command known from Cargo or pip to the elisapkg command to run instead; consulted only for unknown commands, before a spelling suggestion |
| `ResolutionFailure` (`src/cli/messages/`) | Explains why resolution failed: a registry problem with a setup hint, or the package whose two requirements conflict |
| `SigningSteps` (`src/cli/messages/`) | Writes a file that someone has to sign, and explains how to sign it |
| `PublicationRefusal` (`src/cli/messages/`) | Explains why a release list could not be prepared or signed, and picks the exit status |
| `PackageLookup` (`src/cli/commands/`) | Reads the versions of a package for `info`, `search`, `outdated` and `add`, from either kind of registry |
| `SignedFetch` (`src/cli/commands/`) | Stores a project's packages and the signed files that prove them, and checks both again before a build |
| `SignedResolutionFailure` (`src/cli/messages/`) | Explains why a project could not use the signed registry, and picks the exit status |
| `RegistryRefusal` (`src/cli/messages/`) | Explains why a signed registry, its saved trust files or one of its archives was refused, and picks the exit status |
| `LocalInstallCommand` | Publishes and removes verified local installations under a per-prefix lock |
| `MaintenanceCommand`, `ProgramCommand` | Cleans outputs, verifies the package cache, and runs built programs |
| `InitCommand`, `AddCommand`, `PackageCommand`, `InstallCommand`, `InstallListCommand`, `InstallRoot`, `OutdatedCommand`, `InfoCommand`, `SearchCommand`, `TreeCommand`, `WhyCommand`, `TestCommand`, `ToolchainCommand`, `RegistryCommand`, `RegistryPublisherCommand`, `RegistryOperatorCommand`, `RegistryCreationCommand`, `RegistryKeyCommand` (`src/cli/commands/`) | Creates a package scaffold, parses `add` and adds a registry package at its newest release, lists or writes the package archive and validates a publish dry run, installs the built binary target locally, lists locked registry packages that have newer releases, shows the versions of a registry package, finds registry packages by name, prints the locked package tree, runs every test target and summarizes the results, links, lists, selects, and unlinks toolchains, trusts a signed registry or checks a copy of one in a folder, prepares and signs the next release list of a package, prepares, signs and stores the next snapshot and timestamp of a registry, creates a registry, adds packages to it, and changes its keys |

Command modules read the argument vector as an immutable `cstr&&`. Only the
child-process argument vectors handed to `execvp` are writable.

The current compiler backend requires foreign declarations at compilation-unit scope, so the declarations live in `src/platform/libc.elisa`. Target constants and directory entry layouts live in `src/platform/abi.elisa`. Only `PlatformNative` calls the foreign functions to implement descriptor-relative operating-system policy. `Platform` exposes only the reviewed wrapper surface. Callers use qualified names such as `Platform::read_package_file`, `Model::Version`, and `Security::remote_fetch_status`; `using` imports are deliberately avoided.

The current CLI also has a local deployment path. `install --local` stays in
the command layer, but delegates digesting and filesystem publication to the
same platform and integrity primitives used by builds. Its receipt is treated
as an ownership claim only after the executable bytes, package name, and exact
destination match; remote installation remains behind `Security` and `Trust`.
Before either file changes, the CLI writes a durable per-prefix transaction
journal. The next operation recovers under the same prefix lock by checking the
package name, version, executable digest, and exact derived receipt; unexpected
or malformed state remains untouched and blocks mutation.

The package writer asks `Platform` for a sorted, regular-file-only directory
walk, then applies manifest include patterns and the `Archive` path policy in
Elisa before reading bytes. `PlatformNative` applies conservative file
exclusions and descriptor-relative no-follow traversal but performs no archive
serialization, which keeps filesystem traversal separate from the public
archive format. `Archive::verify_ustar_archive` parses the resulting bytes
again, so the file is only exposed after bounds, checksum, duplicate-entry,
padding, and end-marker checks; the verified byte stream is suitable for later
signing.

Future implementation modules should follow the same pattern:

- `Manifest` owns parsing and validation; expose normalized package records and keep token scanners private.
- `Resolve` owns deterministic graph solving; expose a resolver interface that accepts a source provider, never an HTTP client.
- `Trust` owns signed-metadata verification; `Registry` owns protected source identity and persisted rollback state. Expose verification results, never keys or raw credential storage.
- `Registry` owns configured-source acquisition; remote candidates must pass the TUF profile before exposure, and the custom file-backed provider remains a test fixture only.
- `Archive` owns deterministic writing and bounded safe extraction; expose verified staging operations, never arbitrary destination paths.
- `Cache` owns content-addressed storage and locking; expose immutable verified handles, never “verified” booleans detached from bytes.
- `Build` owns target planning and subprocess execution; expose sanitized build results and keep environment construction private.
- `Integrity` owns digest calculation and known-answer vectors; expose bytes or encoded digests, never mutable hash state.

Each module must have one owner for its invariants, explicit public data contracts, and a `private:` section for parsing cursors, filesystem paths, mutable caches, and other implementation details. Cross-module calls should use qualified names so a future member cannot silently shadow a security-sensitive helper.

Package schema and identity modules live in `src/package/`. Version ranges
and dependency selection live in `src/resolution/`. These directories group
source by responsibility. The Elisa module names and public interfaces stay
independent of the directory layout.
