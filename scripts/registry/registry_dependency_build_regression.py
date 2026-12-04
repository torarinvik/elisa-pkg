#!/usr/bin/env python3
"""Build, run, and check a project whose dependencies come from a signed registry.

Two library releases are published into a file-backed fixture registry signed
with an ephemeral Ed25519 key: `base`, and `greeting`, which depends on `base`
through the registry. An application depends on `greeting`. The regression
proves that a build uses only what `elisapkg fetch` verified and cached, that
it never reads the provider, and that missing or tampered cache evidence and
mixed local and registry graphs fail closed.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time


ROOT = Path(__file__).resolve().parents[2]
BIN = ROOT / "build" / "elisapkg"
BUILD_ROOT = ROOT / "build"
CI_ENABLED = os.environ.get("CI", "").strip().lower() in {"1", "true", "yes"}
REQUIRE_SANDBOX = os.environ.get("ELISAPKG_REQUIRE_SANDBOX_TESTS") == "1" or CI_ENABLED
OPENSSL_CANDIDATES = ("/opt/homebrew/opt/openssl@3/bin/openssl", "/opt/homebrew/opt/openssl/bin/openssl", "/usr/bin/openssl")
ED25519_PUBLIC_PREFIX = bytes.fromhex("302a300506032b6570032100")
GREETING_TEXT = "hello from the registry"


class Fixture:
    """The fixture registry, its signing key, and the environment the CLI runs with."""

    def __init__(self, work: Path) -> None:
        self.work = work
        self.registry = work / "registry"
        self.private_key = work / "signing" / "private.pem"
        self.trust_root = work / "trust" / "key"
        self.openssl = next((candidate for candidate in OPENSSL_CANDIDATES if os.access(candidate, os.X_OK)), "")
        if not self.openssl:
            raise SystemExit("no OpenSSL executable is available for the signed registry fixture")
        self.environment = dict(os.environ)
        self.environment.update(
            ELISAPKG_REGISTRY_DIR=str(self.registry),
            ELISAPKG_REGISTRY_TRUST_ROOT=str(self.trust_root),
            ELISAPKG_TRUST_STATE=str(work / "trust" / "state"),
        )

    def create_signing_key(self) -> None:
        for directory in (self.registry, self.private_key.parent, self.trust_root.parent):
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        subprocess.run([self.openssl, "genpkey", "-algorithm", "ED25519", "-out", str(self.private_key)], check=True)
        self.private_key.chmod(0o600)
        public_der = subprocess.run(
            [self.openssl, "pkey", "-in", str(self.private_key), "-pubout", "-outform", "DER"],
            check=True, stdout=subprocess.PIPE,
        ).stdout
        if len(public_der) != len(ED25519_PUBLIC_PREFIX) + 32 or not public_der.startswith(ED25519_PUBLIC_PREFIX):
            raise SystemExit("OpenSSL emitted an unexpected Ed25519 public-key encoding")
        self.trust_root.write_bytes(public_der[-32:])
        self.trust_root.chmod(0o600)

    def write_signed(self, path: Path, data: bytes, signature_name: str) -> None:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        path.write_bytes(data)
        path.chmod(0o600)
        signature = path.with_name(signature_name)
        subprocess.run([self.openssl, "pkeyutl", "-sign", "-rawin", "-inkey", str(self.private_key),
                        "-in", str(path), "-out", str(signature)], check=True)
        signature.chmod(0o600)

    def publish(self, project: Path, name: str, version: str, dependencies: dict) -> None:
        """Package `project` with elisapkg and publish it as a signed release."""
        require(cli(self, project, "resolve"), 0, f"resolve {name} before packaging")
        require(cli(self, project, "package"), 0, f"package {name}")
        archive = (project / ".elisapkg" / "package.tar").read_bytes()
        release = self.registry / name / version
        release.mkdir(mode=0o700, parents=True, exist_ok=True)
        (release / "archive.tar").write_bytes(archive)
        (release / "archive.tar").chmod(0o600)
        expires = int(time.time()) + 3600
        metadata = {
            "schema-version": 1,
            "algorithm": "ed25519",
            "registry": str(self.registry),
            "package": name,
            "version": version,
            "archive": "archive.tar",
            "archive-size": len(archive),
            "archive-digest": hashlib.sha256(archive).hexdigest(),
            "expires": expires,
        }
        if dependencies:
            metadata["dependencies"] = dependencies
        self.write_signed(release / "metadata.json", (json.dumps(metadata, separators=(",", ":")) + "\n").encode(), "metadata.sig")
        index = (
            "elisapkg-index:1\n"
            f"registry:{self.registry}\n"
            f"package:{name}\n"
            "generation:1\n"
            f"expires:{expires}\n"
            "versions:\n"
            f"{version}\n"
        ).encode("ascii")
        self.write_signed(self.registry / name / "index", index, "index.sig")


def cli(fixture: Fixture, directory: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(BIN), *arguments], cwd=directory, env=fixture.environment, text=True,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=300, check=False,
    )


def require(status: subprocess.CompletedProcess[str], code: int, label: str) -> None:
    if status.returncode != code:
        raise SystemExit(f"{label}: expected exit {code}, got {status.returncode}\n{status.stdout}")


def require_text(status: subprocess.CompletedProcess[str], text: str, label: str) -> None:
    if text not in status.stdout:
        raise SystemExit(f"{label}: output lacks {text!r}\n{status.stdout}")


def sandbox_unavailable(status: subprocess.CompletedProcess[str]) -> bool:
    denied = (
        "sandbox_apply: Operation not permitted" in status.stdout
        or "builds require the macOS Seatbelt sandbox" in status.stdout
    )
    license_missing = "You have not agreed to the Xcode license agreements" in status.stdout
    return denied or (license_missing and not REQUIRE_SANDBOX)


def write_package(project: Path, name: str, kind: str, entry: str, source: str, dependencies: dict,
                  test_source: str = "") -> None:
    """Write a one-target package, with a test target at tests/main.elisa when
    `test_source` is given."""
    targets = [{"name": name, "kind": kind, "entry": entry}]
    sources = {entry: source}
    if test_source:
        targets.append({"name": f"{name}-tests", "kind": "test", "entry": "tests/main.elisa"})
        sources["tests/main.elisa"] = test_source
    for relative, text in sources.items():
        (project / Path(relative).parent).mkdir(mode=0o700, parents=True, exist_ok=True)
        (project / relative).write_text(text, encoding="utf-8")
    (project / "elisapkg.json").write_text(json.dumps({
        "schema-version": 1,
        "package": {"name": name, "version": "1.0.0"},
        "targets": targets,
        "dependencies": dependencies,
    }) + "\n", encoding="utf-8")


def publish_libraries(fixture: Fixture) -> None:
    base = fixture.work / "sources" / "base"
    write_package(base, "base", "lib", "src/lib.elisa",
                  "module Base:\n"
                  "    public:\n"
                  "        def answer() -> i64:\n"
                  "            return 42\n", {})
    fixture.publish(base, "base", "1.0.0", {})
    greeting = fixture.work / "sources" / "greeting"
    dependency = {"base": {"registry": "primary", "version": "^1.0.0"}}
    write_package(greeting, "greeting", "lib", "src/lib.elisa",
                  "module Greeting:\n"
                  "    public:\n"
                  "        def answer() -> i64:\n"
                  "            return Base::answer()\n"
                  "\n"
                  "        def message() -> cstr:\n"
                  f"            return \"{GREETING_TEXT}\"\n", dependency)
    fixture.publish(greeting, "greeting", "1.0.0", dependency)


def create_application(fixture: Fixture) -> Path:
    application = fixture.work / "application"
    write_package(application, "registry-app", "bin", "src/main.elisa",
                  "extern puts(message: cstr) -> i32\n"
                  "\n"
                  "def main() -> i64:\n"
                  "    _ = puts(Greeting::message())\n"
                  "    return 0 if Greeting::answer() == 42 else 1\n",
                  {"greeting": {"registry": "primary", "version": "^1.0.0"}},
                  "def main() -> i64:\n"
                  "    return 0 if Greeting::answer() == Base::answer() else 1\n")
    require(cli(fixture, application, "resolve"), 0, "resolve the application's registry graph")
    lock = json.loads((application / "elisapkg.lock").read_text(encoding="utf-8"))
    selected = {record["name"]: record["version"] for record in lock["packages"]}
    if lock["lock-version"] != 3 or selected != {"base": "1.0.0", "greeting": "1.0.0"}:
        raise SystemExit(f"the application did not lock its registry graph: {lock!r}")
    return application


def archive_digest(application: Path, name: str) -> str:
    lock = json.loads((application / "elisapkg.lock").read_text(encoding="utf-8"))
    record = next(record for record in lock["packages"] if record["name"] == name)
    return record["archive-digest"].removeprefix("sha256:")


def check_unfetched_build(fixture: Fixture, application: Path) -> None:
    """A build before `fetch` names the missing release and compiles nothing."""
    for command in ("build", "run", "check"):
        unfetched = cli(fixture, application, command, "--frozen")
        require(unfetched, 6, f"{command} before fetch")
        require_text(unfetched, "error: registry dependency base 1.0.0 is not fetched; run `elisapkg fetch`", f"{command} before fetch")
    if (application / ".elisapkg" / "build" / "registry-app").exists():
        raise SystemExit("a build before fetch produced an artifact")


def withdraw_provider(fixture: Fixture) -> None:
    """Keep the registry's identity but make every release unreadable, so a
    build that reached the provider would fail."""
    for name in ("base", "greeting"):
        shutil.move(str(fixture.registry / name), str(fixture.work / f"withdrawn-{name}"))


def check_offline_build_and_run(fixture: Fixture, application: Path) -> bool:
    """Build, run, and check from the cache alone. False when the host cannot
    run the sandboxed compiler."""
    built = cli(fixture, application, "build", "--frozen")
    if built.returncode != 0 and sandbox_unavailable(built):
        print("registry dependency build regression skipped: host cannot run the sandboxed compiler")
        return False
    require(built, 0, "build with fetched registry dependencies")
    require_text(built, "built .elisapkg/build/registry-app", "build with fetched registry dependencies")
    for name in ("base", "greeting"):
        extracted = application / ".elisapkg" / "sources" / archive_digest(application, name) / "src" / "lib.elisa"
        if not extracted.is_file():
            raise SystemExit(f"{name} was not extracted to its content-addressed source directory")
    ran = cli(fixture, application, "run", "--frozen")
    require(ran, 0, "run with fetched registry dependencies")
    require_text(ran, GREETING_TEXT, "run with fetched registry dependencies")
    require_text(cli(fixture, application, "build", "--frozen"), "(cached)", "rebuild an unchanged registry graph")
    require(cli(fixture, application, "check", "--frozen"), 0, "check with fetched registry dependencies")
    require(cli(fixture, application, "test", "--frozen"), 0, "test with fetched registry dependencies")
    # The receipt binds the lock, and with it every locked archive digest.
    lock_digest = hashlib.sha256((application / "elisapkg.lock").read_bytes()).hexdigest()
    receipt = (application / ".elisapkg" / "build" / "registry-app.receipt").read_text(encoding="utf-8")
    if f"lock-digest:sha256:{lock_digest}" not in receipt:
        raise SystemExit(f"the build receipt does not bind the registry lock:\n{receipt}")
    return True


def check_extracted_tree_is_not_trusted(fixture: Fixture, application: Path) -> None:
    """An edited extraction is replaced from the verified archive."""
    extracted = application / ".elisapkg" / "sources" / archive_digest(application, "greeting") / "src" / "lib.elisa"
    original = extracted.read_text(encoding="utf-8")
    extracted.write_text(original.replace(GREETING_TEXT, "tampered"), encoding="utf-8")
    (extracted.parent / "planted.elisa").write_text("module Planted:\n", encoding="utf-8")
    rebuilt = cli(fixture, application, "run", "--frozen")
    require(rebuilt, 0, "run after editing an extracted release")
    require_text(rebuilt, GREETING_TEXT, "run after editing an extracted release")
    if extracted.read_text(encoding="utf-8") != original or (extracted.parent / "planted.elisa").exists():
        raise SystemExit("the edited extraction was not replaced from the verified archive")


def check_clean_removes_extracted_releases(fixture: Fixture, application: Path) -> None:
    """`clean` removes extracted releases and the next build extracts them again."""
    sources = application / ".elisapkg" / "sources"
    unrelated = sources / "kept-by-clean"
    unrelated.write_text("not elisapkg's\n", encoding="utf-8")
    cleaned = cli(fixture, application, "clean")
    require(cleaned, 0, "clean with extracted registry releases")
    if sorted(entry.name for entry in sources.iterdir()) != ["kept-by-clean"]:
        raise SystemExit("clean left extracted releases or removed an unrelated file")
    unrelated.unlink()
    rebuilt = cli(fixture, application, "run", "--frozen")
    require(rebuilt, 0, "run after clean")
    require_text(rebuilt, GREETING_TEXT, "run after clean")
    if not (sources / archive_digest(application, "greeting")).is_dir():
        raise SystemExit("the build after clean did not extract the release again")


def check_install(fixture: Fixture, application: Path) -> None:
    """`install` builds from the verified releases and the installed program runs."""
    prefix = fixture.work / "install-prefix"
    prefix.mkdir(mode=0o700)
    environment = dict(fixture.environment, ELISAPKG_INSTALL_PREFIX=str(prefix))
    installed = subprocess.run(
        [str(BIN), "install", "--local", "--frozen"], cwd=application, env=environment, text=True,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=300, check=False,
    )
    require(installed, 0, "install with registry dependencies")
    program = prefix / "bin" / "registry-app"
    ran = subprocess.run([str(program)], text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         timeout=60, check=False)
    require(ran, 0, "run the installed program")
    require_text(ran, GREETING_TEXT, "run the installed program")


def check_tampered_archive(fixture: Fixture, application: Path) -> None:
    """A cached archive whose bytes changed fails closed before compilation."""
    digest = archive_digest(application, "greeting")
    blob = application / ".elisapkg" / "cache" / "sha256" / digest[:2] / digest
    original = blob.read_bytes()
    tampered = bytearray(original)
    tampered[600] ^= 0x01
    blob.chmod(0o600)
    blob.write_bytes(bytes(tampered))
    artifact = application / ".elisapkg" / "build" / "registry-app"
    artifact.unlink()
    failed = cli(fixture, application, "build", "--frozen")
    require(failed, 5, "build with a tampered cached archive")
    require_text(failed, "could not verify cached archive for greeting 1.0.0", "build with a tampered cached archive")
    if artifact.exists():
        raise SystemExit("a build with a tampered cached archive produced an artifact")
    blob.write_bytes(original)
    require(cli(fixture, application, "build", "--frozen"), 0, "build after restoring the cached archive")


def check_mixed_graph(fixture: Fixture, application: Path) -> None:
    """A manifest naming local and registry dependencies together stays unsupported."""
    helper = application / "deps" / "helper"
    write_package(helper, "helper", "lib", "src/lib.elisa",
                  "module Helper:\n"
                  "    public:\n"
                  "        def answer() -> i64:\n"
                  "            return 1\n", {})
    manifest_path = application / "elisapkg.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["dependencies"]["helper"] = {"path": "deps/helper"}
    manifest_path.write_text(json.dumps(manifest) + "\n", encoding="utf-8")
    mixed = cli(fixture, application, "build")
    require(mixed, 3, "build a mixed local and registry graph")
    require_text(mixed, "cannot depend on local and registry packages together", "build a mixed local and registry graph")


def main() -> int:
    if not BIN.is_file():
        raise SystemExit(f"error: build elisapkg before running this regression: {BIN}")
    BUILD_ROOT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="elisapkg-registry-build-", dir=BUILD_ROOT) as raw:
        work = Path(raw)
        work.chmod(0o700)
        fixture = Fixture(work)
        fixture.create_signing_key()
        publish_libraries(fixture)
        application = create_application(fixture)
        check_unfetched_build(fixture, application)
        require(cli(fixture, application, "fetch"), 0, "fetch the registry graph")
        withdraw_provider(fixture)
        if not check_offline_build_and_run(fixture, application):
            return 0
        check_extracted_tree_is_not_trusted(fixture, application)
        check_clean_removes_extracted_releases(fixture, application)
        check_install(fixture, application)
        check_tampered_archive(fixture, application)
        check_mixed_graph(fixture, application)
    print("registry dependency build regression passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
