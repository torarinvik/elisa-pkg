#!/usr/bin/env python3
"""Check the source bootstrap's downloads, archives, checkouts and seed retries offline."""

from __future__ import annotations

import contextlib
import hashlib
import io
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from unittest import mock
from urllib.error import HTTPError
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from toolchain import provision, source_build, verified_download  # noqa: E402
from toolchain.verified_download import copy_verified  # noqa: E402

def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def expect_error(action, fragment: str) -> None:
    try:
        action()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        if fragment not in str(error):
            raise AssertionError(f"error {error!r} does not mention {fragment!r}") from error
        return
    raise AssertionError(f"expected an error mentioning {fragment!r}")


def write_tar(path: Path, members: list[tuple[tarfile.TarInfo, bytes]]) -> str:
    with tarfile.open(path, "w:gz") as archive:
        for info, data in members:
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data) if info.isfile() else None)
    return sha256(path.read_bytes())


def tar_member(name: str, mode: int = 0o644, kind: bytes = tarfile.REGTYPE) -> tarfile.TarInfo:
    info = tarfile.TarInfo(name)
    info.mode, info.type = mode, kind
    if kind == tarfile.SYMTYPE:
        info.linkname = "/etc/passwd"
    return info


def check_verified_copy(work: Path) -> None:
    source = work / "payload"
    source.write_bytes(b"elisa")
    copy_verified(str(source), work / "copy", sha256(b"elisa"), 16)
    assert (work / "copy").read_bytes() == b"elisa"
    expect_error(lambda: copy_verified(str(source), work / "wrong", "0" * 64, 16), "does not match")
    expect_error(lambda: copy_verified(str(source), work / "large", sha256(b"elisa"), 4), "size limit")
    expect_error(lambda: copy_verified("http://example.invalid/go.tar.gz", work / "plain",
                                       sha256(b"elisa"), 16), "HTTPS")


class Answer(io.BytesIO):
    """What a server sends: `content`, after announcing `length` bytes."""

    def __init__(self, content: bytes, length: int):
        super().__init__(content)
        self.headers = {"Content-Length": str(length)}

    def geturl(self) -> str:
        return "https://example.invalid/file"


def check_retried_downloads(work: Path) -> None:
    """A failed or cut connection is tried again, a definite answer is not."""
    url, tries = "https://example.invalid/file", []

    def downloaded(*answers):
        tries.clear()

        def urlopen(address, timeout):
            assert address == url and timeout > 0
            answer = answers[len(tries)]
            tries.append(answer)
            if isinstance(answer, Exception):
                raise answer
            return answer

        destination = work / "download"
        destination.unlink(missing_ok=True)
        with mock.patch.object(verified_download, "urlopen", urlopen), \
                mock.patch.object(verified_download.time, "sleep"), contextlib.redirect_stderr(io.StringIO()):
            copy_verified(url, destination, sha256(b"elisa"), 16)
        assert destination.read_bytes() == b"elisa"

    busy, missing = (HTTPError(url, code, "status", {}, None) for code in (503, 404))
    downloaded(TimeoutError("timed out"), Answer(b"eli", 5), Answer(b"elisa", 5))
    assert len(tries) == 3
    downloaded(busy, Answer(b"elisa", 5))
    for answers, message in (([missing], "404"), ([TimeoutError("timed out")] * 3, "timed out"),
                             ([Answer(b"other", 5)], "does not match"), ([Answer(b"x" * 17, 17)], "size limit")):
        expect_error(lambda: downloaded(*answers), message)
        assert len(tries) == len(answers), (message, tries)


def check_pinned_releases() -> None:
    """Both machines pin one Go and one Z3 release, from the publisher, by a full SHA-256."""
    for releases, host, version_pattern in (
        (provision.GO_RELEASES, "go.dev", r"go([0-9.]+)\.linux-"),
        (provision.Z3_RELEASES, "github.com", r"z3-([0-9.]+)-"),
    ):
        assert set(releases) == {"x86_64", "aarch64"}
        versions = {re.match(version_pattern, release.url.rsplit("/", 1)[1]).group(1)
                    for release in releases.values()}
        assert len(versions) == 1, f"machines pin different releases: {sorted(versions)}"
        for release in releases.values():
            location = urlsplit(release.url)
            assert (location.scheme, location.hostname) == ("https", host), release.url
            assert re.fullmatch(r"[0-9a-f]{64}", release.sha256), release.url


def check_go_release(work: Path) -> None:
    archive = work / "go.tar.gz"
    digest = write_tar(archive, [(tar_member("go/bin/go", 0o755), b"#!/bin/sh\n"),
                                 (tar_member("go/VERSION"), b"go1.27.4\n")])
    tools = work / "go-tools"
    tools.mkdir()
    provision.install_go(provision.Release(str(archive), digest), tools)
    assert (tools / "go/bin/go").stat().st_mode & 0o777 == 0o755
    assert (tools / "go/VERSION").stat().st_mode & 0o777 == 0o644
    expect_error(lambda: provision.install_go(provision.Release(str(archive), "1" * 64), work),
                 "does not match")
    for name, member, fragment in (
        ("escape", tar_member("go/../../escape"), "unsafe archive path"),
        ("absolute", tar_member("/tmp/go"), "unsafe archive path"),
        ("link", tar_member("go/bin/link", kind=tarfile.SYMTYPE), "unsupported archive entry"),
    ):
        unsafe = work / f"{name}.tar.gz"
        write_tar(unsafe, [(member, b"")])
        expect_error(lambda: provision.extract_plain_tar(unsafe, work / f"{name}-unpacked"), fragment)


def check_z3_release(work: Path) -> None:
    archive = work / "z3.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("z3-5.4.1-x64-glibc-2.39/bin/z3", b"\x7fELF")
        bundle.writestr("z3-5.4.1-x64-glibc-2.39/bin/libz3.so", b"\x7fELF")
    tools = work / "z3-tools"
    tools.mkdir()
    provision.install_z3(provision.Release(str(archive), sha256(archive.read_bytes())), tools)
    assert (tools / "bin/z3").read_bytes() == b"\x7fELF"
    assert (tools / "bin/z3").stat().st_mode & 0o777 == 0o755
    empty = work / "empty.zip"
    with zipfile.ZipFile(empty, "w") as bundle:
        bundle.writestr("z3-5.4.1/include/z3.h", b"")
    expect_error(lambda: provision.install_z3(
        provision.Release(str(empty), sha256(empty.read_bytes())), work), "no single")


def git(repository: Path, *arguments: str) -> str:
    return subprocess.run(["git", "-C", str(repository), "-c", "user.name=Elisa",
                           "-c", "user.email=elisa@example.invalid", *arguments],
                          check=True, capture_output=True, text=True).stdout.strip()


def check_checkout(work: Path) -> None:
    repository = work / "repository"
    repository.mkdir()
    git(repository, "init", "-q")
    (repository / "compiler.txt").write_text("first\n")
    git(repository, "add", "compiler.txt")
    git(repository, "commit", "-q", "-m", "first")
    first = git(repository, "rev-parse", "HEAD")
    (repository / "compiler.txt").write_text("second\n")
    git(repository, "commit", "-q", "-am", "second")
    destination = work / "checkout"
    source = source_build.SourceRevision(str(repository), first)
    assert source_build.checkout(source, destination) == destination
    assert git(destination, "rev-parse", "HEAD") == first
    assert (destination / "compiler.txt").read_text() == "first\n"
    marker = destination / ".git" / "reused"
    marker.write_text("")
    source_build.checkout(source, destination)
    assert marker.exists(), "a clean checkout of the same revision is reused"
    expect_error(lambda: source_build.SourceRevision(str(repository), first[:12]), "40-digit")


def fake_compiler(root: Path, seed_script: str) -> Path:
    scripts = root / "scripts"
    scripts.mkdir(parents=True)
    (scripts / "elisac_stage1.sh").write_text(seed_script)
    (scripts / "assert_stage1_fresh.sh").write_text("exit 1\n")
    return root


def seed_plan(work: Path, memory_gib: int) -> source_build.BootstrapPlan:
    revision = source_build.SourceRevision(str(work), "0" * 40)
    return source_build.BootstrapPlan(revision, revision, work, ROOT, memory_gib)


def check_seed_retries(work: Path) -> None:
    """The seed resumes after analysis checkpoints, outside the wrapper's own deadline."""
    environment = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(work)}
    resuming = fake_compiler(work / "resuming", (
        'count=$(( $(cat attempts 2>/dev/null || echo 0) + 1 )); echo "$count" > attempts\n'
        '[ "$count" -lt 3 ] && exit 75\n'
        '[ "$ELISA_STAGE1_SEED_MAX_RSS_KB" = 1048576 ] || exit 9\n'
        '[ "$ELISA_STAGE1_SEED_TIMEOUT_WRAPPED" = 1 ] || exit 10\n'
        '[ -z "${ELISACORE_ANALYSIS_BOOTSTRAP+set}" ] || exit 11\n'
        'exit 0\n'))
    source_build.seed_stage1(resuming, work, work / "stage0", environment, seed_plan(work, 1))
    assert (resuming / "attempts").read_text().strip() == "3"
    single_pass = fake_compiler(work / "single-pass", '[ "$ELISACORE_ANALYSIS_BOOTSTRAP" = 0 ]\n')
    source_build.seed_stage1(single_pass, work, work / "stage0", environment,
                             seed_plan(work, source_build.SINGLE_PASS_SEED_MEMORY_GIB))
    failing = fake_compiler(work / "failing", "exit 2\n")
    expect_error(lambda: source_build.seed_stage1(failing, work, work / "stage0", environment,
                                                  seed_plan(work, 1)),
                 "returned non-zero exit status 2")


def check_build_environment(work: Path) -> None:
    tools = provision.HostTools(Path("/opt/llvm/bin/llvm-config"), Path("/opt/llvm/bin"), "23.1.6",
                                Path("/opt/go/bin/go"), Path("/opt/z3/bin/z3"))
    os.environ["LIBRARY_PATH"] = "/opt/cuda/lib64/stubs"
    os.environ["ELISA_STAGE1_BIN"] = "/elsewhere/bin/stage1"
    environment = source_build.build_environment(tools, work)
    assert environment["LIBRARY_PATH"] == "/opt/cuda/lib64/stubs"
    assert "ELISA_STAGE1_BIN" not in environment
    assert environment["PATH"].startswith("/opt/z3/bin:/opt/go/bin:/opt/llvm/bin:")
    assert environment["CC"] == "/opt/llvm/bin/clang" == environment["ELISA_CLANG"]
    assert environment["CXX"] == "/opt/llvm/bin/clang++"
    assert environment["HOME"] == str(work / "home") and (work / "home").is_dir()


def check_host_rules(work: Path) -> None:
    """Linux and macOS bootstrap, Windows does not, and only Linux is provisioned."""
    def tools_on(system: str, processor: str, provision_tools: bool) -> provision.HostTools:
        with mock.patch("platform.system", return_value=system), \
                mock.patch("platform.machine", return_value=processor), \
                mock.patch.object(provision.llvm, "select_llvm_config", return_value=None), \
                mock.patch.object(provision.shutil, "which", return_value=None), \
                mock.patch.object(provision.llvm, "provision_llvm", side_effect=AssertionError):
            return provision.host_tools(work / system, None, provision_tools)

    expect_error(lambda: tools_on("MINGW64_NT-10.0-26100", "x86_64", False), "on Windows")
    expect_error(lambda: tools_on("Darwin", "arm64", True), "--provision installs tools on Linux")
    expect_error(lambda: tools_on("Darwin", "arm64", True), "brew install llvm go z3")
    # Without --provision, macOS looks for the tools on the host like Linux.
    expect_error(lambda: tools_on("Darwin", "arm64", False), "missing LLVM, Go, Z3 5 or later; install them")
    expect_error(lambda: tools_on("Linux", "x86_64", False), "rerun with --provision")


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="elisa-bootstrap-regression-") as raw:
        work = Path(raw)
        check_verified_copy(work)
        check_retried_downloads(work)
        check_pinned_releases()
        check_go_release(work)
        check_z3_release(work)
        check_checkout(work)
        check_seed_retries(work)
        check_build_environment(work)
        check_host_rules(work)
    print("toolchain bootstrap regression passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
