#!/usr/bin/env python3
"""`ignore` in elisapkg.json leaves files and folders out of builds and packages."""
import json
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[2]
BIN = os.environ.get('ELISAPKG_BIN', str(ROOT / 'build' / 'elisapkg'))
HELLO = 'def main() -> i64:\n    0\n'


def elisapkg(directory, *arguments):
    return subprocess.run([BIN, *arguments], cwd=directory, capture_output=True, text=True, timeout=300, check=False)


def project(work, name):
    assert elisapkg(work, 'new', name).returncode == 0
    (work / name / 'src/main.elisa').write_text(HELLO)
    return work / name


def set_field(directory, key, value):
    path = directory / 'elisapkg.json'
    manifest = json.loads(path.read_text())
    manifest[key] = value
    path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')


def add_clutter(directory):
    """Files that stop a build: a link, one that is too large, and too many."""
    modules = directory / 'web/node_modules'
    (modules / '.bin').mkdir(parents=True)
    try:
        (modules / '.bin/tool').symlink_to('../tool.js')
    except OSError:
        pass  # Windows may not allow links.
    for index in range(4100):
        (modules / f'{index}.js').write_text('x\n')
    (directory / 'data').mkdir()
    with (directory / 'data/set.bin').open('wb') as data:
        data.truncate(65 * 1024 * 1024)
    (directory / 'web/index.html').write_text('kept\n')


def check_build_and_package(work):
    app = project(work, 'app')
    add_clutter(app)
    result = elisapkg(app, 'build')
    assert result.returncode == 3 and '`ignore` in elisapkg.json' in result.stderr, result

    set_field(app, 'ignore', ['web/node_modules', 'data'])
    set_field(app, 'include', ['**'])
    for command in (['build'], ['run', '-q'], ['tree'], ['package']):
        result = elisapkg(app, *command)
        assert result.returncode == 0, (command, result)
    with tarfile.open(app / '.elisapkg/package.tar') as archive:
        names = archive.getnames()
    assert 'web/index.html' in names, names
    assert not any('node_modules' in name or name.startswith('data') for name in names), names

    # Only a change to a file that is not ignored causes a rebuild.
    assert 'cached' in (output := elisapkg(app, 'build')).stdout + output.stderr, output
    (app / 'data/new.txt').write_text('x\n')
    assert 'cached' in (output := elisapkg(app, 'build')).stdout + output.stderr, output
    (app / 'web/index.html').write_text('changed\n')
    output = elisapkg(app, 'build')
    assert output.returncode == 0 and 'cached' not in output.stdout + output.stderr, output

    # A path is matched whole, not as the start of a name.
    (app / 'database').mkdir()
    (app / 'database/kept.txt').write_text('x\n')
    assert elisapkg(app, 'resolve').returncode == 0
    listed = elisapkg(app, 'package', '--list')
    assert 'database/kept.txt' in listed.stdout, listed


def check_dependency(work):
    """The list of a dependency is its own."""
    assert elisapkg(work, 'new', '--lib', 'library').returncode == 0
    library = work / 'library'
    add_clutter(library)
    set_field(library, 'ignore', ['web/node_modules', 'data'])
    user = project(work, 'user')
    set_field(user, 'dependencies', {'library': {'path': '../library'}})
    result = elisapkg(user, 'build')
    assert result.returncode == 0, result
    (user / 'data').mkdir()
    (user / 'data/mine.txt').write_text('x\n')
    output = elisapkg(user, 'build')
    assert output.returncode == 0 and 'cached' not in output.stdout + output.stderr, output


def check_ignored_source(work):
    """The compiler cannot use an ignored file."""
    app = project(work, 'hidden')
    (app / 'src/part.elisa').write_text('def part() -> i64:\n    0\n')
    (app / 'src/main.elisa').write_text('include "./part.elisa"\n\ndef main() -> i64:\n    part()\n')
    assert elisapkg(app, 'build').returncode == 0
    set_field(app, 'ignore', ['src/part.elisa'])
    assert elisapkg(app, 'build').returncode == 6


def check_refusals(work):
    app = project(work, 'refused')
    for value in ('data', [1], ['*.log'], ['data/'], ['/data'], ['../data'], ['./data'], [''], ['a\\b'],
                  ['elisapkg.json'], ['elisapkg.lock'], [f'd{index}' for index in range(257)]):
        set_field(app, 'ignore', value)
        result = elisapkg(app, 'build')
        assert result.returncode == 2 and '`ignore` must be a list' in result.stderr, (value, result)
    for value in (['src'], ['src/main.elisa']):
        set_field(app, 'ignore', value)
        result = elisapkg(app, 'build')
        assert result.returncode == 2 and 'which `ignore` leaves out' in result.stderr, (value, result)
    for value in ([], ['missing'], [f'd{index}' for index in range(256)], ['.venv', 'blåbær']):
        set_field(app, 'ignore', value)
        result = elisapkg(app, 'build')
        assert result.returncode == 0, (value, result)


def main():
    with tempfile.TemporaryDirectory(prefix='elisapkg-ignore-') as temporary:
        work = Path(temporary).resolve()
        check_build_and_package(work)
        check_dependency(work)
        check_ignored_source(work)
        check_refusals(work)
    print('ignore regression passed')


if __name__ == '__main__':
    main()
