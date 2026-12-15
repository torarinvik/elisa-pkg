#!/usr/bin/env python3
"""Add signatures made by OpenSSL to a package's file, and refuse all others."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import tempfile

from fixtures import ROOT, Signer, canonical, compile_probe, signed


PROBE = f'''include "{ROOT / "src/platform.elisa"}"
include "{ROOT / "src/cli/output.elisa"}"
include "{ROOT / "src/tuf/signing.elisa"}"

def content(path: cstr) -> darray[u8] can[Memory.Allocate, Abort.Panic, Unsafe.PointerCast]:
    loaded: mutable darray[u8] = []
    read: bool = Platform::read_bounded_file(ByteText::with_text([], path), 4194304.usize(), &loaded)
    loaded if read else []

# `unsigned SIGNED` prints a file without signatures. `PACKAGE FILE TARGETS
# SIGNATURE` prints the file with the signature and exits with the code.
def main(argument_count: i64, argument_vector: mutable void&) -> i64 can[Global{{Read,Write}}, Console.Write, Memory.Allocate, Abort.Panic, Unsafe.PointerCast]:
    can Global{{Read,Write}}:
        arguments: cstr&& = argument_vector.cast[cstr&&]
        if argument_count == 3:
            CliOutput::write_bytes(1, TufSigning::unsigned(content(arguments[2].cast[cstr])))
            return 0
        result: mutable darray[u8] = ByteText::with_text([], "left over")
        code: TufSigning::Code = TufSigning::with_package_signature(content(arguments[2].cast[cstr]), ByteText::with_text([], arguments[1].cast[cstr]), content(arguments[3].cast[cstr]), content(arguments[4].cast[cstr]), &result)
        CliOutput::write_bytes(1, result)
        code.i64()
'''

CODES = ("Complete", "MoreNeeded", "WrongSignature", "AlreadySigned", "UnknownPackage", "Malformed")


class Signing:
    def __init__(self, probe: Path, work: Path) -> None:
        self.probe, self.work = probe, work
        self.file, self.targets, self.signature = work / "package.json", work / "targets.json", work / "signature"

    def registry(self, threshold: int, *signers: Signer) -> None:
        """Let these keys sign for `alpha`, and nobody for another package."""
        role = {"name": "package-alpha", "keyids": [signer.identifier for signer in signers], "threshold": threshold, "terminating": True, "paths": ["packages/alpha/*/*.tar"]}
        delegations = {"keys": {signer.identifier: signer.key for signer in signers}, "roles": [role]}
        self.targets.write_text(json.dumps({"signed": signed("targets", 5, targets={}, delegations=delegations), "signatures": []}), encoding="utf-8")

    def start(self, content: object) -> None:
        """Begin with the file elisapkg makes around the bytes to sign."""
        source = self.work / "signed.json"
        source.write_text(canonical(content), encoding="utf-8")
        result = subprocess.run([str(self.probe), "unsigned", str(source)], capture_output=True, timeout=60, check=True)
        assert json.loads(result.stdout) == {"signatures": [], "signed": content}
        self.file.write_bytes(result.stdout)

    def add(self, description: str, expected: str, signature: bytes, package: str = "alpha") -> dict[str, object] | None:
        self.signature.write_bytes(signature)
        result = subprocess.run([str(self.probe), package, str(self.file), str(self.targets), str(self.signature)], capture_output=True, text=True, timeout=60, check=False)
        actual = CODES[result.returncode] if 0 <= result.returncode < len(CODES) else result.returncode
        assert actual == expected, f"{description}: expected {expected}, got {actual}"
        if expected not in ("Complete", "MoreNeeded"):
            assert result.stdout == "", f"{description}: {result.stdout}"
            return None
        self.file.write_text(result.stdout, encoding="utf-8")
        added = json.loads(result.stdout)
        assert result.stdout == canonical(added) + "\n", f"{description}: not the canonical form"
        return added


def raw(signer: Signer, content: object) -> bytes:
    return bytes.fromhex(signer.sign(content)["sig"])


def check_one_key(signing: Signing, alpha: Signer, stranger: Signer) -> None:
    content = signed("targets", 2, targets={})
    good = raw(alpha, content)
    signing.registry(1, alpha)
    signing.start(content)
    for description, signature in (
        ("another key", raw(stranger, content)),
        ("other content", raw(alpha, signed("targets", 3, targets={}))),
        ("a changed signature", bytes([good[0] ^ 1]) + good[1:]),
        ("a short signature", good[:63]),
        ("a long signature", good + b"\n"),
        ("no signature", b""),
    ):
        signing.add(description, "WrongSignature", signature)
    signing.add("a package the registry does not have", "UnknownPackage", good, "beta")
    assert signing.add("the publisher's signature", "Complete", good) == {"signatures": [alpha.sign(content)], "signed": content}
    signing.add("the same signature again", "AlreadySigned", good)


def check_two_keys(signing: Signing, alpha: Signer, second: Signer, third: Signer) -> None:
    content = signed("targets", 2, targets={})
    signing.registry(2, alpha, second, third)
    signing.start(content)
    assert signing.add("the first of two", "MoreNeeded", raw(second, content))["signatures"] == [second.sign(content)]
    signing.add("the same key twice", "AlreadySigned", raw(second, content))
    assert signing.add("the second of two", "Complete", raw(alpha, content))["signatures"] == [second.sign(content), alpha.sign(content)]
    assert len(signing.add("one more than needed", "Complete", raw(third, content))["signatures"]) == 3


def check_malformed(signing: Signing, alpha: Signer) -> None:
    content = signed("targets", 2, targets={})
    signing.registry(1, alpha)
    for description, text in (
        ("no file", ""),
        ("text that is not JSON", "{"),
        ("no signature list", json.dumps({"signed": content})),
        ("no signed content", json.dumps({"signatures": []})),
        ("a signature that names no key", json.dumps({"signed": content, "signatures": [{"sig": "00"}]})),
    ):
        signing.file.write_text(text, encoding="utf-8")
        signing.add(description, "Malformed", raw(alpha, content))


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="elisapkg-tuf-signing-") as directory:
        work = Path(directory).resolve()
        signing = Signing(compile_probe(work, PROBE), work)
        alpha, second, third = (Signer(work, name) for name in ("alpha", "second", "third"))
        check_one_key(signing, alpha, second)
        check_two_keys(signing, alpha, second, third)
        check_malformed(signing, alpha)
    print("TUF signing regression passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
