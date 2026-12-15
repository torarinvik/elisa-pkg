#!/usr/bin/env python3
"""Check that what an interrupted build leaves is removed, and a running build's files are not."""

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


def interrupt_build(project, *options):
    """Stop a build once it has made its private directories."""
    before = set(scratch(project))
    build = subprocess.Popen([BIN, 'build', *options], cwd=project, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
    deadline = time.monotonic() + 60
    while len(set(scratch(project)) - before) < 2 and build.poll() is None and time.monotonic() < deadline:
        time.sleep(0.005)
    os.killpg(build.pid, signal.SIGINT)
    assert build.wait(timeout=60) == -signal.SIGINT, 'the build ended before it could be interrupted'
    assert scratch(project), 'an interrupted build left nothing to remove'


def main():
    with tempfile.TemporaryDirectory(prefix='interrupted-build-', dir=ROOT / 'build') as directory:
        project = Path(directory) / 'app'
        assert elisapkg(directory, 'new', 'app').returncode == 0
        assert elisapkg(directory, 'new', '--lib', 'helper').returncode == 0
        assert elisapkg(project, 'add', '--path', '../helper').returncode == 0

        # Another build removes the files, and so does `clean`.
        for options in ([], ['--release']):
            interrupt_build(project, *options)
            result = elisapkg(project, 'build')
            assert result.returncode == 0 and not scratch(project), (options, result, scratch(project))
            elisapkg(project, 'clean')
        interrupt_build(project)
        result = elisapkg(project, 'clean')
        assert result.returncode == 0 and not (project / '.elisapkg/build').exists(), result

        # While a build holds the shared lock, nobody removes anything.
        interrupt_build(project)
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
