#!/usr/bin/env python3
"""Check that `elisapkg run` starts a program the way `cargo run` does.

The program gets the invoking environment, reads standard input, and can read
the terminal: it stays in the terminal's foreground process group, so a read
does not stop it with SIGTTIN.
"""
import os
import select
import signal
import subprocess
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BIN = ROOT / 'build/elisapkg'

# A shell starts background jobs with Ctrl-C ignored, and programs inherit
# that. Undo it, so that the signal checks below hold there too.
signal.signal(signal.SIGINT, signal.default_int_handler)

# Exits with the byte it reads from standard input, plus 100 when
# ELISAPKG_RUN_PROBE is set, or 99 when nothing can be read.
PROBE = '''@link_name("read")
extern native_read(file_descriptor: i64, buffer: mutable void&, count: usize) -> i64
@link_name("getenv")
extern native_getenv(name: cstr) -> cstr

def main() -> i64:
    byte: mutable u8 = 0
    got: i64 = (native_read(0, (&byte).cast[mutable void&], 1.usize()) can Unsafe.PointerCast) can Unsafe.PointerCast
    probe: cstr = native_getenv("ELISAPKG_RUN_PROBE")
    variable: i64 = 0 if (probe.cast[usize] can Unsafe.PointerCast) == 0.usize() else 100
    byte.i64() - 64 + variable if got == 1 else 99
'''


def exit_status(raw_status):
    return os.waitstatus_to_exitcode(raw_status)


def run_in_terminal(project, typed):
    """Run `elisapkg run -q` on a new pseudo-terminal, type `typed`, and
    return its exit status, or None when it does not finish in time."""
    import pty
    child, terminal = pty.fork()
    if child == 0:
        os.chdir(project)
        os.execv(str(BIN), [str(BIN), 'run', '-q'])
    time.sleep(1.0)
    os.write(terminal, typed)
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        # Drain the echo so the child never blocks on a full terminal.
        ready, _, _ = select.select([terminal], [], [], 0.2)
        if ready:
            try:
                os.read(terminal, 1024)
            except OSError:
                pass
        finished, raw_status = os.waitpid(child, os.WNOHANG)
        if finished == child:
            os.close(terminal)
            return exit_status(raw_status)
    os.kill(child, 9)
    os.waitpid(child, 0)
    os.close(terminal)
    return None


with tempfile.TemporaryDirectory(prefix='run-regression-', dir=ROOT / 'build') as directory:
    project = Path(directory) / 'probe'
    subprocess.run([BIN, 'new', project], check=True, timeout=120, stdout=subprocess.DEVNULL)
    (project / 'src/main.elisa').write_text(PROBE)
    subprocess.run([BIN, 'build', '-q'], cwd=project, check=True, timeout=600,
                   stderr=subprocess.DEVNULL)

    # Standard input and the environment reach the program: 'A' is 65.
    environment = dict(os.environ, ELISAPKG_RUN_PROBE='yes')
    piped = subprocess.run([BIN, 'run', '-q'], cwd=project, input=b'A', env=environment,
                           timeout=120, check=False, stderr=subprocess.DEVNULL)
    assert piped.returncode == 101, piped
    without = subprocess.run([BIN, 'run', '-q'], cwd=project, input=b'A', timeout=120,
                             check=False, stderr=subprocess.DEVNULL,
                             env={k: v for k, v in os.environ.items() if k != 'ELISAPKG_RUN_PROBE'})
    assert without.returncode == 1, without

    # The program `elisapkg new` writes runs and succeeds.
    fresh = Path(directory) / 'fresh'
    subprocess.run([BIN, 'new', fresh], check=True, timeout=120, stdout=subprocess.DEVNULL)
    greeted = subprocess.run([BIN, 'run'], cwd=fresh, capture_output=True, text=True, timeout=600, check=False)
    assert greeted.returncode == 0 and greeted.stdout == 'Hello, world!\n', greeted

    # A program stopped by a signal is reported, with 128 plus the signal as
    # the status. Ctrl-C (2) needs no message.
    for signal_number, message in ((6, 'stopped by signal 6 (aborted)'), (11, 'stopped by signal 11 (segmentation fault)'), (2, None)):
        (fresh / 'src/main.elisa').write_text(
            f'@link_name("raise")\nextern native_raise(signal: i32) -> i32\n\ndef main() -> i64:\n    _ = native_raise({signal_number})\n    0\n')
        stopped = subprocess.run([BIN, 'run'], cwd=fresh, capture_output=True, text=True, timeout=600, check=False)
        assert stopped.returncode == 128 + signal_number, stopped
        assert (message in stopped.stderr) if message else 'stopped by signal' not in stopped.stderr, stopped

    # A read from the terminal returns what was typed instead of stopping
    # the program, which a background process group would do.
    if os.name == 'posix':
        status = run_in_terminal(project, b'B\n')
        assert status == 2, f'elisapkg run on a terminal returned {status}; 2 means it read the typed B'

print('run regression passed')
