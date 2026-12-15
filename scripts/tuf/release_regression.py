#!/usr/bin/env python3
"""Check which releases a package's signed file may list."""

from __future__ import annotations

import copy
import json
from pathlib import Path
import tempfile

from fixtures import ROOT, Checks, compile_probe, signed


PROBE = f'''include "{ROOT / "src/platform.elisa"}"
include "{ROOT / "src/tuf/releases.elisa"}"

# Checks FILE as the releases of `alpha` in the registry `main`.
def main(argument_count: i64, argument_vector: mutable void&) -> i64 can[Memory.Allocate, Abort.Panic, Unsafe.PointerCast]:
    arguments: cstr&& = argument_vector.cast[cstr&&]
    content: mutable darray[u8] = []
    return 90 if not Platform::read_bounded_file(ByteText::with_text([], arguments[1].cast[cstr]), 4194304.usize(), &content)
    return 91 if Tuf::precheck_metadata_json(content) != Tuf::ValidationCode.WellFormed
    TufReleases::problem(content, ByteText::with_text([], "alpha"), ByteText::with_text([], "main")).i64()
'''

DIGEST = "ab" * 32


def release(version: str = "1.2.3", **details: object) -> dict[str, object]:
    described = {"schema-version": 1, "registry": "main", "package": "alpha", "version": version, "dependencies": [], "elisa": ">=0.1.0",
                 "archive-format": "ustar-v1", "status": "published", **details}
    described = {name: value for name, value in described.items() if value != "absent"}
    return {"length": 2048, "hashes": {"sha256": DIGEST}, "custom": {"elisapkg": described}}


def path(version: str = "1.2.3", digest: str = DIGEST, package: str = "alpha") -> str:
    return f"packages/{package}/{version}/{digest}.tar"


def dependency(**changes: object) -> dict[str, object]:
    return {"registry": "main", "package": "beta", "requirement": "^1.0.0", **changes}


class Releases:
    def __init__(self, checks: Checks) -> None:
        self.checks = checks

    def expect(self, description: str, expected: str, targets: object) -> None:
        file = self.checks.work / "case.json"
        file.write_text(json.dumps({"signed": signed("targets", 2, targets=targets), "signatures": []}), encoding="utf-8")
        self.checks.expect(description, self.checks.run(file), expected)

    def expect_release(self, description: str, expected: str, **details: object) -> None:
        self.expect(description, expected, {path(): release(**details)})


def check_paths(releases: Releases) -> None:
    releases.expect("no releases yet", "WellFormed", {})
    releases.expect("two releases", "WellFormed", {path(): release(), path("1.10.0"): release("1.10.0")})
    releases.expect("releases that are no object", "MalformedMetadata", [])
    releases.expect("two archives of one version", "DuplicateRelease", {path(): release(), path(digest="cd" * 32): {**release(), "hashes": {"sha256": "cd" * 32}}})
    for description, target in (("another package's path", path(package="beta")), ("a longer package name", path(package="alpha-two")), ("a path outside the packages", f"alpha/1.2.3/{DIGEST}.tar"),
                                ("another suffix", path()[:-4] + ".zip"), ("no suffix", path()[:-4]), ("another digest in the path", path(digest="cd" * 32)), ("a short digest", path(digest="ab" * 31)),
                                ("an extra folder", f"packages/alpha/x/1.2.3/{DIGEST}.tar"), ("no version", f"packages/alpha//{DIGEST}.tar"), ("an empty path", "")):
        releases.expect(description, "MalformedRelease", {target: release()})
    for version in ("1.2", "1.2.3-beta", "1.2.3+build", "01.2.3", "v1.2.3", "..", "1.2.3 "):
        releases.expect(f"version {version}", "MalformedRelease", {path(version): release(version)})


def check_targets(releases: Releases) -> None:
    def expect(description: str, expected: str, **changes: object) -> None:
        content = {name: value for name, value in {**copy.deepcopy(release()), **changes}.items() if value != "absent"}
        releases.expect(description, expected, {path(): content})

    expect("the largest archive", "WellFormed", length=64 * 1024 * 1024)
    for length in (64 * 1024 * 1024 + 1, 0, -1, "2048", "absent"):
        expect(f"length {length}", "MalformedRelease", length=length)
    for hashes in ({}, {"sha512": "ab" * 64}, {"sha256": DIGEST, "sha512": "ab" * 64}, {"sha256": DIGEST.upper()}, DIGEST, "absent"):
        expect(f"hashes {hashes}", "MalformedRelease", hashes=hashes)
    expect("no details", "MalformedRelease", custom="absent")
    expect("empty details", "MalformedRelease", custom={})
    expect("details for another tool as well", "MalformedRelease", custom={**release()["custom"], "other": {}})
    expect("an extra member", "MalformedRelease", url="https://example.invalid/alpha.tar")
    releases.expect("text for a release", "MalformedRelease", {path(): "alpha"})


def check_details(releases: Releases) -> None:
    for status in ("yanked", "revoked"):
        releases.expect_release(f"a {status} release", "WellFormed", status=status)
    for name in release()["custom"]["elisapkg"]:
        releases.expect_release(f"no {name}", "MalformedRelease", **{name: "absent"})
    for name, value in (("schema-version", 2), ("schema-version", "1"), ("registry", "other"), ("package", "beta"), ("version", "1.2.4"), ("elisa", "newest"), ("elisa", "1.0.0-beta"),
                        ("archive-format", "zip"), ("status", "Published"), ("status", True), ("hook", "run me")):
        releases.expect_release(f"{name} {value}", "MalformedRelease", **{name: value})


def check_dependencies(releases: Releases) -> None:
    releases.expect_release("dependencies in two registries", "WellFormed", dependencies=[dependency(), dependency(registry="other"), dependency(package="gamma", requirement=">=1.0.0 <2.0.0")])
    releases.expect_release("as many dependencies as allowed", "WellFormed", dependencies=[dependency(package=f"p{number}") for number in range(256)])
    releases.expect_release("too many dependencies", "MalformedRelease", dependencies=[dependency(package=f"p{number}") for number in range(257)])
    releases.expect_release("one dependency twice", "MalformedRelease", dependencies=[dependency(), dependency(package="gamma"), dependency(requirement="^2.0.0")])
    for description, value in (("an object", {}), ("names only", ["beta"]), ("no registry", [{"package": "beta", "requirement": "^1.0.0"}]), ("an extra member", [dependency(url="x")]),
                               ("an invalid name", [dependency(package="Beta")]), ("an invalid registry", [dependency(registry="https://example.invalid/")]), ("no requirement", [dependency(requirement="")]),
                               ("an empty range", [dependency(requirement=">2.0.0 <1.0.0")])):
        releases.expect_release(f"dependencies with {description}", "MalformedRelease", dependencies=value)


def check_size(releases: Releases) -> None:
    # As many releases as fit in the profile's 1 MiB file.
    releases.expect("a long history", "WellFormed", {path(f"1.0.{number}"): release(f"1.0.{number}") for number in reversed(range(2000))})


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="elisapkg-tuf-release-") as raw:
        # The probe's reads refuse symbolic links.
        work = Path(raw).resolve()
        releases = Releases(Checks(compile_probe(work, PROBE), work))
        for check in (check_paths, check_targets, check_details, check_dependencies, check_size):
            check(releases)
    print("TUF release regression passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
