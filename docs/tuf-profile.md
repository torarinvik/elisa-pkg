# elisapkg TUF profile

This document is the selected production registry metadata profile referenced
by decision D-013. It is an implementation contract, not evidence that network
registry support is implemented or ready to enable.

## What is built so far

elisapkg uses this only on a copy of a registry in a local folder. Remote
operations stay disabled.

| Part | State |
| --- | --- |
| Metadata syntax, resource limits, `spec_version` and SHA-256 hash maps | Built (`Tuf`) |
| Canonical signed bytes | Built (`CanonicalJson`) |
| Key IDs, Ed25519 signatures and role thresholds | Built (`TufSignatures`) |
| Durable rollback protection for accepted versions | Built (`Registry`) |
| Checking a root, and replacing it with the next version | Built (`TufRoot`) |
| Refreshing every file in order, and starting over after replaced keys | Built (`TufRefresh`) |
| Saving accepted files between refreshes, and refreshing from a folder | Built (`TufStore`, `TufClient`) |
| Timestamp, snapshot and targets, with expiry, exact bytes and version links | Built (`TufChain`) |
| Refusing a snapshot that drops a package or moves one back | Built (`TufChain`) |
| Which keys may publish a package, and the package's own signed file | Built (`TufDelegations`) |
| The releases listed in that file, with their dependencies | Built (`TufReleases`) |
| Refusing revoked releases, and keeping yanked ones only when locked | Built (`TufCatalog`) |
| Choosing releases for a whole project from one refresh | Built (`TufResolution`) |
| Lockfile records for these releases | Built (`TufLock`) |
| Checking a release's archive before it is used | Built (`TufArchives`) |
| Preparing a package's next release list for signing | Built (`TufPublication`) |
| Adding signatures that a publisher made with a tool of their own | Built (`TufSigning`) |
| Preparing and signing release lists from the command line | Built (`elisapkg registry`, see [the guide](publishing-to-a-signed-registry.md)) |
| Preparing, signing and storing the registry's snapshot and timestamp | Built (`elisapkg registry`, see [the guide](running-a-signed-registry.md)) |
| Creating a registry and adding packages to it | Built (`elisapkg registry`) |
| Changing the keys of a registry or package, and renewing a root | Built (`elisapkg registry`) |
| Removing a package, and protecting its name | Built (`elisapkg registry remove`) |
| Uploading a signed list | Missing |
| Trusting a registry, and checking a copy of one in a folder | Built (`elisapkg registry`) |
| Resolving, fetching and building projects that use a signed registry | Built (`TufProject`, `SignedFetch`, see [the guide](using-a-signed-registry.md)) |
| Dependencies in another registry | Missing |
| Downloads over HTTPS | Built and tested, but no command uses them (`TufLocation`, D-032) |
| Thousands of damaged files in every test run | Built (`scripts/tuf/fuzzing/registry_files_regression.py`) |
| Official conformance suite and independent security review | Missing |

`scripts/tuf/roundtrip_regression.py` connects these pieces in one test: it
publishes packages to a signed registry in a local folder, then finds, chooses
and checks them as a client. `scripts/tuf/commands/publisher_regression.py` does the same
with the commands that a publisher runs, and
`scripts/tuf/commands/operator_regression.py` with those of whoever runs the
registry. `scripts/tuf/commands/creation_regression.py` starts without any file, and
`scripts/tuf/commands/keys_regression.py` replaces every key of a registry in use.

## Specification and interoperability

- Implement
  [TUF Specification v1.0.36](https://theupdateframework.github.io/specification/v1.0.36/),
  including TAP 6, TAP 9, TAP 10, and TAP 11. TUF permits adopters to define
  how metadata `spec_version` matches the expected version ([specification
  rule](https://theupdateframework.github.io/specification/v1.0.36/#file-formats-root)).
  Elisapkg accepts only stable versions `1.0.P` where the numeric patch `P` is
  between 0 and 36 inclusive. Reject malformed versions, prerelease or build
  suffixes, any other major/minor version, and a patch above 36. A later patch
  or any other TUF specification requires an explicit compatibility review
  and a new decision before it is accepted.
- Use the TUF JSON metadata format and the canonical signed-byte rules defined
  by that specification. A conformant client may implement role, delegation,
  and state policy in Elisa; signature primitives must come from a reviewed
  cryptographic library through the narrow native FFI boundary. If a suitable
  maintained TUF client can be integrated safely on every supported platform,
  evaluate it before implementing the verifier. If the TUF client is written
  in Elisa, prove conformance with independently generated fixtures,
  differential vectors against a separate TUF implementation, fuzzing, and
  independent review. Never substitute the local detached-signature fixture.
- Canonicalize only the `signed` object using TUF's OLPC Canonical JSON
  dialect (`securesystemslib` compatibility), not RFC 8785/JCS. Sort object
  keys lexically, preserve array order, emit compact JSON with decimal integers
  only, and escape only quote and backslash in strings; all other string bytes
  are emitted as UTF-8 without extra escaping. Preserve the original complete
  metadata bytes for parent-role length and hash checks. Require differential
  vectors for control characters, non-ASCII strings and keys, integer edges,
  unknown fields, and escaped input spellings against the pinned reference.
- Reject duplicate JSON object keys, invalid UTF-8, unpaired UTF-16 surrogate
  escapes, floating-point values, noncanonical integer encodings, malformed
  timestamps, and metadata exceeding configured size, role-count,
  delegation-depth, or target-count bounds before
  it can affect trust state. Preserve and authenticate fields as required by
  TUF. In `custom.elisapkg`, accept only fields defined by its schema version;
  reject unknown fields that could alter package semantics. Require every role
  threshold to be a positive integer and reject thresholds larger than the
  number of distinct authorized key IDs.
- Initially accept only TUF `ed25519` signing keys and signatures. Verify each
  declared key ID in root and delegation key maps against the TUF SHA-256 key
  ID calculated from that key's canonical public fields. Each signature must
  encode exactly 64 bytes as hexadecimal. Accept SHA-256 target digests encoded
  as exactly 64 lowercase hexadecimal characters. Do not negotiate algorithms
  from server input. Supporting an additional
  signature or digest algorithm requires a reviewed profile change, a trusted
  metadata migration, and compatibility fixtures.

The initial resource limits are: 1 MiB per metadata file; 64 authorized keys
per role; 320 keys total in root metadata; 65,536 delegation keys total;
64 signatures per metadata file; 4,096 package-scoped delegated roles; one
delegation hop from top-level Targets to a package role; 4,096 targets in each
Targets role; 4,096-byte target paths; 64 MiB per target artifact; 256
dependencies per release; 128-byte registry identity tokens and SemVer
requirements; 1,024 sequential root updates per refresh; and 64 JSON container
levels. The
duplicate-key validator additionally bounds each file to 65,536 total object
keys, 8,500,000 candidate comparisons, and 65,536 bytes of key-equality
comparisons; exceeding any of these limits rejects the metadata before trust
state is changed. These limits are part of the profile and require a reviewed
change if they prove too small for a real registry.

## Repository identity and root trust

- Each configured registry has a stable local registry identity and its own
  TUF repository root. Metadata from separate roots is never combined, and a
  package name in one registry cannot authorize a same-named package from a
  different registry.
- The distribution supplies the default root with the client. Additional
  roots require an explicit authenticated out-of-band enrollment operation.
  A repository, mirror, lockfile, package manifest, or environment variable
  provided by the repository cannot silently enroll or replace a root.
- Root updates are processed one version at a time and verified according to
  TUF's old-root and new-root threshold rules. Persist every validated
  intermediate root before continuing. An expired intermediate root does not
  stop a valid sequential rotation; after processing the chain, reject the
  update if the final trusted root is expired at the fixed update start time.
  Skipped, malformed, incorrectly signed, or unauthorized root transitions
  stop the update.
- The root role establishes the keys and thresholds for top-level Targets,
  Snapshot, and Timestamp. Top-level Targets delegates only package-scoped
  authority. Deployment records must identify distinct key holders, role
  thresholds, offline custody, recovery operators, rotation, and emergency
  revocation procedures before production use.
- Root metadata has exactly the four required TUF roles (`root`, `timestamp`,
  `snapshot`, and `targets`), with the optional `mirrors` role allowed. Reject
  unknown roles, more than 64 key IDs in any role, and more than 320 keys in
  the root key map.
- Require `consistent_snapshot: true` in every trusted root. Reject missing or
  false values so the client uses versioned metadata and hash-prefixed target
  names as required by this profile.

## Roles, package authority, and target identity

- Validate root, timestamp, snapshot, top-level targets, and each required
  delegated targets role using the ordered client workflow in TUF v1.0.36.
  Require signed expiry, monotonic metadata versions, snapshot references, and
  hashes/lengths so stale, mixed, or rollback metadata cannot be accepted.
- Package release authority is a delegated Targets role scoped to the
  normalized package namespace; its role name is `package-<name>` so valid
  package names cannot collide with TUF's top-level role names. Its path is
  exactly `packages/<name>/*/*.tar`. Top-level Targets metadata
  must not directly list targets under `packages/`; each package target must
  be reached through its package-scoped delegation. Each such delegation is
  terminating and uses exactly `packages/<name>/*/*.tar` in its `paths` field,
  with no `path_hash_prefixes`; package path scopes are disjoint, so a later
  role cannot provide a fallback target for the same namespace. Delegation
  depth is limited to one hop: a package-scoped role may list its release
  targets but may not delegate further. Only signatures from keys authorized
  for the active role count toward its threshold. Unknown or unauthorized
  signatures never count; insufficient valid signatures, unsupported trusted
  algorithms, revoked keys, or a namespace mismatch are hard failures.
- The logical target path is
  `packages/<normalized-name>/<exact-version>/<sha256>.tar`. The repository
  sets TUF consistent snapshots to true. A package role has at most one
  archive for each exact stable version. The target's TUF length and SHA-256
  digest describe the exact deterministic ustar archive bytes; the client
  rechecks both before parsing or extracting the archive. The stored file is
  `packages/<normalized-name>/<exact-version>/<sha256>.<sha256>.tar`, because TUF
  puts the digest before the name of every target of such a repository.
- Each target has an authenticated `custom.elisapkg` object. Version 1 contains
  exactly `schema-version`, `registry`, `package`, `version`, `dependencies`,
  `elisa`, `archive-format`, and `status`. Version 2 contains exactly these and
  `description`, and is what `registry release` writes. `schema-version` is
  integer `1` or `2`. `description` is a string of at most 512 bytes of UTF-8
  with no control characters (U+0000 to U+001F, U+007F, U+0080 to U+009F), and
  may be empty. `registry release` takes it from the archive's manifest, turns
  each control character into a space, joins runs of spaces, trims both ends,
  and cuts it after the last whole character that fits;
  `registry` is a stable configured identity token (1–128 lowercase ASCII
  letters, digits, `.`, `_`, `:`, or `-`, starting with a letter or digit);
  `package` and `version` match the package role and target path;
  `dependencies` is an array of at most 256 objects, each with exactly
  `registry`, `package`, and `requirement`; `elisa` is a SemVer requirement;
  and `archive-format` is `ustar-v1`. Dependency package names and registry
  identities use the same normalized forms, and duplicate registry/package
  pairs are rejected. Unknown fields at any custom schema level are rejected.
  The `elisa` value is syntax-checked as a stable requirement, but this release
  does not compare it against local compiler versions or capabilities.
  Requirements are 1–128 ASCII bytes and use a stable three-component version
  with no prerelease or build metadata: an exact version, `^VERSION`,
  `~VERSION`, one comparison (`<`, `<=`, `>`, or `>=`), or a non-empty range
  made from two opposite-direction comparisons. ASCII space, tab, carriage
  return, and line feed may separate operators and versions or surround the
  requirement. Reject malformed versions, overflowed caret/tilde bounds, empty
  ranges, and all other syntax. Elisa's shared requirement parser enforces the
  128-byte cap, while the TUF metadata boundary independently rejects malformed
  syntax before exposing custom metadata.
- The configured registry identity is supplied by local registry configuration
  and must match every release target's `custom.elisapkg.registry`. It is a
  stable label bound to the independently provisioned TUF root; it is not a
  URL, credential, or trust root. `status` is exactly `published`, `yanked`, or
  `revoked`: fresh resolution excludes yanked versions, an existing lock may
  retain a yanked version with a warning, and revoked versions are always
  rejected, including for locked selections. This status is authenticated
  package policy; metadata expiry still bounds offline revocation delay.
- The client checks the custom identity fields against the role scope and target
  path. It compares dependency declarations with the packaged manifest before
  accepting the package graph.
- Package metadata cannot supply arbitrary fetch URLs, executable hooks,
  compiler commands, alternate roots, or cryptographic policy. The client
  selects targets only through configured repository policy and TUF metadata.
  Mirrors are untrusted byte sources; all downloaded metadata and archive bytes
  must still match authenticated TUF references.
- HTTPS is required for configured remote origins. TLS protects credentials
  and availability but does not establish package authenticity. Credentials
  are bound to the configured origin and are never forwarded across redirects
  to another origin.

## Freshness, persistence, and offline behavior

- Each role's maximum expiry horizon and refresh schedule must be explicitly
  bounded in the deployment profile. elisapkg writes timestamps that are valid
  for 7 days, snapshots for 90 days, and all other files for one year
  (D-026, D-027). At refresh start, capture one fixed
  update time and use it for every expiry decision in that metadata chain. The
  client rejects expired active role metadata, including the final trusted
  root, and detects wall-clock rollback against persisted trusted observations.
  During sequential root rotation, an expired intermediate root may be used
  only to verify and persist the next root; after the chain is processed, the
  final root must be unexpired at the fixed update start time.
- Persist accepted metadata versions and hashes atomically in protected
  per-user state outside the project. Cache receipts are not authority: offline
  use must revalidate the cached TUF chain, expiry policy, metadata identities,
  and target bytes under the stored trust state.
- A lockfile constrains package selections but cannot select a root, signer,
  target URL, role, or policy. Resolution, fetch, frozen/offline use, and
  installation all verify the same registry, namespace, package, version,
  dependency, and target-digest bindings.
- Offline operation cannot learn about a newly issued revocation. The default
  policy fails when required metadata is expired or unavailable; any archival
  exception must be a distinct, explicit policy with visible limitations and
  separate review.

## Publisher authorization and limits

The package-scoped Targets delegation authorizes which release keys may
publish exact package target metadata and archive digests. TUF does not prove
that the source is safe or that the archive was built from a claimed commit.
Build provenance, CI signer isolation, short-lived publication credentials,
and malicious-but-authorized package risks remain separate controls under
release gates in `docs/security.md`.

The local file-backed registry documented in `docs/registry.md` is a test
fixture only. Its custom `index`, JSON payload, and detached Ed25519 signatures
are not a TUF wire format, an alternative trust path, or a network-compatible
precursor. Its tests may be retained to cover Elisa policy and filesystem
boundaries, but production trust must come from the full TUF chain above.

## Required conformance and security evidence

One rule here is stricter than TUF: a timestamp or snapshot must give the length
and SHA-256 digest of each file it describes, which TUF leaves optional. The
conformance suite's metadata must therefore include both.

Before network support is enabled, fixtures must cover:

- run the official TUF conformance suite against the exact client build and
  pinned specification version; require every applicable security test to pass,
  with skips or expected failures individually justified and reviewed;
- known-good metadata generated independently by a conformant TUF tool;
- `spec_version` values `1.0.0`, `1.0.31`, and `1.0.36` accepted, while `1.0.37`,
  `1.1.0`, `2.0.0`, malformed versions, prerelease versions, and build-metadata
  suffixes are rejected;
- root bootstrap, sequential root rotation, old/new threshold failures, and
  recovery from revoked or compromised role keys;
- valid signatures from unauthorized keys and valid delegated signatures
  outside the package namespace are rejected when the authorized role
  threshold is not met; an otherwise valid threshold is unaffected by an
  extra unknown signature, while duplicate key IDs in a metadata signature
  array are rejected as malformed;
- wrong repository, package, version, dependency, compiler, target path, size,
  and digest bindings;
- an expired intermediate root accepted only within a valid sequential
  rotation, and an expired final root, targets, snapshot, or timestamp rejected;
  rollback, freeze, fast-forward, equivocation, and mixed-metadata attempts;
- malformed JSON, duplicate keys, oversized metadata, delegation-depth and
  target-count limits, unsupported algorithms, and canonicalization edge cases;
- cache modification, concurrent trust-state updates, restored old state,
  clock rollback, offline/frozen use, and installation with stale or revoked
  trust evidence;
- parser fuzzing and an independent review of the trust adapter, cryptographic
  provider, key custody, network credential handling, and FFI boundary.

Remote `fetch`, `publish`, and `install NAME` remain disabled until all required
fixtures pass and the independent security review has no unresolved
release-blocking findings.
