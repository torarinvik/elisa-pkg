#!/usr/bin/env python3
"""Check which TUF roots are trusted, and which may replace a trusted one."""

from __future__ import annotations

import calendar
import copy
import json
from pathlib import Path
import subprocess
import tempfile

from fixtures import CODES, ROOT, Signer, compile_probe


PROBE = f'''include "{ROOT / "src/tuf/root.elisa"}"

def read(path: cstr) -> darray[u8] can[Memory.Allocate, Abort.Panic, Unsafe.PointerCast]:
    content: mutable darray[u8] = []
    read_file: bool = Platform::read_bounded_file(ByteText::with_text([], path), 4194304.usize(), &content)
    content if read_file else []

# `initial ROOT` and `successor TRUSTED ROOT` exit with the check's code;
# `expired ROOT SECONDS` exits with 101 when expired and 100 when not.
def main(argument_count: i64, argument_vector: mutable void&) -> i64 can[Memory.Allocate, Abort.Panic, Unsafe.PointerCast]:
    arguments: cstr&& = argument_vector.cast[cstr&&]
    root: darray[u8] = read(arguments[2].cast[cstr])
    return TufRoot::verify_initial(root).i64() if argument_count == 3
    other: darray[u8] = read(arguments[3].cast[cstr])
    return TufRoot::verify_successor(root, other).i64() if Platform::c_string_equal(arguments[1].cast[cstr], "successor")
    now: mutable u64 = 0.u64()
    return 90 if not ByteText::parse_unsigned_decimal(other, 0.usize(), other.count, &now)
    101 if TufHeader::expired(root, now) else 100
'''

ROLES = ("root", "timestamp", "snapshot", "targets")


def root_for(signers: list[Signer], threshold: int, version: int = 1) -> dict[str, object]:
    role = {"keyids": [signer.identifier for signer in signers], "threshold": threshold}
    return {"_type": "root", "spec_version": "1.0.31", "version": version, "expires": "2030-01-02T03:04:05Z", "consistent_snapshot": True,
            "keys": {signer.identifier: signer.key for signer in signers}, "roles": {name: dict(role) for name in ROLES}}


class Checks:
    def __init__(self, probe: Path, work: Path) -> None:
        self.probe, self.work = probe, work

    def write(self, name: str, signed: object, signers: list[Signer]) -> Path:
        path = self.work / name
        path.write_text(json.dumps({"signed": signed, "signatures": [signer.sign(signed) for signer in signers]}), encoding="utf-8")
        return path

    def run(self, *arguments: object) -> int:
        return subprocess.run([str(self.probe), *map(str, arguments)], timeout=60, check=False).returncode

    def expect(self, description: str, code: int, expected: str) -> None:
        names = {index: name for name, index in CODES.items()}
        assert code == CODES[expected], f"{description}: expected {expected}, got {names.get(code, code)}"


def check_initial(checks: Checks, first: Signer, second: Signer, stranger: Signer) -> None:
    good = root_for([first, second], 2)

    def expect(description: str, expected: str, signers: list[Signer] | None = None, **changes: object) -> None:
        signed = {**copy.deepcopy(good), **changes}
        signed = {name: value for name, value in signed.items() if value != "absent"}
        path = checks.write("initial.json", signed, [first, second] if signers is None else signers)
        checks.expect(description, checks.run("initial", path), expected)

    def roles(**changes: object) -> dict[str, object]:
        merged = {**copy.deepcopy(good["roles"]), **changes}
        return {name: value for name, value in merged.items() if value != "absent"}

    listed = good["roles"]["root"]["keyids"]
    expect("a good root", "WellFormed")
    expect("a root with mirrors", "WellFormed", roles=roles(mirrors={"keyids": listed, "threshold": 1}))
    expect("a root with an unknown field", "WellFormed", note="kept for later")
    expect("too few signatures", "ThresholdInsufficient", [first])
    expect("a stranger's signature", "ThresholdInsufficient", [first, stranger])
    expect("another type", "MalformedMetadata", _type="targets")
    expect("no type", "MalformedMetadata", _type="absent")
    expect("a later specification", "UnsupportedSpecVersion", spec_version="1.1.0")
    for version in (0, -1, "1", "absent", 2**64):
        expect(f"version {version}", "MalformedMetadata", version=version)
    for expires in ("2030-01-02", "2030-13-02T03:04:05Z", "2030-02-29T03:04:05Z", "2030-01-02T24:04:05Z", "2030-01-02T03:04:05+01:00", "2030-01-02T03:04:05.5Z", 1893553445, "absent"):
        expect(f"expiry {expires}", "MalformedMetadata", expires=expires)
    for snapshots in (False, "true", 1, "absent"):
        expect(f"consistent_snapshot {snapshots}", "MalformedMetadata", consistent_snapshot=snapshots)
    expect("no keys", "MalformedMetadata", keys="absent")
    expect("no roles", "MalformedMetadata", roles="absent")
    for name in ROLES:
        expect(f"no {name} role", "MalformedRole", roles=roles(**{name: "absent"}))
    expect("an unknown role", "MalformedRole", roles=roles(publisher={"keyids": listed, "threshold": 1}))
    expect("mirrors in place of a required role", "MalformedRole", roles=roles(mirrors={"keyids": listed, "threshold": 1}, targets="absent"))
    expect("threshold zero", "MalformedRole", roles=roles(targets={"keyids": listed, "threshold": 0}))
    expect("an impossible threshold", "InvalidThreshold", roles=roles(targets={"keyids": listed, "threshold": 3}))
    expect("a key listed twice", "DuplicateKeyId", roles=roles(targets={"keyids": [listed[0]] * 2, "threshold": 1}))
    expect("a role with an unlisted key", "MalformedKey", roles=roles(targets={"keyids": [stranger.identifier], "threshold": 1}))
    expect("a key under another ID", "WrongKeyId", keys={**good["keys"], "0" * 64: stranger.key})
    expect("an unused key of another kind", "UnsupportedKeyAlgorithm", keys={**good["keys"], "0" * 64: {**stranger.key, "scheme": "rsa"}})
    expect("too many keys", "ResourceLimit", keys={**good["keys"], **{f"{index:064x}": stranger.key for index in range(319)}})


def check_successors(checks: Checks, first: Signer, second: Signer, stranger: Signer) -> None:
    trusted = checks.write("trusted.json", root_for([first], 1, 7), [first])

    def expect(description: str, expected: str, signers: list[Signer], signed: dict[str, object]) -> None:
        checks.expect(description, checks.run("successor", trusted, checks.write("successor.json", signed, signers)), expected)

    expect("the next version by the same key", "WellFormed", [first], root_for([first], 1, 8))
    expect("a new key, signed by both", "WellFormed", [first, second], root_for([second], 1, 8))
    expect("a new key, signed only by the old one", "ThresholdInsufficient", [first], root_for([second], 1, 8))
    expect("a new key, signed only by itself", "ThresholdInsufficient", [second], root_for([second], 1, 8))
    expect("a higher threshold that is not reached", "ThresholdInsufficient", [first], root_for([first, second], 2, 8))
    expect("a stranger's root", "ThresholdInsufficient", [stranger], root_for([stranger], 1, 8))
    for version in (6, 7, 9):
        expect(f"version {version} after 7", "UnexpectedVersion", [first], root_for([first], 1, version))
    expect("an expired next version", "WellFormed", [first], {**root_for([first], 1, 8), "expires": "2001-01-01T00:00:00Z"})
    expect("a malformed next version", "MalformedMetadata", [first], {**root_for([first], 1, 8), "consistent_snapshot": False})


def check_expiry(checks: Checks, first: Signer) -> None:
    for year, month, day, hour, minute, second in ((1970, 1, 1, 0, 0, 1), (2000, 2, 29, 23, 59, 59), (2026, 12, 15, 9, 30, 0), (2100, 3, 1, 0, 0, 0), (9999, 12, 31, 23, 59, 59)):
        expires = f"{year:04}-{month:02}-{day:02}T{hour:02}:{minute:02}:{second:02}Z"
        seconds = calendar.timegm((year, month, day, hour, minute, second))
        root = checks.write("expiring.json", {**root_for([first], 1), "expires": expires}, [first])
        for now, expected in ((seconds - 1, 100), (seconds, 101), (seconds + 1, 101)):
            (checks.work / "now").write_text(str(now), encoding="utf-8")
            code = checks.run("expired", root, checks.work / "now")
            assert code == expected, f"{expires} at {now}: expected {expected}, got {code}"


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="elisapkg-tuf-root-") as raw:
        # OpenSSL inputs and the probe's reads refuse symbolic links.
        work = Path(raw).resolve()
        checks = Checks(compile_probe(work, PROBE), work)
        first, second, stranger = (Signer(work, name) for name in ("first", "second", "stranger"))
        check_initial(checks, first, second, stranger)
        check_successors(checks, first, second, stranger)
        check_expiry(checks, first)
    print("TUF root regression passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
