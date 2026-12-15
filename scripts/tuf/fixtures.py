"""Keys, signatures and canonical JSON for the TUF tests, made without elisapkg."""

from __future__ import annotations

import calendar
import hashlib
import json
import os
from pathlib import Path
import subprocess


ROOT = Path(__file__).resolve().parents[2]
COMPILER_ROOT = Path(os.environ.get("ELISA_COMPILER_ROOT", ""))
WRAPPER = Path(os.environ.get("ELISA_COMPILER_WRAPPER", COMPILER_ROOT / "scripts/elisac_stage1.sh"))
# macOS's own `openssl` cannot make Ed25519 keys.
OPENSSL = next((path for path in ("/opt/homebrew/opt/openssl@3/bin/openssl", "/opt/homebrew/opt/openssl/bin/openssl", "/usr/local/opt/openssl@3/bin/openssl", "/usr/bin/openssl") if os.access(path, os.X_OK)), "openssl")

# `Tuf::ValidationCode` by name, read from its declaration.
DECLARATION = (ROOT / "src/tuf.elisa").read_text(encoding="utf-8").split("const enum ValidationCode of u8:\n")[1].split("\n\n")[0]
CODES = {name.strip(): index for index, name in enumerate(line for line in DECLARATION.splitlines() if "#" not in line)}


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


def compile_probe(work: Path, program: str) -> Path:
    """Compile an Elisa program that checks the files it is given."""
    source = work / "probe.elisa"
    source.write_text(program, encoding="utf-8")
    compiled = subprocess.run([str(WRAPPER), "-emit", "exe", "-o", str(work / "probe"), str(source)], cwd=work, env=dict(os.environ),
                              text=True, capture_output=True, timeout=240, check=False)
    if compiled.returncode != 0:
        raise SystemExit(f"error: could not compile the TUF probe:\n{compiled.stdout}{compiled.stderr}")
    return work / "probe"


# 2026-12-15T12:00:00Z; the fixtures expire a day later unless a case says so.
NOW = calendar.timegm((2026, 12, 15, 12, 0, 0))

ROLES = ("root", "timestamp", "snapshot", "targets")


def root_for(signers: list[Signer], threshold: int, version: int = 1) -> dict[str, object]:
    role = {"keyids": [signer.identifier for signer in signers], "threshold": threshold}
    return {"_type": "root", "spec_version": "1.0.31", "version": version, "expires": "2030-01-02T03:04:05Z", "consistent_snapshot": True,
            "keys": {signer.identifier: signer.key for signer in signers}, "roles": {name: dict(role) for name in ROLES}}


class Checks:
    """Runs a probe on signed files and compares its exit code."""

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


def described(path: Path, version: int, **changes: object) -> dict[str, object]:
    content = path.read_bytes()
    entry = {"version": version, "length": len(content), "hashes": {"sha256": hashlib.sha256(content).hexdigest()}, **changes}
    return {name: value for name, value in entry.items() if value != "absent"}


def signed(role: str, version: int, **content: object) -> dict[str, object]:
    return {"_type": role, "spec_version": "1.0.31", "version": version, "expires": "2026-12-16T12:00:00Z", **content}


class Repository:
    """One valid chain whose roles each have a key of their own."""

    def __init__(self, checks: Checks, work: Path) -> None:
        self.checks = checks
        self.signers = {name: Signer(work, name) for name in ("root", "timestamp", "snapshot", "targets")}
        self.root_content = root_for(list(self.signers.values()), 1)
        for name, signer in self.signers.items():
            self.root_content["roles"][name]["keyids"] = [signer.identifier]
        self.root = self.write("root", self.root_content)
        self.targets = self.write("targets", signed("targets", 5, targets={}))
        self.snapshot = self.write("snapshot", signed("snapshot", 4, meta={"targets.json": described(self.targets, 5)}))
        self.timestamp = self.write("timestamp", signed("timestamp", 3, meta={"snapshot.json": described(self.snapshot, 4)}))

    def write(self, role: str, content: object, name: str | None = None, signer: str | None = None) -> Path:
        return self.checks.write(f"{name or role}.json", content, [self.signers[signer or role]])
