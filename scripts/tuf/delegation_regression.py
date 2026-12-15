#!/usr/bin/env python3
"""Check that only a package's own keys can publish it."""

from __future__ import annotations

import copy
from pathlib import Path
import tempfile

from fixtures import NOW, ROOT, Checks, Repository, Signer, compile_probe, described, signed


PROBE = f'''include "{ROOT / "src/tuf/delegations.elisa"}"

def read(path: cstr) -> darray[u8] can[Memory.Allocate, Abort.Panic, Unsafe.PointerCast]:
    content: mutable darray[u8] = []
    read_file: bool = Platform::read_bounded_file(ByteText::with_text([], path), 4194304.usize(), &content)
    content if read_file else []

# `TARGETS`, or `PACKAGE FILE SNAPSHOT TARGETS`, exits with the check's code.
def main(argument_count: i64, argument_vector: mutable void&) -> i64 can[Memory.Allocate, Abort.Panic, Unsafe.PointerCast]:
    arguments: cstr&& = argument_vector.cast[cstr&&]
    return TufDelegations::problem(read(arguments[1].cast[cstr])).i64() if argument_count == 2
    package: darray[u8] = ByteText::with_text([], arguments[1].cast[cstr])
    TufDelegations::verify_package(read(arguments[2].cast[cstr]), package, read(arguments[3].cast[cstr]), read(arguments[4].cast[cstr]), {NOW}.u64()).i64()
'''


def role(package: str, signers: list[Signer], **changes: object) -> dict[str, object]:
    content = {"name": f"package-{package}", "keyids": [signer.identifier for signer in signers], "threshold": 1, "terminating": True,
               "paths": [f"packages/{package}/*/*.tar"], **changes}
    return {name: value for name, value in content.items() if value != "absent"}


def targets_for(roles: object, signers: list[Signer], **content: object) -> dict[str, object]:
    return signed("targets", 5, **{"targets": {}, "delegations": {"keys": {signer.identifier: signer.key for signer in signers}, "roles": roles}, **content})


def check_delegations(repository: Repository, alpha: Signer, beta: Signer) -> None:
    def expect(description: str, expected: str, content: dict[str, object]) -> None:
        repository.checks.expect(description, repository.checks.run(repository.write("targets", content, "case")), expected)

    def expect_role(description: str, expected: str, **changes: object) -> None:
        expect(f"a role with {description}", expected, targets_for([role("beta", [beta]), role("alpha", [alpha], **changes)], [alpha, beta]))

    expect("no packages", "WellFormed", signed("targets", 5, targets={}))
    expect("an empty list", "WellFormed", targets_for([], []))
    expect("two packages", "WellFormed", targets_for([role("beta", [beta]), role("alpha", [alpha])], [alpha, beta]))
    expect("another file beside the packages", "WellFormed", targets_for([], [], targets={"notice.txt": {"length": 1}}))
    expect("a package listed directly", "MalformedMetadata", targets_for([], [], targets={"packages/alpha/1.0.0/x.tar": {"length": 1}}))
    expect("no targets", "MalformedMetadata", targets_for([], [], targets=[]))
    expect("delegations that are no object", "MalformedDelegation", targets_for([], [], delegations=[]))
    expect("delegations without keys", "MalformedDelegation", targets_for([], [], delegations={"roles": []}))
    expect("delegations without roles", "MalformedDelegation", targets_for([], [], delegations={"keys": {}}))
    expect("text for a role", "MalformedDelegation", targets_for(["package-alpha"], [alpha]))
    expect("two roles for one package", "MalformedDelegation", targets_for([role("alpha", [alpha]), role("beta", [beta]), role("alpha", [beta])], [alpha, beta]))
    expect_role("two keys", "WellFormed", keyids=[alpha.identifier, beta.identifier], threshold=2)
    for description, name in (("a top-level name", "targets"), ("no package in its name", "package-"), ("no name", "absent")):
        expect_role(description, "MalformedDelegation", name=name)
    for package in ("Al pha", "..", "a/b", "*"):
        expect(f"a package named {package}", "MalformedDelegation", targets_for([role(package, [alpha])], [alpha]))
    for description, paths in (("another package's path", ["packages/beta/*/*.tar"]), ("a second path", ["packages/alpha/*/*.tar", "packages/beta/*/*.tar"]), ("every path", ["packages/*/*/*.tar"]),
                               ("no path", []), ("text for its paths", "packages/alpha/*/*.tar"), ("a path that is no text", [1]), ("paths left out", "absent")):
        expect_role(description, "MalformedDelegation", paths=paths)
    expect_role("hashed paths as well", "MalformedDelegation", path_hash_prefixes=["00"])
    for terminating in (False, "true", "absent"):
        expect_role(f"terminating {terminating}", "MalformedDelegation", terminating=terminating)
    expect_role("no keys", "MalformedRole", keyids=[])
    expect_role("threshold zero", "MalformedRole", threshold=0)
    expect_role("an impossible threshold", "InvalidThreshold", threshold=2)
    expect_role("a key listed twice", "DuplicateKeyId", keyids=[alpha.identifier] * 2)
    # As many packages as fit in the profile's 1 MiB file, and a few too many.
    expect("a large registry", "WellFormed", targets_for([role(f"p{number}", [alpha]) for number in range(4000)], [alpha]))


def check_packages(repository: Repository, alpha: Signer, beta: Signer) -> None:
    targets = repository.write("targets", targets_for([role("beta", [beta]), role("alpha", [alpha])], [alpha, beta]), "packages")
    release = signed("targets", 2, targets={})

    def expect(description: str, expected: str, content: dict[str, object] = release, signers: list[Signer] | None = None, package: str = "alpha", listed: str = "package-alpha.json", version: int = 2) -> None:
        path = repository.checks.write("case.json", copy.deepcopy(content), [alpha] if signers is None else signers)
        snapshot = repository.write("snapshot", signed("snapshot", 4, meta={"targets.json": described(targets, 5), listed: described(path, version)}), "packages-snapshot")
        repository.checks.expect(description, repository.checks.run(package, path, snapshot, targets), expected)

    expect("a package signed by its own key", "WellFormed")
    expect("a package signed by another package's key", "ThresholdInsufficient", signers=[beta])
    expect("a package signed by the registry's own key", "ThresholdInsufficient", signers=[repository.signers["targets"]])
    expect("a package without a signature", "ThresholdInsufficient", signers=[])
    expect("a package the registry does not have", "UnknownPackage", package="gamma")
    expect("no package name", "UnknownPackage", package="")
    expect("a package the snapshot does not list", "WrongReference", listed="package-beta.json")
    expect("one package's file offered as another's", "WrongReference", package="beta")
    expect("another package's listing", "ThresholdInsufficient", package="beta", listed="package-beta.json")
    expect("another version than listed", "WrongReference", version=3)
    expect("an expired file", "ExpiredMetadata", {**release, "expires": "2026-12-15T12:00:00Z"})
    expect("another type", "MalformedMetadata", {**release, "_type": "snapshot"})
    expect("rights passed on", "MalformedDelegation", {**release, "delegations": {"keys": {}, "roles": []}})


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="elisapkg-tuf-delegation-") as raw:
        # OpenSSL inputs and the probe's reads refuse symbolic links.
        work = Path(raw).resolve()
        repository = Repository(Checks(compile_probe(work, PROBE), work), work)
        alpha, beta = Signer(work, "alpha"), Signer(work, "beta")
        check_delegations(repository, alpha, beta)
        check_packages(repository, alpha, beta)
    print("TUF delegation regression passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
