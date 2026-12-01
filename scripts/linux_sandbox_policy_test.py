#!/usr/bin/env python3
"""Exercise the Linux compiler sandbox (Landlock and a seccomp socket filter).

A probe applies the rules elisapkg gives a compiler child, then a bash script
tries what a hostile compiler might: read the live project, its Git state and
HOME, write outside its scratch directory, reach the network, and run other
programs. Each attempt must succeed exactly when the policy allows it.
"""

from __future__ import annotations

import os
import platform
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "scripts" / "fixtures"
CI_ENABLED = os.environ.get("CI", "").strip().lower() in {"1", "true", "yes"}
REQUIRE_SANDBOX = os.environ.get("ELISAPKG_REQUIRE_SANDBOX_TESTS") == "1" or CI_ENABLED

# Each probe prints "name=allowed" or "name=denied".
PROBE_SCRIPT = r"""
read_probe() { if { read -r _ < "$2"; } 2>/dev/null; then echo "$1=allowed"; else echo "$1=denied"; fi; }
write_probe() { if { printf 'probe\n' > "$2"; } 2>/dev/null; then echo "$1=allowed"; else echo "$1=denied"; fi; }
run_probe() { if "$2" >/dev/null 2>&1; then echo "$1=allowed"; else echo "$1=denied"; fi; }
read_probe snapshot_source "$ELISAPKG_TEST_SNAPSHOT_FILE"
read_probe live_source "$ELISAPKG_TEST_SOURCE_FILE"
read_probe git_config "$ELISAPKG_TEST_GIT_CONFIG"
read_probe home_secret "$ELISAPKG_TEST_HOME_SECRET"
read_probe system_password_file /etc/passwd
read_probe toolchain_file "$ELISAPKG_TEST_TOOL_DATA"
write_probe scratch_write "$ELISAPKG_TEST_BUILD_ROOT/probe.txt"
write_probe snapshot_write "$ELISAPKG_TEST_SNAPSHOT_FILE"
write_probe live_source_write "$ELISAPKG_TEST_SOURCE_FILE"
write_probe callback_write "$ELISAPKG_TEST_CALLBACK_PATH"
write_probe temporary_file_create "$ELISAPKG_TEST_CALLBACK_PATH.sibling"
if { exec 3<>"/dev/tcp/127.0.0.1/$ELISAPKG_TEST_PORT"; } 2>/dev/null; then echo "loopback_connect=allowed"; else echo "loopback_connect=denied"; fi
run_probe run_system_program /usr/bin/id
run_probe run_selected_tool "$ELISAPKG_TEST_TOOL"
"""

EXPECTED = {
    "snapshot_source": "allowed",
    "live_source": "denied",
    "git_config": "denied",
    "home_secret": "denied",
    "system_password_file": "denied",
    "toolchain_file": "allowed",
    "scratch_write": "allowed",
    "snapshot_write": "denied",
    "live_source_write": "denied",
    "callback_write": "allowed",
    "temporary_file_create": "denied",
    "loopback_connect": "denied",
    "run_system_program": "denied",
    "run_selected_tool": "allowed",
}


def unavailable(reason: str) -> int:
    label = "error" if REQUIRE_SANDBOX else "skip"
    print(f"{label}: Linux sandbox probes: {reason}", file=sys.stderr if REQUIRE_SANDBOX else sys.stdout)
    return 1 if REQUIRE_SANDBOX else 0


def compile_probe(source: Path, output: Path, compiler_root: Path, env: dict[str, str]) -> None:
    wrapper = compiler_root / "scripts" / "elisac_stage1.sh"
    result = subprocess.run([str(wrapper), "-emit", "exe", "-o", str(output), str(source)], cwd=FIXTURES, env=env,
                            text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if result.returncode != 0:
        raise RuntimeError(f"could not compile {source.name}:\n{result.stdout}")


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def accept_connections(listener: socket.socket, accepted: threading.Event) -> None:
    try:
        connection, _ = listener.accept()
    except OSError:
        return
    accepted.set()
    connection.close()


def run() -> int:
    if platform.system() != "Linux":
        print("skip: Linux sandbox probes: these probes cover Linux Landlock")
        return 0
    compiler_value = os.environ.get("ELISA_COMPILER_ROOT")
    compiler_root = Path(compiler_value).resolve() if compiler_value else (ROOT.parent / "Elisa-compiler").resolve()
    if not (compiler_root / "scripts" / "elisac_stage1.sh").is_file():
        raise RuntimeError(f"Elisa compiler not found at {compiler_root}; set ELISA_COMPILER_ROOT")

    build_directory = ROOT / "build"
    build_directory.mkdir(exist_ok=True)
    base = Path(tempfile.mkdtemp(prefix="linux-sandbox-policy.", dir=build_directory))
    callback_path = Path("/tmp") / f"elisapkg-policy-{os.getpid()}-{os.urandom(8).hex()}.c"
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        home = base / "home"
        project = base / "project"
        scratch = project / ".elisapkg" / "build" / "scratch"
        snapshots = project / ".elisapkg" / "build" / "source-snapshots"
        scratch.mkdir(parents=True)
        tool = base / "toolchain" / "bin" / "elisac-stage1"
        tool_data = write(base / "toolchain" / "elisacore_std" / "core.elisa", "toolchain library\n")
        write(tool, "#!/bin/bash\nexit 0\n").chmod(0o755)
        output = write(scratch / "output-probe", "parent-owned output placeholder\n")
        callback_path.write_bytes(b"parent sentinel\n")

        probe = base / "linux-sandbox-probe"
        env = {key: value for key, value in os.environ.items() if key not in {"BASH_ENV", "ENV"}}
        env.setdefault("ELISA_STAGE1_BIN", str(compiler_root / "bin" / "elisac-stage1"))
        env.setdefault("ELISA_RUNTIME_OBJ", str(compiler_root / "build" / "runtime" / "elisacore_runtime.o"))
        compile_probe(FIXTURES / "linux_sandbox_probe.elisa", probe, compiler_root, env)

        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(3)
        accepted = threading.Event()
        threading.Thread(target=accept_connections, args=(listener, accepted), daemon=True).start()

        env.update({
            "HOME": str(home),
            "ELISAPKG_TEST_SCRIPT": PROBE_SCRIPT,
            "ELISAPKG_TEST_BUILD_ROOT": str(scratch.resolve()),
            "ELISAPKG_TEST_SOURCE_SNAPSHOT": str(snapshots.resolve()),
            "ELISAPKG_TEST_OUTPUT": str(output.resolve()),
            "ELISAPKG_TEST_CALLBACK_PATH": str(callback_path),
            "ELISAPKG_TEST_TOOL": str(tool.resolve()),
            "ELISAPKG_TEST_TOOL_DATA": str(tool_data.resolve()),
            "ELISAPKG_TEST_SNAPSHOT_FILE": str(write(snapshots / "root" / "src" / "main.elisa", "verified snapshot\n").resolve()),
            "ELISAPKG_TEST_SOURCE_FILE": str(write(project / "src" / "main.elisa", "live source\n")),
            "ELISAPKG_TEST_GIT_CONFIG": str(write(project / ".git" / "config", "[http]\n\textraHeader = secret\n")),
            "ELISAPKG_TEST_HOME_SECRET": str(write(home / ".netrc", "machine example.invalid password secret\n")),
            "ELISAPKG_TEST_PORT": str(listener.getsockname()[1]),
        })
        result = subprocess.run([str(probe)], env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
        if result.returncode == 5:
            return unavailable("this kernel offers no Landlock")
        if result.returncode != 0:
            raise RuntimeError(f"probe exited {result.returncode}:\n{result.stdout}{result.stderr}")
        observed = dict(line.split("=", 1) for line in result.stdout.split() if "=" in line)
        mismatches = {name: (observed.get(name), wanted) for name, wanted in EXPECTED.items() if observed.get(name) != wanted}
        if mismatches:
            raise RuntimeError("sandbox probes differ from the policy (observed, expected):\n" +
                               "\n".join(f"  {name}: {pair}" for name, pair in sorted(mismatches.items())))
        if accepted.is_set():
            raise RuntimeError("a sandboxed process reached the loopback listener")
        if callback_path.with_name(callback_path.name + ".sibling").exists():
            raise RuntimeError("a sandboxed process created a file beside its callback file")
        print(f"Linux sandbox probes passed: {len(EXPECTED)} allowed and denied operations match the policy")
        return 0
    finally:
        listener.close()
        callback_path.unlink(missing_ok=True)
        shutil.rmtree(base, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(run())
