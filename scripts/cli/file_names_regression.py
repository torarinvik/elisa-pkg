#!/usr/bin/env python3
"""Local builds accept any file name and many files; a package explains what
it cannot hold."""
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[2]
BIN = os.environ.get('ELISAPKG_BIN', str(ROOT / 'build' / 'elisapkg'))
WINDOWS = os.name == 'nt' or sys.platform in ('msys', 'cygwin')
NAMES = ['blåbær.txt', '写真.txt', 'emoji😀.txt', 'with space.txt']
# Windows does not allow these.
NAMES += [] if WINDOWS else ['Icon\r', 'a:b.txt', 'back\\slash.txt', 'tab\there', 'new\nline']
HELLO = 'def main() -> i64:\n    0\n'


def elisapkg(directory, *arguments):
    return subprocess.run([BIN, *arguments], cwd=directory, capture_output=True, text=True, timeout=300, check=False)


def project(work, name):
    assert elisapkg(work, 'new', name).returncode == 0
    (work / name / 'src/main.elisa').write_text(HELLO)
    return work / name


def expect_refusal(directory, *expected):
    """`package`, its list and the release check all say why, once."""
    assert elisapkg(directory, 'resolve').returncode == 0
    for command in (['package', '--list'], ['package'], ['publish', '--dry-run']):
        result = elisapkg(directory, *command)
        assert result.returncode == 2 and result.stderr.count('error: ') == 1, (command, result)
        for text in expected:
            assert text in result.stderr, (text, command, result)
    assert not (directory / '.elisapkg/package.tar').exists()


def check_names(work):
    builds = project(work, 'names')
    for name in NAMES:
        (builds / 'src' / name).write_text('x\n')
    for command in (['build'], ['run', '-q'], ['tree']):
        assert elisapkg(builds, *command).returncode == 0, command
    # A change to such a file is noticed like any other.
    (builds / 'src' / NAMES[0]).write_text('changed\n')
    result = elisapkg(builds, 'build')
    assert result.returncode == 0 and 'cached' not in result.stderr, result

    one = project(work, 'one')
    (one / 'src/blåbær.txt').write_text('x\n')
    expect_refusal(one, 'error: `src/blåbær.txt` cannot be packaged', 'rename the file, or leave it')

    long = project(work, 'long')
    (long / 'src' / ('d' * 90)).mkdir()
    (long / 'src' / ('d' * 90) / 'notes.txt').write_text('x\n')
    expect_refusal(long, 'at most 99 characters')

    # A file that is not selected does not matter.
    outside = project(work, 'outside')
    (outside / 'notes').mkdir()
    (outside / 'notes/blåbær.txt').write_text('x\n')
    assert elisapkg(outside, 'resolve').returncode == 0
    result = elisapkg(outside, 'package')
    assert result.returncode == 0 and ' -> .elisapkg/package.tar sha256:' in result.stdout, result
    with tarfile.open(outside / '.elisapkg/package.tar') as archive:
        assert archive.getnames() == ['elisapkg.json', 'elisapkg.lock', 'src/main.elisa'], archive.getnames()


def check_selection(work):
    many = project(work, 'many')
    for index in range(600):
        (many / 'src' / f'{index}.txt').write_text('x\n')
    expect_refusal(many, 'error: a package holds at most 512 files')
    # That limit is for packages: a project can be larger and still build.
    assert elisapkg(many, 'build').returncode == 0
    for index in range(600, 4100):
        (many / 'src' / f'{index}.txt').write_text('x\n')
    result = elisapkg(many, 'build')
    assert result.returncode == 3 and 'at most 4096 files and 256 MiB' in result.stderr, result

    elsewhere = project(work, 'elsewhere')
    manifest = elsewhere / 'elisapkg.json'
    manifest.write_text(manifest.read_text().replace('"src/**"', '"lib/**"'))
    expect_refusal(elsewhere, 'error: the package would not hold `src/main.elisa`', 'change `include` or `exclude`')

    if not WINDOWS:
        linked = project(work, 'linked')
        (linked / 'src/link').symlink_to('/etc/hosts')
        result = elisapkg(linked, 'package', '--list')
        assert result.returncode == 2 and 'error: src/link cannot be used' in result.stderr, result


with tempfile.TemporaryDirectory(prefix='file-names-', dir=ROOT / 'build') as directory:
    check_names(Path(directory))
    check_selection(Path(directory))
print('file names regression passed')
