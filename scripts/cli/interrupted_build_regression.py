#!/usr/bin/env python3
"""Check that stopping a build stops its compiler, and that what a killed build leaves is removed."""

import fcntl
import os
from pathlib import Path
import signal
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
BIN = ROOT / 'build/elisapkg'


def elisapkg(project, *arguments):
    return subprocess.run([BIN, *arguments], cwd=project, capture_output=True, text=True, timeout=300, check=False)


def scratch(project):
    """The private directories of builds that are in `project` now."""
    return sorted(path.name for pattern in ('.source-snapshots-*', '.sandbox-*')
                  for path in (project / '.elisapkg/build').rglob(pattern))


def children(identifier):
    """The processes that process `identifier` started and that still run."""
    listing = subprocess.run(['ps', '-A', '-o', 'pid=,ppid=,stat='], capture_output=True, text=True, check=True).stdout
    rows = [line.split() for line in listing.splitlines()]
    return [int(row[0]) for row in rows if int(row[1]) == identifier and not row[2].startswith('Z')]


def running(identifier):
    """Whether the process `identifier` exists and has not ended."""
    result = subprocess.run(['ps', '-o', 'stat=', '-p', str(identifier)], capture_output=True, text=True, check=False)
    return bool(result.stdout.strip()) and not result.stdout.strip().startswith('Z')


def group_running(group):
    """Whether any process of the process group `group` has not ended."""
    listing = subprocess.run(['ps', '-A', '-o', 'pgid=,stat='], capture_output=True, text=True, check=True).stdout
    return any(int(row[0]) == group and not row[1].startswith('Z') for row in map(str.split, listing.splitlines()))


def build_with_compiler(project, *options, ignored=None):
    """A build whose compiler runs, and the compiler's process identifier."""
    def ignore_signal():
        if ignored is not None:
            signal.signal(ignored, signal.SIG_IGN)
    build = subprocess.Popen([BIN, 'build', *options], cwd=project, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True, preexec_fn=ignore_signal)
    deadline = time.monotonic() + 60
    while build.poll() is None and time.monotonic() < deadline:
        if found := children(build.pid):
            return build, found[0]
    raise AssertionError('the build ended before its compiler was seen')


def kill_build(project, *options):
    """End a build and its compiler without letting them clean up, as a crash does."""
    build, compiler = build_with_compiler(project, *options)
    os.kill(build.pid, signal.SIGKILL)
    assert build.wait(timeout=60) == -signal.SIGKILL
    # The compiler can end by itself first; nothing of it may run afterwards.
    # It leads a process group of its own, and the programs it started can
    # still be writing into its sandbox after it ends, so end them all.
    try:
        os.killpg(compiler, signal.SIGKILL)
    except ProcessLookupError:
        pass
    while running(compiler) or group_running(compiler):
        time.sleep(0.005)
    # Nobody else removes the file that the compiler's process keeps in /tmp.
    Path(f'/tmp/elisa-stage1-callback-{compiler}.c').unlink(missing_ok=True)
    assert scratch(project), 'a killed build left nothing to remove'


def check_stopped_builds(project):
    """A signal that asks to stop ends the compiler too, and leaves nothing."""
    for request in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT):
        elisapkg(project, 'clean')
        build, compiler = build_with_compiler(project)
        # A paused compiler never ends by itself, so the build has to stop it.
        os.kill(compiler, signal.SIGSTOP)
        os.kill(build.pid, request)
        try:
            build.wait(timeout=30)
        except subprocess.TimeoutExpired:
            os.kill(compiler, signal.SIGKILL)
            raise
        assert build.returncode == -request, (request, build.returncode)
        assert not running(compiler), ('the compiler outlived the build', request)
        assert not scratch(project), (request, scratch(project))
    # A build started with `nohup` ignores the end of its terminal. Linux keeps
    # an ignored signal waiting while it is held back; macOS drops it.
    elisapkg(project, 'clean')
    build, _ = build_with_compiler(project, ignored=signal.SIGHUP)
    os.kill(build.pid, signal.SIGHUP)
    assert build.wait(timeout=300) == 0 and not scratch(project), (build.returncode, scratch(project))
    elisapkg(project, 'clean')


def main():
    with tempfile.TemporaryDirectory(prefix='interrupted-build-', dir=ROOT / 'build') as directory:
        project = Path(directory) / 'app'
        assert elisapkg(directory, 'new', 'app').returncode == 0
        assert elisapkg(directory, 'new', '--lib', 'helper').returncode == 0
        assert elisapkg(project, 'add', '--path', '../helper').returncode == 0

        check_stopped_builds(project)

        # Another build removes what a killed one left, and so does `clean`.
        for options in ([], ['--release']):
            kill_build(project, *options)
            result = elisapkg(project, 'build')
            assert result.returncode == 0 and not scratch(project), (options, result, scratch(project))
            elisapkg(project, 'clean')
        kill_build(project)
        result = elisapkg(project, 'clean')
        assert result.returncode == 0 and not (project / '.elisapkg/build').exists(), result

        # While a build holds the shared lock, nobody removes anything.
        kill_build(project)
        kept = scratch(project)
        with (project / '.elisapkg/build.flock').open('r+b') as running_build:
            fcntl.flock(running_build, fcntl.LOCK_SH | fcntl.LOCK_NB)
            assert elisapkg(project, 'build').returncode == 0
            elisapkg(project, 'clean')
            assert scratch(project) == kept, (scratch(project), kept)
        assert elisapkg(project, 'build').returncode == 0 and not scratch(project), scratch(project)

        # Other files are left alone, and a link is not followed.
        outside = Path(directory) / 'outside'
        outside.mkdir(mode=0o700)
        (outside / 'keep.txt').write_text('keep')
        link = project / '.elisapkg/build/.sandbox-linked'
        link.symlink_to(outside)
        other = project / '.elisapkg/build/notes.txt'
        other.write_text('mine')
        elisapkg(project, 'build')
        assert (outside / 'keep.txt').read_text() == 'keep' and other.read_text() == 'mine' and link.is_symlink()
    print('interrupted build regression passed')


if __name__ == '__main__':
    main()
