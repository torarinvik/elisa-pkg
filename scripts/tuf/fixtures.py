"""Keys, signatures and canonical JSON for the TUF tests, made without elisapkg."""

from __future__ import annotations

import hashlib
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
CODES = {name.strip(): index for index, name in enumerate(DECLARATION.splitlines())}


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
