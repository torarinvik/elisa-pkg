#!/usr/bin/env python3
"""Check `elisapkg init` in a directory that exists: it names the package after
the directory or --name, keeps an ignore file and an entry file that are
there, makes a library of a directory with only src/lib.elisa, refuses bad
names, a second run and a linked entry, and writes nothing when it refuses.
`new` and `init` start a Git repository unless the folder is inside one or
`--vcs none` is given."""
import json
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BIN = ROOT / 'build/elisapkg'


def run(args, **kwargs):
    return subprocess.run([str(a) for a in args], timeout=120, check=True, **kwargs)


with tempfile.TemporaryDirectory(prefix='cli-init-', dir=ROOT / 'build') as directory:
    work = Path(directory)
    (work / 'here').mkdir()
    (work / 'here/.gitignore').write_text('kept\n')
    run([BIN, 'init', '--lib'], cwd=work / 'here', stdout=subprocess.DEVNULL)
    assert (work / 'here/.gitignore').read_text() == 'kept\n'
    here_manifest = json.loads((work / 'here/elisapkg.json').read_text())
    assert here_manifest['package']['name'] == 'here', here_manifest
    assert here_manifest['targets'][0]['kind'] == 'lib', here_manifest
    run([BIN, 'init', work / 'Mixed_Case', '--name', 'chosen'], stdout=subprocess.DEVNULL)
    assert json.loads((work / 'Mixed_Case/elisapkg.json').read_text())['package']['name'] == 'chosen'
    for arguments in ([work / 'Bad_Name'], [work / 'other', '--name', 'Bad'],
                      [work / 'other', '--name'], [work / 'other', '--name', 'a', '--name', 'b']):
        refused = subprocess.run([BIN, 'init', *arguments], capture_output=True, text=True,
                                 timeout=120, check=False)
        assert refused.returncode == 2 and 'error:' in refused.stderr, (arguments, refused)
    assert not (work / 'Bad_Name').exists() and not (work / 'other').exists()
    # Running init again names the file that is in the way and writes nothing.
    again = subprocess.run([BIN, 'init'], cwd=work / 'here', capture_output=True, text=True,
                           timeout=120, check=False)
    assert again.returncode == 2, again
    assert 'elisapkg.json` already exists; this directory already holds a package' in again.stderr, again
    # A file where the package would go is named as one, by both commands.
    (work / 'notes').write_text('kept\n')
    for command, expected in (('init', '`notes` is a file or a link, not a directory'), ('new', 'note: it is a file or a link, not a directory; choose another PATH')):
        refused = subprocess.run([BIN, command, 'notes'], cwd=work, capture_output=True, text=True, timeout=120, check=False)
        assert refused.returncode == 2 and expected in refused.stderr, (command, refused)
    assert (work / 'notes').read_text() == 'kept\n'
    # As `cargo init` does, init keeps an existing entry file, and a
    # directory with only src/lib.elisa becomes a library.
    (work / 'adopted/src').mkdir(parents=True)
    (work / 'adopted/src/main.elisa').write_text('kept\n')
    adopted = subprocess.run([BIN, 'init', work / 'adopted'], capture_output=True, text=True,
                             timeout=120, check=True)
    assert 'keeping the existing src/main.elisa' in adopted.stdout, adopted
    assert (work / 'adopted/src/main.elisa').read_text() == 'kept\n'
    assert json.loads((work / 'adopted/elisapkg.json').read_text())['targets'][0]['kind'] == 'bin'
    (work / 'shapes/src').mkdir(parents=True)
    (work / 'shapes/src/lib.elisa').write_text('kept\n')
    run([BIN, 'init', work / 'shapes'], stdout=subprocess.DEVNULL)
    assert json.loads((work / 'shapes/elisapkg.json').read_text())['targets'][0]['kind'] == 'lib'
    assert not (work / 'shapes/src/main.elisa').exists()
    # A link at the entry path is never followed or replaced.
    (work / 'linked/src').mkdir(parents=True)
    (work / 'linked/src/main.elisa').symlink_to(work / 'adopted/src/main.elisa')
    linked = subprocess.run([BIN, 'init', work / 'linked'], capture_output=True, text=True,
                            timeout=120, check=False)
    assert linked.returncode == 2 and 'is not a regular file' in linked.stderr, linked
    assert not (work / 'linked/elisapkg.json').exists()
    # A package inside a Git repository gets no repository of its own.
    run(['git', 'init', '--quiet', work / 'outer'])
    run([BIN, 'new', 'nested'], cwd=work / 'outer', stdout=subprocess.DEVNULL)
    assert not (work / 'outer/nested/.git').exists()
    refused = subprocess.run([BIN, 'new', 'other', '--vcs', 'svn'], cwd=work, capture_output=True,
                             text=True, timeout=120, check=False)
    assert refused.returncode == 2 and '--vcs takes git or none' in refused.stderr, refused


def inside_repository(path):
    return any((folder / '.git').exists() for folder in [path, *path.parents])


# A repository is started only where there is none yet.
with tempfile.TemporaryDirectory(prefix='cli-init-git-') as directory:
    work = Path(directory).resolve()
    if not inside_repository(work):
        run([BIN, 'new', 'started'], cwd=work, stdout=subprocess.DEVNULL)
        assert (work / 'started/.git').is_dir()
        run([BIN, 'new', 'plain', '--vcs', 'none'], cwd=work, stdout=subprocess.DEVNULL)
        assert not (work / 'plain/.git').exists()
        (work / 'existing').mkdir()
        run([BIN, 'init', '--vcs=none'], cwd=work / 'existing', stdout=subprocess.DEVNULL)
        assert not (work / 'existing/.git').exists()

print('init regression passed')
