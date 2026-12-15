#!/usr/bin/env python3
"""Check canonical JSON and role signatures against independently made metadata.

The canonical form is compared with a separate Python implementation of the
OLPC dialect, and OpenSSL makes the keys and signatures.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import random
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[2]
COMPILER_ROOT = Path(os.environ.get("ELISA_COMPILER_ROOT", ""))
WRAPPER = Path(os.environ.get("ELISA_COMPILER_WRAPPER", COMPILER_ROOT / "scripts/elisac_stage1.sh"))
# macOS's own `openssl` cannot make Ed25519 keys.
OPENSSL = next((path for path in ("/opt/homebrew/opt/openssl@3/bin/openssl", "/opt/homebrew/opt/openssl/bin/openssl", "/usr/local/opt/openssl@3/bin/openssl", "/usr/bin/openssl") if os.access(path, os.X_OK)), "openssl")

# `Tuf::ValidationCode` by name, read from its declaration.
DECLARATION = (ROOT / "src/tuf.elisa").read_text(encoding="utf-8").split("const enum ValidationCode of u8:\n")[1].split("\n\n")[0]
CODES = {name.strip(): index for index, name in enumerate(DECLARATION.splitlines())}

PROBE = f'''include "{ROOT / "src/tuf/signatures.elisa"}"

def read(path: cstr) -> darray[u8] can[Memory.Allocate, Abort.Panic, Unsafe.PointerCast]:
    content: mutable darray[u8] = []
    read_file: bool = Platform::read_bounded_file(ByteText::with_text([], path), 4194304.usize(), &content)
    content if read_file else []

# Exits with 100 when FILE's canonical form is EXPECTED, or with the
# signature check's code for METADATA AUTHORITY ROLE.
def main(argument_count: i64, argument_vector: mutable void&) -> i64 can[Memory.Allocate, Abort.Panic, Unsafe.PointerCast]:
    arguments: cstr&& = argument_vector.cast[cstr&&]
    document: darray[u8] = read(arguments[1].cast[cstr])
    other: darray[u8] = read(arguments[2].cast[cstr])
    return 90 if document.count == 0.usize() or other.count == 0.usize()
    if argument_count == 3:
        return 91 if Tuf::precheck_metadata_json(document) != Tuf::ValidationCode.WellFormed
        return 100 if ByteText::equal(CanonicalJson::render(document, Json::root_start(document)), other) else 92
    signed_start: mutable usize = 0.usize()
    signed_end: mutable usize = 0.usize()
    keys_start: mutable usize = 0.usize()
    roles_start: mutable usize = 0.usize()
    role_start: mutable usize = 0.usize()
    ignored_end: mutable usize = 0.usize()
    roles_end: mutable usize = 0.usize()
    root_start: usize = Json::root_start(other)
    found: bool = Json::object_value_span(other, root_start, Json::root_object_end(other, root_start), "signed", &signed_start, &signed_end) and Json::object_value_span(other, signed_start, signed_end, "keys", &keys_start, &ignored_end) and Json::object_value_span(other, signed_start, signed_end, "roles", &roles_start, &roles_end) and Json::object_value_span(other, roles_start, roles_end, arguments[3].cast[cstr], &role_start, &ignored_end)
    return 93 if not found
    TufSignatures::verify_role(document, other, keys_start, role_start).i64()
'''


def canonical(value: object) -> str:
    if isinstance(value, str):
        return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'
    if value is None or isinstance(value, bool):
        return {None: "null", True: "true", False: "false"}[value]
    if isinstance(value, int):
        return str(value)
    if isinstance(value, list):
        return "[" + ",".join(canonical(item) for item in value) + "]"
    return "{" + ",".join(canonical(name) + ":" + canonical(value[name]) for name in sorted(value)) + "}"


def random_value(source: random.Random, depth: int) -> object:
    kind = source.randrange(7 if depth else 4)
    characters = 'ab"\\/\n\t\r\b\f\x01\x7fé€😀  :,{}[]'
    if kind == 0:
        return source.choice([0, 7, -5, 2**63, -(2**70)])
    if kind == 1:
        return source.choice([True, False, None])
    if kind in (2, 3):
        return "".join(source.choice(characters) for _ in range(source.randrange(9)))
    if kind == 4:
        return [random_value(source, depth - 1) for _ in range(source.randrange(5))]
    # Metadata never escapes a member name, so names avoid what JSON must escape.
    return {"".join(source.choice("abzAZ09-_./é€😀") for _ in range(source.randrange(6))): random_value(source, depth - 1)
            for _ in range(source.randrange(7))}


class Signer:
    """An Ed25519 key made by OpenSSL."""

    def __init__(self, work: Path, name: str, **extra: object) -> None:
        self.private = work / f"{name}.pem"
        if not self.private.exists():
            subprocess.run([OPENSSL, "genpkey", "-algorithm", "ED25519", "-out", str(self.private)], check=True, capture_output=True, timeout=10)
        encoded = subprocess.run([OPENSSL, "pkey", "-in", str(self.private), "-pubout", "-outform", "DER"], check=True, capture_output=True, timeout=10).stdout
        self.key = {"keytype": "ed25519", "scheme": "ed25519", "keyval": {"public": encoded[-32:].hex()}, **extra}
        self.identifier = hashlib.sha256(canonical(self.key).encode()).hexdigest()

    def sign(self, signed: object) -> dict[str, str]:
        message = self.private.with_suffix(".message")
        signature = self.private.with_suffix(".signature")
        message.write_bytes(canonical(signed).encode())
        subprocess.run([OPENSSL, "pkeyutl", "-sign", "-rawin", "-inkey", str(self.private), "-in", str(message), "-out", str(signature)],
                       check=True, capture_output=True, timeout=10)
        return {"keyid": self.identifier, "sig": signature.read_bytes().hex()}


def compile_probe(work: Path) -> Path:
    source = work / "probe.elisa"
    source.write_text(PROBE, encoding="utf-8")
    compiled = subprocess.run([str(WRAPPER), "-emit", "exe", "-o", str(work / "probe"), str(source)], cwd=work, env=dict(os.environ),
                              text=True, capture_output=True, timeout=240, check=False)
    if compiled.returncode != 0:
        raise SystemExit(f"error: could not compile the TUF signature probe:\n{compiled.stdout}{compiled.stderr}")
    return work / "probe"


def check_canonical_form(probe: Path, work: Path) -> None:
    source = random.Random(20261215)
    documents = [{}, {"b": 1, "a": [], "aa": {}, "": "é", "B": None, "😀": 1, "￿": 2}]
    documents += [{"value": random_value(source, 4), "other": random_value(source, 3)} for _ in range(150)]
    for number, document in enumerate(documents):
        given, expected = work / "given.json", work / "expected"
        # White space varies, and must not change the result.
        text = json.dumps(document, ensure_ascii=False, indent=number % 3 or None)
        given.write_text(" \n" + text + "\n", encoding="utf-8")
        expected.write_text(canonical(document), encoding="utf-8")
        status = subprocess.run([str(probe), str(given), str(expected)], timeout=30, check=False).returncode
        assert status == 100, (status, document)
    # Spellings Python's writer does not produce.
    given.write_text('{"a":"\\u0041\\/\\u00e9\\u20AC\\ud83d\\ude00\\u0001\\"\\\\"}', encoding="utf-8")
    expected.write_text('{"a":"A/é€😀\x01\\"\\\\"}', encoding="utf-8")
    assert subprocess.run([str(probe), str(given), str(expected)], timeout=30, check=False).returncode == 100


def check_largest_role(probe: Path, work: Path) -> None:
    """4,096 targets, in an order that sorting has to undo, take little time."""
    targets = {f"packages/example/1.0.{number}/{number:064x}.tar": {"length": number, "hashes": {"sha256": "0" * 64}} for number in reversed(range(4096))}
    (work / "given.json").write_text(json.dumps({"signed": {"targets": targets}}), encoding="utf-8")
    (work / "expected").write_text(canonical({"signed": {"targets": targets}}), encoding="utf-8")
    assert subprocess.run([str(probe), str(work / "given.json"), str(work / "expected")], timeout=20, check=False).returncode == 100


def check_signatures(probe: Path, work: Path) -> None:
    first, second, third, stranger = (Signer(work, name) for name in ("first", "second", "third", "stranger"))
    # The same public key under another ID.
    twin = Signer(work, "first", comment="another name for the same key")
    signed = {"_type": "timestamp", "version": 3, "note": 'quote " and slash \\ and é', "spec_version": "1.0.31"}
    other = {**signed, "version": 4}

    def verify(signatures: list[object], keyids: list[str], threshold: object, keys: dict[str, object] | None = None, content: object = signed) -> int:
        known = {signer.identifier: signer.key for signer in (first, second, third, twin)} if keys is None else keys
        metadata, authority = work / "metadata.json", work / "authority.json"
        metadata.write_text(json.dumps({"signatures": signatures, "signed": content}, indent=1), encoding="utf-8")
        authority.write_text(json.dumps({"signed": {"keys": known, "roles": {"timestamp": {"keyids": keyids, "threshold": threshold}}}}), encoding="utf-8")
        return subprocess.run([str(probe), str(metadata), str(authority), "timestamp"], timeout=60, check=False).returncode

    one, two, outside = first.sign(signed), second.sign(signed), stranger.sign(signed)
    both = [first.identifier, second.identifier]
    broken = {"keyid": second.identifier, "sig": "00" * 64}
    renamed = {"0" * 64: first.key}
    foreign = {**first.key, "keytype": "rsa"}
    foreign_identifier = hashlib.sha256(canonical(foreign).encode()).hexdigest()
    cases = [
        ("one of one", verify([one], [first.identifier], 1), "WellFormed"),
        ("two of two", verify([two, one], both, 2), "WellFormed"),
        ("an unknown signature is ignored", verify([outside, one], both, 1), "WellFormed"),
        ("a wrong signature is ignored", verify([broken, one], both, 1), "WellFormed"),
        ("one of two", verify([one], both, 2), "ThresholdInsufficient"),
        ("only an unknown signer", verify([outside], both, 1), "ThresholdInsufficient"),
        ("a wrong signature does not count", verify([broken, one], both, 2), "ThresholdInsufficient"),
        ("another document's signature", verify([first.sign(other)], both, 1), "ThresholdInsufficient"),
        ("changed content", verify([one], both, 1, content=other), "ThresholdInsufficient"),
        ("a known key the role does not list", verify([third.sign(signed)], both, 1), "ThresholdInsufficient"),
        ("one key under two IDs", verify([one, twin.sign(signed)], [first.identifier, twin.identifier], 2), "ThresholdInsufficient"),
        ("a short signature", verify([{**one, "sig": one["sig"][:-2]}], both, 1), "ThresholdInsufficient"),
        ("an uppercase signature", verify([{**one, "sig": "A" * 128}], both, 1), "ThresholdInsufficient"),
        ("no signature", verify([], both, 1), "ThresholdInsufficient"),
        ("the same signature twice", verify([one, one], both, 2), "DuplicateKeyId"),
        ("the same authorized ID twice", verify([one], [first.identifier] * 2, 1), "DuplicateKeyId"),
        ("threshold zero", verify([one], both, 0), "MalformedRole"),
        ("a negative threshold", verify([one], both, -1), "MalformedRole"),
        ("a text threshold", verify([one], both, "1"), "MalformedRole"),
        ("an impossible threshold", verify([one], both, 3), "InvalidThreshold"),
        ("no authorized key", verify([one], [], 1), "MalformedRole"),
        ("a malformed authorized ID", verify([one], ["first"], 1), "MalformedRole"),
        ("a malformed signature ID", verify([{**one, "keyid": "first"}], both, 1), "MalformedSignature"),
        ("a signature without an ID", verify([{"sig": one["sig"]}], both, 1), "MalformedSignature"),
        ("a signature that is no object", verify(["first"], both, 1), "MalformedSignature"),
        ("an ID that is not the key's hash", verify([{**one, "keyid": "0" * 64}], ["0" * 64], 1, renamed), "WrongKeyId"),
        ("an authorized key that is not listed", verify([one], both, 1, {}), "MalformedKey"),
        ("another algorithm", verify([{**one, "keyid": foreign_identifier}], [foreign_identifier], 1, {foreign_identifier: foreign}), "UnsupportedKeyAlgorithm"),
        ("too many signatures", verify([one] * 65, both, 1), "ResourceLimit"),
        ("signed content that is no object", verify([one], both, 1, content=[]), "MalformedSignature"),
    ]
    for description, code, expected in cases:
        assert code == CODES[expected], f"{description}: expected {expected} ({CODES[expected]}), got {code}"


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="elisapkg-tuf-signatures-") as raw:
        # OpenSSL inputs and the probe's reads refuse symbolic links.
        work = Path(raw).resolve()
        probe = compile_probe(work)
        check_canonical_form(probe, work)
        check_largest_role(probe, work)
        check_signatures(probe, work)
    print("TUF signature regression passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
