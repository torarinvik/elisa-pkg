#!/usr/bin/env python3
"""Check that a `wasm` target builds into a WebAssembly module and its loader."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[2]
BIN = ROOT / "build" / "elisapkg"
CI_ENABLED = os.environ.get("CI", "").strip().lower() in {"1", "true", "yes"}
REQUIRE_SANDBOX = os.environ.get("ELISAPKG_REQUIRE_SANDBOX_TESTS") == "1" or CI_ENABLED
# What a build writes for the target `web`, beside the module itself.
COMPANIONS = ("web.mjs", "web.d.ts", "web.d.mts", "web.json")
SOURCE = (
    "def add(a: i32, b: i32) -> i32:\n"
    "    a + b\n"
    "\n"
    "export fn add_wasm(a: i32, b: i32) -> i32 = add\n"
)
LOADER_CHECK = (
    "const { default: load } = await import(process.argv[1]);\n"
    "const web = await load();\n"
    "console.log(web.add_wasm(40, 2));\n"
)


def write_manifest(root: Path, targets: list[dict]) -> None:
    document = {
        "schema-version": 1,
        "package": {"name": "webapp", "version": "1.0.0"},
        "targets": targets,
        "dependencies": {},
    }
    (root / "elisapkg.json").write_text(json.dumps(document) + "\n", encoding="utf-8")


def cli(root: Path, *arguments: str, environment: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(BIN), *arguments], cwd=root, text=True,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        env={**os.environ, **(environment or {})},
        timeout=300, check=False,
    )


def require(status: subprocess.CompletedProcess[str], code: int, label: str, wanted: str = "") -> None:
    if status.returncode != code or wanted not in status.stdout:
        raise SystemExit(f"{label}: expected exit {code} and {wanted!r}, got {status.returncode}\n{status.stdout}")


def sandbox_unavailable(status: subprocess.CompletedProcess[str]) -> bool:
    denied = (
        "sandbox_apply: Operation not permitted" in status.stdout
        or "builds require the macOS Seatbelt sandbox" in status.stdout
    )
    license_missing = "You have not agreed to the Xcode license agreements" in status.stdout
    return denied or (license_missing and not REQUIRE_SANDBOX)


def check_outputs(root: Path, build: Path) -> None:
    """The module, its four companions, and nothing left in the scratch directory."""
    module = build / "web.wasm"
    if module.read_bytes()[:4] != b"\0asm":
        raise SystemExit("web.wasm is not a WebAssembly module")
    for name in ("web.wasm", *COMPANIONS):
        mode = (build / name).stat().st_mode & 0o777
        if mode != 0o644:
            raise SystemExit(f"{name} has mode {oct(mode)}, expected 0o644")
    if 'new URL("./web.wasm", import.meta.url)' not in (build / "web.mjs").read_text(encoding="utf-8"):
        raise SystemExit("web.mjs does not load the module beside it")
    leftovers = [entry.name for entry in build.iterdir() if entry.name.startswith(".")]
    if leftovers:
        raise SystemExit(f"the build left {leftovers} in {build}")
    node = shutil.which("node")
    if node is not None:
        run = subprocess.run([node, "--input-type=module", "-e", LOADER_CHECK, str(build / "web.mjs")],
                             cwd=root, text=True, capture_output=True, timeout=60, check=False)
        if run.returncode != 0 or run.stdout.strip() != "42":
            raise SystemExit(f"node could not use web.mjs:\n{run.stdout}{run.stderr}")


def check_reuse(root: Path, build: Path) -> None:
    """A build is reused only while all five files are as it left them."""
    require(cli(root, "build", "--wasm", "web"), 0, "reuse an unchanged module", "(cached)")
    loader = build / "web.mjs"
    original = loader.read_bytes()
    loader.write_bytes(original + b"// changed\n")
    rebuilt = cli(root, "build", "--wasm", "web")
    require(rebuilt, 0, "rebuild after the loader changed")
    if "(cached)" in rebuilt.stdout or loader.read_bytes() != original:
        raise SystemExit(f"a changed loader was reused:\n{rebuilt.stdout}")
    (build / "web.d.ts").unlink()
    rebuilt = cli(root, "build", "--wasm", "web")
    require(rebuilt, 0, "rebuild after a companion was removed")
    if "(cached)" in rebuilt.stdout or not (build / "web.d.ts").is_file():
        raise SystemExit(f"a module without its types was reused:\n{rebuilt.stdout}")


def check_new_package(work: Path) -> None:
    """The package `new --wasm` starts builds, and its page's call works."""
    require(cli(work, "new", "site", "--wasm", "--vcs", "none"), 0, "start a wasm package", "created wasm package `site`")
    site = work / "site"
    require(cli(site, "build"), 0, "build the new wasm package", "built .elisapkg/build/site.wasm")
    page = (site / "index.html").read_text(encoding="utf-8")
    if "add_numbers(2, 3)" not in page:
        raise SystemExit(f"index.html does not call the function src/web.elisa exports:\n{page}")
    node = shutil.which("node")
    if node is not None:
        check = 'const { default: load } = await import(process.argv[1]);\nconsole.log((await load()).add_numbers(2, 3));\n'
        run = subprocess.run([node, "--input-type=module", "-e", check, str(site / ".elisapkg" / "build" / "site.mjs")],
                             cwd=site, text=True, capture_output=True, timeout=60, check=False)
        if run.returncode != 0 or run.stdout.strip() != "5":
            raise SystemExit(f"node could not call the new package's module:\n{run.stdout}{run.stderr}")


def check_builds(root: Path) -> bool:
    build = root / ".elisapkg" / "build"
    checked = cli(root, "check", "--wasm", "web")
    if checked.returncode != 0 and sandbox_unavailable(checked):
        print("wasm build assertions skipped: host cannot run the sandboxed compiler")
        return False
    require(checked, 0, "check a wasm target", "checked web (wasm)")
    require(cli(root, "build", "--wasm", "web", environment={"WASM_LD": str(root / "missing" / "wasm-ld")}),
            6, "refuse a configured linker that is not there", "is not an executable file")
    built = cli(root, "build", "--wasm", "web")
    if built.returncode != 0 and "LLVM's wasm-ld, which was not found" in built.stdout and not REQUIRE_SANDBOX:
        print("wasm build assertions skipped: LLVM's wasm-ld is not installed")
        return False
    require(built, 0, "build a wasm target", "built .elisapkg/build/web.wasm")
    if ".sandbox-" in built.stdout:
        raise SystemExit(f"the build named its private scratch directory:\n{built.stdout}")
    check_outputs(root, build)
    check_reuse(root, build)
    check_new_package(root.parent)
    require(cli(root, "clean"), 0, "clean the build outputs")
    if build.exists() and any(build.iterdir()):
        raise SystemExit(f"clean left {sorted(entry.name for entry in build.iterdir())}")
    return True


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="elisapkg-wasm-") as temporary:
        root = Path(temporary).resolve() / "webapp"
        (root / "src").mkdir(parents=True, mode=0o700)
        (root / "src" / "web.elisa").write_text(SOURCE, encoding="utf-8")
        write_manifest(root, [{"name": "web", "kind": "wasm", "entry": "src/web.elisa"}])
        require(cli(root, "check-manifest"), 0, "accept a wasm target")
        require(cli(root, "run"), 6, "say how a wasm target is used", "a wasm target is not run or installed")
        require(cli(root, "run", "--wasm", "web"), 2, "refuse --wasm for run", "unexpected argument `--wasm`")
        built = check_builds(root)
        if not built and REQUIRE_SANDBOX:
            raise SystemExit("error: the wasm build regression requires the build sandbox and wasm-ld")
    print("wasm build regression passed" if built else "wasm checks passed; builds skipped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
