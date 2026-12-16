#!/usr/bin/env python3
"""Give the code that reads registry files thousands of damaged ones.

A registry's files come from a server that is not trusted. For each damaged file
this checks that elisapkg neither crashes nor hangs, and that Python agrees with
whatever elisapkg accepts: on the bytes that a signature covers, on the packages
and releases that are listed, and on the content of an archive.

The files are the same in every run. To try others, set the two numbers:

    ELISAPKG_FUZZ_SEED=7 ELISAPKG_FUZZ_COUNT=100000 python3 scripts/tuf/fuzzing/registry_files_regression.py
"""

from __future__ import annotations

import base64
import binascii
import copy
import io
import json
import os
from pathlib import Path
import random
import subprocess
import sys
import tarfile
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from archive_fixture import manifest, release
from fixtures import CODES, OPENSSL, ROOT, canonical, compile_probe
from registry_fixture import Registry, needs


SEED = int(os.environ.get("ELISAPKG_FUZZ_SEED", "1"))
# How many damaged files of each kind.
COUNT = int(os.environ.get("ELISAPKG_FUZZ_COUNT", "1500"))
# One process reads this many, so a crash is found quickly.
BATCH = 250
WELL_FORMED = CODES["WellFormed"]

PROBE = f'''include "{ROOT / "src/platform.elisa"}"
include "{ROOT / "src/archive.elisa"}"
include "{ROOT / "src/cli/output.elisa"}"
include "{ROOT / "src/tuf/canonical_json.elisa"}"
include "{ROOT / "src/tuf/catalog.elisa"}"
include "{ROOT / "src/tuf/delegations.elisa"}"
include "{ROOT / "src/tuf/header.elisa"}"
include "{ROOT / "src/tuf/public_key.elisa"}"
include "{ROOT / "src/tuf/releases.elisa"}"
include "{ROOT / "src/tuf/root.elisa"}"
include "{ROOT / "src/tuf/signing.elisa"}"

def names(items: darray[darray[u8]]&) -> darray[u8] can[Memory.Allocate, Abort.Panic]:
    for index in 0..<items.count |text: mutable darray[u8] = []| -> text:
        text <- ByteText::with_bytes(text, items[index]).push(44)

def versions(items: darray[Solver::Candidate]&) -> darray[u8] can[Memory.Allocate, Abort.Panic]:
    for index in 0..<items.count |text: mutable darray[u8] = []| -> text:
        text <- ByteText::with_decimal(text, items[index].version.major).push(46)
        text <- ByteText::with_decimal(text, items[index].version.minor).push(46)
        text <- ByteText::with_decimal(text, items[index].version.patch).push(44)

def signed_bytes(file: darray[u8]&) -> darray[u8] can[Memory.Allocate, Abort.Panic]:
    return [] if Tuf::precheck_metadata_json(file) != Tuf::ValidationCode.WellFormed
    start: usize = TufHeader::signed_start(file)
    [] if start == TufMembers::missing else CanonicalJson::render(file, start)

def metadata_problem(kind: u8, file: darray[u8]&) -> Tuf::ValidationCode can[Memory.Allocate, Abort.Panic]:
    if kind == 114:
        return TufRoot::problem(file)
    header: Tuf::ValidationCode = TufHeader::problem(file, "targets")
    return header if header != Tuf::ValidationCode.WellFormed
    TufDelegations::problem(file) if kind == 100 else TufReleases::problem(file, ByteText::with_text([], "alpha"), ByteText::with_text([], "main"))

def write_answer(code: u64, first: darray[u8]&, second: darray[u8]&) -> void can[Global{{Read,Write}}, Console.Write, Memory.Allocate, Abort.Panic]:
    can Global{{Read,Write}}:
        line: mutable darray[u8] = ByteText::with_text(ByteText::with_decimal([], code), ":")
        line <- ByteText::with_text(ByteText::with_bytes(line, TufSigning::hexadecimal(first)), ":")
        CliOutput::write_bytes(1, ByteText::with_text(ByteText::with_bytes(line, second), "\\n"))

# Answers one line for each file: what is wrong with it, the bytes it signs or
# holds in hexadecimal, and what it lists.
def answer(kind: u8, file: darray[u8]&) -> void can[Global{{Read,Write}}, Console.Write, Memory.Allocate, Abort.Panic]:
    can Global{{Read,Write}}:
        nothing: darray[u8] = []
        if kind == 97:
            content: mutable darray[u8] = []
            verified: bool = Archive::verify_ustar_archive(file)
            found: bool = Archive::read_ustar_entry(file, ByteText::with_text([], "elisapkg.json"), &content)
            write_answer((0.u64() if verified else 1.u64()) + (0.u64() if found else 2.u64()), content, nothing)
        elif kind == 107:
            write_answer(0.u64(), TufPublicKey::from_pem(file), nothing)
        else:
            code: Tuf::ValidationCode = metadata_problem(kind, file)
            listed: darray[u8] =
                if code != Tuf::ValidationCode.WellFormed or kind == 114:
                    []
                elif kind == 100:
                    names(TufDelegations::packages(file))
                else:
                    versions(TufCatalog::candidates(file, ByteText::with_text([], "alpha"), ByteText::with_text([], "main")))
            write_answer(code.u64(), signed_bytes(file), listed)

# Reads one file that holds many: each has its kind, its length and its bytes.
def main(argument_count: i64, argument_vector: mutable void&) -> i64 can[Global{{Read,Write}}, Console.Write, Memory.Allocate, Abort.Panic, Unsafe.PointerCast]:
    can Global{{Read,Write}}:
        arguments: cstr&& = argument_vector.cast[cstr&&]
        batch: mutable darray[u8] = []
        return 90 if argument_count != 2 or not Platform::read_bounded_file(ByteText::with_text([], arguments[1].cast[cstr]), 67108864.usize(), &batch)
        while cursor + 4.usize() < batch.count |cursor: usize = 0.usize()|:
            cursor <-
                length: usize = batch[cursor + 1.usize()].usize() * 16777216.usize() + batch[cursor + 2.usize()].usize() * 65536.usize() + batch[cursor + 3.usize()].usize() * 256.usize() + batch[cursor + 4.usize()].usize()
                start: usize = cursor + 5.usize()
                answer(batch[cursor], ByteText::with_range([], batch, start, start + length))
                start + length
        0
'''

VALUES = (None, True, False, 0, 1, -1, 2**31, 2**63 - 1, 2**63, 2**64, 10**40, "", "a", "\\", '"', "\0", "é", "\U0001f600", "../x", "a" * 5000, [], {}, [[]], {"a": 1}, [None] * 300, "1.0.31", "2030-02-30T00:00:00Z", "9999-12-31T23:59:60Z")
PIECES = (b'"', b"\\", b"{", b"}", b"[", b"]", b",", b":", b"\\u0000", b"\\ud800", b"\\u00e9", b"\xff", b"\xc0\x80", b"\xed\xa0\x80", b"\0", b"-0", b"1e5", b"1.0", b"01", b"NaN", b"null", b" " * 50, b"[" * 200, b"9" * 60, b"\r\n", b"/")


def places(value: object) -> list[tuple[object, object]]:
    """Every container in `value`, with each of its keys or positions."""
    if not isinstance(value, (dict, list)):
        return []
    keys = list(value) if isinstance(value, dict) else list(range(len(value)))
    return [(value, key) for key in keys] + [place for key in keys for place in places(value[key])]


def damaged_value(chance: random.Random, good: bytes) -> bytes:
    """Valid JSON with a few values changed, removed, renamed or copied."""
    value = copy.deepcopy(json.loads(good))
    for _ in range(chance.randint(1, 3)):
        container, key = chance.choice(places(value))
        action = chance.randrange(5)
        if action == 0:
            del container[key]
        elif action == 1 and isinstance(container, dict):
            container[chance.choice(("", "x", "_type", "keys", "é", str(key) + "/", str(key).upper()))] = container.pop(key)
        elif action == 2:
            container[key] = copy.deepcopy(chance.choice([inner[name] for inner, name in places(value)]))
        elif action == 3 and isinstance(container[key], str) and container[key]:
            text, at = container[key], chance.randrange(len(container[key]))
            container[key] = text[:at] + chance.choice(("", "0", "/", ".", "Z", "\n", text[at] * 2)) + text[at + 1:]
        else:
            container[key] = copy.deepcopy(chance.choice(VALUES))
        if not places(value):
            break
    separators = chance.choice(((",", ":"), (", ", ": "), (" ,\n", " :\t")))
    return json.dumps(value, ensure_ascii=chance.random() < 0.5, separators=separators, sort_keys=chance.random() < 0.3).encode("utf-8", "surrogatepass")


def ambiguous_value(chance: random.Random, good: bytes) -> bytes:
    """JSON that readers may understand differently: a member that is there
    twice, or a number in an unusual form."""
    value = json.loads(good)
    container, key = chance.choice([place for place in places(value) if isinstance(place[0], dict)])
    if chance.random() < 0.5:
        mark, text = '"@again"', json.dumps(key)
        container["@again"] = container[key] if chance.random() < 0.5 else chance.choice(VALUES)
    else:
        numbers = [place for place in places(value) if type(place[0][place[1]]) is int]
        container, key = chance.choice(numbers)
        mark, text = '"@number"', chance.choice(("1.0", "1e0", "1E+0", "-0", "01", "+1", "0x1", "1.", "NaN", "Infinity"))
        container[key] = "@number"
    return json.dumps(value).replace(mark, text).encode()


def damaged_bytes(chance: random.Random, good: bytes) -> bytes:
    """The bytes with a few of them changed, removed, added or copied."""
    data = bytearray(good)
    for _ in range(chance.randint(1, 3)):
        at, length = chance.randrange(len(data) + 1), chance.choice((1, 1, 1, 2, 8, 64, 512))
        action = chance.randrange(6)
        if action == 0 and at < len(data):
            data[at] ^= 1 << chance.randrange(8)
        elif action == 1:
            del data[at:at + length]
        elif action == 2:
            data[at:at] = chance.choice(PIECES)
        elif action == 3:
            source = chance.randrange(len(data) + 1)
            data[at:at] = data[source:source + length]
        elif action == 4 and at < len(data):
            data[at] = chance.choice((0, 9, 34, 48, 57, 92, 127, 255))
        else:
            data[at:at + length] = bytes(chance.randrange(256) for _ in range(min(length, 8)))
    return bytes(data[:chance.randrange(len(data) + 1)] if chance.random() < 0.05 else data)


def unique_members(pairs: list[tuple[str, object]]) -> dict[str, object]:
    assert len(dict(pairs)) == len(pairs), "a repeated member"
    return dict(pairs)


def refuse(text: str) -> object:
    raise AssertionError(f"not a whole number: {text}")


def strictly_read(file: bytes) -> dict[str, object]:
    return json.loads(file.decode("utf-8"), object_pairs_hook=unique_members, parse_float=refuse, parse_constant=refuse)


def check_metadata(kind: str, file: bytes, code: int, signed: bytes, listed: list[str]) -> bool:
    """Compare with Python. Whether elisapkg accepted the file."""
    if code != WELL_FORMED and not signed:
        return False
    content = strictly_read(file)["signed"]
    assert signed == canonical(content).encode("utf-8"), "the signed bytes differ"
    if code != WELL_FORMED:
        return False
    assert content["_type"] == ("root" if kind == "r" else "targets") and type(content["version"]) is int and content["version"] > 0, "a wrong header"
    if kind == "r":
        assert content["consistent_snapshot"] is True and {"root", "timestamp", "snapshot", "targets"} <= set(content["roles"]), "a missing role"
        for name, role in content["roles"].items():
            assert type(role["threshold"]) is int and 1 <= role["threshold"] <= len(set(role["keyids"])) == len(role["keyids"]), f"a wrong threshold for {name}"
            assert set(role["keyids"]) <= set(content["keys"]), f"an unknown key for {name}"
    elif kind == "d":
        roles = content["delegations"]["roles"] if "delegations" in content else []
        # Other targets may be there, and elisapkg never uses them.
        assert not any(path.startswith("packages/") for path in content["targets"]), "a release outside a package's own list"
        assert listed == [role["name"].removeprefix("package-") for role in roles], f"other packages: {listed}"
        for role in roles:
            assert role["terminating"] is True and role["paths"] == [f"packages/{role['name'].removeprefix('package-')}/*/*.tar"], "a role with other paths"
            assert 1 <= role["threshold"] <= len(set(role["keyids"])), "a wrong threshold"
    else:
        usable = set()
        for path, target in content["targets"].items():
            details, digest = target["custom"]["elisapkg"], target["hashes"]["sha256"]
            assert path == f"packages/alpha/{details['version']}/{digest}.tar" and target["length"] > 0, "a path that says something else"
            assert details["package"] == "alpha" and details["registry"] == "main" and details["status"] in ("published", "yanked", "revoked"), "other details"
            if details["status"] != "revoked" and all(needed["registry"] == "main" for needed in details["dependencies"]):
                usable.add(details["version"])
        assert len(listed) == len(set(listed)) and set(listed) <= usable, f"releases {listed}, not {usable}"
        assert len(listed) == len(usable), f"releases {listed}, not {usable}"
    return True


def check_archive(file: bytes, code: int, content: bytes) -> bool:
    # A file without the entry can be a sound archive, but not the reverse.
    assert code != 1, "an entry from a damaged archive"
    if code != 0:
        assert content == b"", "content from a refused archive"
        return False
    with tarfile.open(fileobj=io.BytesIO(file), mode="r:") as archive:
        members = archive.getmembers()
        assert all(member.isreg() and not member.name.startswith("/") and ".." not in member.name.split("/") for member in members), "an unsafe entry"
        assert [member.name for member in members].count("elisapkg.json") == 1 and archive.extractfile("elisapkg.json").read() == content, "other content"
    return True


def check_key(file: bytes, key: bytes) -> bool:
    if not key:
        return False
    text = file.rstrip(b"\r\n")
    assert text.startswith(b"-----BEGIN PUBLIC KEY-----") and text.endswith(b"-----END PUBLIC KEY-----"), "more than one key"
    body = text.removeprefix(b"-----BEGIN PUBLIC KEY-----").removesuffix(b"-----END PUBLIC KEY-----")
    assert base64.b64decode(b"".join(body.split()), validate=True) == binascii.unhexlify("302a300506032b6570032100") + key and len(key) == 32, "another key"
    return True


def check_answer(kind: str, file: bytes, line: bytes) -> bool:
    code, data, listed = line.split(b":", 2)
    data = binascii.unhexlify(data)
    if kind == "a":
        return check_archive(file, int(code), data)
    if kind == "k":
        return check_key(file, data)
    return check_metadata(kind, file, int(code), data, [name for name in listed.decode().split(",") if name])


def good_files(work: Path) -> dict[str, list[bytes]]:
    registry = Registry(work)
    registry.extra = {role: {"expires": "2099-01-01T00:00:00Z"} for role in registry.signers}
    registry.packages = {"alpha": {"1.0.0": needs("beta", "^1.0.0"), "1.1.0": {"status": "yanked"}, "2.0.0": {"status": "revoked"}, "2.1.0": needs("gamma", "^1.0.0", "other")}, "beta": {"1.0.0": {}}}
    folder = registry.publish("fuzzed")
    root = registry.write(work, "fuzzed-root.json", "root", registry.root())
    key = subprocess.run([OPENSSL, "pkey", "-in", str(registry.signers["root"][0].private), "-pubout"], check=True, capture_output=True, timeout=10).stdout
    return {"r": [root.read_bytes()], "d": [(folder / "1.targets.json").read_bytes()], "p": [(folder / "1.package-alpha.json").read_bytes()], "a": [release(manifest())], "k": [key]}


def run_batch(probe: Path, work: Path, files: list[tuple[str, bytes]]) -> int:
    """How many of the files elisapkg accepted."""
    batch = work / "batch"
    batch.write_bytes(b"".join(kind.encode() + len(file).to_bytes(4, "big") + file for kind, file in files))
    result = subprocess.run([str(probe), str(batch)], capture_output=True, timeout=120, check=False)
    lines = result.stdout.split(b"\n")[:-1]
    accepted = 0
    for index, (kind, file) in enumerate(files):
        problem = f"exit {result.returncode}: {result.stderr[-300:]!r}" if index >= len(lines) else ""
        try:
            accepted += 0 if problem else check_answer(kind, file, lines[index])
        except Exception as error:
            problem = f"{type(error).__name__}: {error}"
        if problem:
            kept = ROOT / "build" / "fuzz-failure"
            kept.write_bytes(file)
            raise SystemExit(f"error: a file of kind `{kind}`, kept as {kept}, seed {SEED}: {problem}")
    assert result.returncode == 0 and len(lines) == len(files), f"exit {result.returncode} after {len(lines)} answers"
    return accepted


def main() -> int:
    (ROOT / "build").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="fuzz-", dir=ROOT / "build") as directory:
        work = Path(directory)
        probe, good = compile_probe(work, PROBE), good_files(work)
        for kind, files in good.items():
            assert run_batch(probe, work, [(kind, file) for file in files]) == len(files), f"a good file of kind `{kind}` was refused"
            # Strings seed the same numbers on every Python version.
            chance = random.Random(f"{SEED} {kind}")
            accepted = 0
            for start in range(0, COUNT, BATCH):
                batch = []
                for _ in range(min(BATCH, COUNT - start)):
                    damage = chance.choices((damaged_value, ambiguous_value, damaged_bytes), (5, 1, 4))[0] if kind in "rdp" else damaged_bytes
                    batch.append((kind, damage(chance, chance.choice(files))))
                accepted += run_batch(probe, work, batch)
            print(f"{kind}: {COUNT} damaged files, {accepted} still acceptable")
    print("registry file fuzz regression passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
