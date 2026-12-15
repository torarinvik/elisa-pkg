#!/usr/bin/env python3
"""Refresh whole registries, and check the order of files and what is refused."""

from __future__ import annotations

from pathlib import Path
import subprocess
import tempfile

from fixtures import CODES, NOW, ROOT, Signer, compile_probe
from registry_fixture import Registry


PROBE = f'''include "{ROOT / "src/platform.elisa"}"
include "{ROOT / "src/cli/output.elisa"}"
include "{ROOT / "src/tuf/refresh.elisa"}"

def read(folder: cstr, name: darray[u8]) -> darray[u8] can[Memory.Allocate, Abort.Panic, Unsafe.PointerCast]:
    content: mutable darray[u8] = []
    path: darray[u8] = ByteText::with_bytes(ByteText::with_text(ByteText::with_text([], folder), "/"), name)
    read_file: bool = Platform::read_bounded_file(path, 4194304.usize(), &content)
    content if read_file else []

def named(folder: cstr, name: cstr) -> darray[u8] can[Memory.Allocate, Abort.Panic, Unsafe.PointerCast]:
    read(folder, ByteText::with_text([], name))

# `SOURCE TRUSTED PACKAGE` prints each wanted file and exits with the last code.
def main(argument_count: i64, argument_vector: mutable void&) -> i64 can[Global{{Read,Write}}, Console.Write, Memory.Allocate, Abort.Panic, Unsafe.PointerCast]:
    can Global{{Read,Write}}:
        arguments: cstr&& = argument_vector.cast[cstr&&]
        source: cstr = arguments[1].cast[cstr]
        before: cstr = arguments[2].cast[cstr]
        trusted: TufRefresh::Files = TufRefresh::Files{{root: named(before, "root.json"), timestamp: named(before, "timestamp.json"), snapshot: named(before, "snapshot.json"), targets: [], package: []}}
        refresh: mutable TufRefresh::Refresh = TufRefresh::begin(trusted, ByteText::with_text([], "main"), {NOW}.u64())
        package: darray[u8] = ByteText::with_text([], arguments[3].cast[cstr])
        while refresh.step != TufRefresh::Step.Finished |refresh, source|:
            name: darray[u8] = TufRefresh::wanted(refresh)
            CliOutput::write_bytes(1, ByteText::with_text(name.clone(), "\\n"))
            content: darray[u8] = read(source, name)
            code: Tuf::ValidationCode = TufRefresh::absent(&refresh) if content.count == 0.usize() else TufRefresh::accept(&refresh, content)
            return code.i64() if code != Tuf::ValidationCode.WellFormed
            if refresh.step == TufRefresh::Step.Finished and package.count > 0.usize() and not ByteText::equal(refresh.package, package):
                found: Tuf::ValidationCode = TufRefresh::look_up(&refresh, package)
                return found.i64() if found != Tuf::ValidationCode.WellFormed
        0
'''


class Refreshes:
    def __init__(self, probe: Path) -> None:
        self.probe = probe

    def expect(self, description: str, expected: str, source: Path, trusted: Path, files: list[str] | None = None, package: str = "alpha") -> None:
        result = subprocess.run([str(self.probe), str(source), str(trusted), package], capture_output=True, text=True, timeout=60, check=False)
        names = {index: name for name, index in CODES.items()}
        assert result.returncode == CODES[expected], f"{description}: expected {expected}, got {names.get(result.returncode, result.returncode)} after {result.stdout.split()}"
        assert files is None or result.stdout.split() == files, f"{description}: {result.stdout.split()}"


def check_order(refreshes: Refreshes, registry: Registry) -> None:
    first = registry.trust("first", root_only=True)
    registry.versions.update(timestamp=9, snapshot=7, targets=5, alpha=3)
    source = registry.publish("source")
    chain = ["2.root.json", "timestamp.json", "7.snapshot.json", "5.targets.json"]
    refreshes.expect("a first refresh", "WellFormed", source, first, [*chain, "3.package-alpha.json"])
    refreshes.expect("the list of packages only", "WellFormed", source, first, chain, package="")
    refreshes.expect("a package that does not exist", "UnknownPackage", source, first, chain, package="beta")
    refreshes.expect("the same registry again", "WellFormed", source, registry.trust("again"))
    for name in ("timestamp.json", "7.snapshot.json", "5.targets.json", "3.package-alpha.json"):
        source = registry.publish("source")
        (source / name).unlink()
        refreshes.expect(f"without {name}", "MissingMetadata", source, first)
        (source / name).write_text("<html>not found</html>", encoding="utf-8")
        refreshes.expect(f"a web page for {name}", "MalformedJson" if name == "timestamp.json" else "WrongReference", source, first)


def check_rollback(refreshes: Refreshes, registry: Registry) -> None:
    registry.versions.update(timestamp=9, snapshot=7, targets=5, alpha=3)
    trusted = registry.trust("trusted")

    def expect(description: str, expected: str, releases: list[str] | None = None, **versions: int) -> None:
        later = registry.copy()
        later.versions.update(versions)
        later.packages["alpha"] = {release: {} for release in releases or ["1.0.0"]}
        refreshes.expect(description, expected, later.publish("source"), trusted)

    expect("a newer registry", "WellFormed", ["1.0.0", "1.1.0"], timestamp=10, snapshot=8, targets=5, alpha=4)
    expect("an older timestamp", "RolledBackMetadata", timestamp=8)
    expect("an older snapshot", "RolledBackReference", timestamp=10, snapshot=6)
    expect("an older package", "RolledBackReference", timestamp=10, snapshot=8, alpha=2)
    expect("older targets", "RolledBackReference", timestamp=10, snapshot=8, targets=4)
    expect("another timestamp with the same version", "ConflictingMetadata", snapshot=8)
    expect("another snapshot with the same version", "ConflictingMetadata", ["1.0.0", "1.1.0"], timestamp=10, alpha=4)


def check_roots(refreshes: Refreshes, registry: Registry) -> None:
    registry.versions.update(timestamp=9, snapshot=7, targets=5, alpha=3)
    trusted = registry.trust("trusted")
    second, third = registry.copy(), registry.copy()
    second.versions["root"], third.versions["root"] = 2, 3
    # The second root expired long ago; it still leads to the third.
    second.extra["root"] = {"expires": "2001-01-01T00:00:00Z"}
    roots = ((second.root(), registry.signers["root"]), (third.root(), registry.signers["root"]))
    refreshes.expect("two newer roots", "WellFormed", third.publish("source", roots), trusted, ["2.root.json", "3.root.json", "4.root.json", "timestamp.json", "7.snapshot.json", "5.targets.json", "3.package-alpha.json"])
    refreshes.expect("a newest root that has expired", "ExpiredMetadata", second.publish("source", roots[:1]), trusted)
    stranger = [Signer(registry.work, "stranger")]
    refreshes.expect("a root by a stranger", "ThresholdInsufficient", third.publish("source", ((second.root(), stranger),)), trusted)

    def rotated(**signers: list[Signer]) -> tuple[Registry, tuple[tuple[dict[str, object], list[Signer]], ...]]:
        later = registry.copy()
        later.versions.update(root=2, timestamp=1, snapshot=1, targets=5, alpha=3)
        later.signers.update(signers)
        return later, ((later.root(), registry.signers["root"]),)

    # A thief used up the version numbers; new keys let them start over.
    new_keys = [Signer(registry.work, "replacement")]
    for role in ("timestamp", "snapshot"):
        later, root = rotated(**{role: new_keys})
        refreshes.expect(f"lower versions after a new {role} key", "WellFormed", later.publish("source", root), trusted)
    later, root = rotated()
    refreshes.expect("lower versions after a root with the same keys", "RolledBackMetadata", later.publish("source", root), trusted)
    later, root = rotated(targets=new_keys)
    refreshes.expect("lower versions after a new targets key", "RolledBackMetadata", later.publish("source", root), trusted)
    later, root = rotated(timestamp=new_keys)
    later.signers["timestamp"] = registry.signers["timestamp"]
    refreshes.expect("a timestamp by a replaced key", "ThresholdInsufficient", later.publish("source", root), trusted)


def check_package(refreshes: Refreshes, registry: Registry) -> None:
    trusted = registry.trust("trusted")
    for description, role, changes, expected in (("expired targets", "targets", {"expires": "2026-12-15T12:00:00Z"}, "ExpiredMetadata"), ("a package listed directly", "targets", {"targets": {"packages/alpha/1.0.0/x.tar": {}}}, "MalformedMetadata"),
                                                 ("an expired package", "alpha", {"expires": "2026-12-15T12:00:00Z"}, "ExpiredMetadata"), ("a malformed release", "alpha", {"targets": {"packages/alpha/1.0.0/x.tar": {}}}, "MalformedRelease")):
        later = registry.copy()
        later.versions.update({name: 2 for name in ("timestamp", "snapshot", "targets", "alpha")})
        later.extra[role] = changes
        refreshes.expect(description, expected, later.publish("source"), trusted)


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="elisapkg-tuf-refresh-") as raw:
        # OpenSSL inputs and the probe's reads refuse symbolic links.
        work = Path(raw).resolve()
        refreshes = Refreshes(compile_probe(work, PROBE))
        for check in (check_order, check_rollback, check_roots, check_package):
            check(refreshes, Registry(work))
    print("TUF refresh regression passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
