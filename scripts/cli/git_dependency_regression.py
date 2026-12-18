#!/usr/bin/env python3
"""Git dependencies: an exact commit, its exact bytes, and nothing that runs."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
BIN = os.environ.get('ELISAPKG_BIN', str(ROOT / 'build' / 'elisapkg'))
WINDOWS = os.name == 'nt' or sys.platform in ('msys', 'cygwin')
IDENTITY = {f'GIT_{role}_{field}': value for role in ('AUTHOR', 'COMMITTER') for field, value in (('NAME', 'Test'), ('EMAIL', 'test@example.invalid'))}
# Some Windows programs expand braces as a shell does.
BRANCH = 'next-{1}'
PROGRAM = b'def main() -> i64:\n    Util::add(2, 3) - 5\n'


class Trial:
    """Packages and repositories in one folder, with Git settings of their own."""

    def __init__(self, folder):
        self.folder = folder
        self.settings = folder / 'gitconfig'
        self.settings.write_text('[core]\n\tautocrlf = true\n')
        self.environment = {**os.environ, **IDENTITY, 'GIT_CONFIG_GLOBAL': str(self.settings), 'GIT_CONFIG_NOSYSTEM': '1'}

    def git(self, repository, *arguments):
        result = subprocess.run(['git', '-c', 'core.autocrlf=false', *arguments], cwd=repository, env=self.environment, capture_output=True, text=True, timeout=120, check=True)
        return result.stdout.strip()

    def commit(self, repository):
        self.git(repository, 'add', '--all')
        self.git(repository, 'commit', '--quiet', '--message', 'change')
        return self.git(repository, 'rev-parse', 'HEAD')

    def run(self, directory, *arguments, status=0, **environment):
        raw = subprocess.run([BIN, *arguments], cwd=directory, env={**self.environment, **environment}, capture_output=True, timeout=300, check=False)
        # elisapkg writes UTF-8 even where folder names hold letters outside
        # ASCII; text in a Windows code page would not decode.
        streams = [raw.stdout, raw.stderr]
        valid = all(not stream or stream.decode('utf-8', 'ignore').encode() == stream for stream in streams)
        stdout, stderr = (stream.decode('utf-8', 'backslashreplace').replace('\r\n', '\n') for stream in streams)
        result = subprocess.CompletedProcess(raw.args, raw.returncode, stdout, stderr)
        assert result.returncode == status, (arguments, status, result)
        assert valid, (arguments, 'wrote text that is not UTF-8', result)
        return result

    def library(self, name):
        repository = self.folder / name
        self.run(self.folder, 'new', name, '--lib', '--vcs', 'none')
        self.git(repository, 'init', '--quiet', '--initial-branch=main', '.')
        return repository

    def refused(self, directory, expected, *arguments, status):
        """The command fails, says why, and leaves the manifest as it was."""
        manifest = (directory / 'elisapkg.json').read_bytes()
        result = self.run(directory, *arguments, status=status)
        assert expected in result.stderr and 'error: ' in result.stderr, (expected, result)
        assert (directory / 'elisapkg.json').read_bytes() == manifest, arguments


def checkout(project, commit):
    return project / '.elisapkg' / 'git' / commit


def hostile_library(trial, base):
    """`util`, which depends on `base` and asks Git to run and change things."""
    util = trial.library('util')
    trial.run(util, 'add', '--git', base.as_uri())
    marker = trial.folder / 'filter-ran'
    with trial.settings.open('a') as settings:
        settings.write(f'[filter "evil"]\n\tsmudge = "touch \'{marker.as_posix()}\'; cat"\n')
    (util / '.gitattributes').write_text('* text eol=crlf ident\nnote.txt filter=evil\n')
    (util / 'note.txt').write_bytes(b'$Id$\nline\n')
    (util / '.env').write_text('SECRET=1\n')
    if not WINDOWS:
        (util / 'link').symlink_to('/etc/hosts')
    trial.git(util, '-c', 'filter.evil.smudge=', 'add', '--all')
    first = trial.commit(util)
    trial.git(util, 'tag', '--annotate', '--message', 'v1', 'v1')
    (util / 'README.md').write_text('newer\n')
    trial.git(util, 'checkout', '--quiet', '-b', BRANCH)
    second = trial.commit(util)
    trial.git(util, 'checkout', '--quiet', 'main')
    return util, first, second, marker


def check_adding(trial, app, util, first, marker):
    # In a Git hook, these name the index of the repository being committed to.
    outer = trial.folder / 'outer-index'
    outer.write_text('kept')
    result = trial.run(app, 'add', '--git', util.as_uri(), '--tag', 'v1', GIT_INDEX_FILE=str(outer), GIT_DIR=str(trial.folder / 'outer'))
    assert 'added Git dependency util from' in result.stdout and first in result.stdout, result
    assert outer.read_text() == 'kept' and not (trial.folder / 'outer').exists()
    manifest = json.loads((app / 'elisapkg.json').read_text())
    assert manifest['dependencies'] == {'util': {'git': util.as_uri(), 'rev': first}}, manifest
    files = checkout(app, first)
    assert (files / 'note.txt').read_bytes() == b'$Id$\nline\n' and not marker.exists()
    assert b'\r' not in (files / 'src' / 'lib.elisa').read_bytes()
    assert not (files / '.git').exists()
    if not WINDOWS:
        assert not (files / 'link').is_symlink() and (files / 'link').read_text() == '/etc/hosts'
    (app / 'src' / 'main.elisa').write_bytes(PROGRAM)
    trial.run(app, 'run')
    packages = {package['name']: package for package in json.loads(trial.run(app, 'tree', '--json').stdout)['packages']}
    assert packages['util']['source'] == {'type': 'git', 'rev': first} and packages['util']['dependencies'] == ['base'], packages
    assert 'nothing changed' in trial.run(app, 'add', 'util', '--git', util.as_uri()).stdout
    # A folder, as `git clone` takes one, from where elisapkg was started.
    folder = os.path.relpath(util, app / 'src')
    result = trial.run(app / 'src', 'add', 'util', '--git', folder)
    assert ('nothing changed' if not WINDOWS else 'util') in result.stdout, result


def check_moving(trial, app, util, first, second):
    # Neither of these moves a commit, and both say what does.
    for arguments in (('update',), ('update', 'util'), ('update', '--dry-run'), ('outdated',)):
        assert f'    elisapkg add util --git {util.as_uri()}\n' in trial.run(app, *arguments).stderr, arguments
    assert f'moved util to commit {second}' in trial.run(app, 'add', '--git', util.as_uri(), '--branch', BRANCH).stdout
    assert json.loads((app / 'elisapkg.json').read_text())['dependencies']['util']['rev'] == second
    assert first in trial.run(app, 'cache', 'gc', '--dry-run').stdout and checkout(app, first).exists()
    abandoned = app / '.elisapkg' / 'git' / '.staging-aaaaaa' / 'folder'
    abandoned.mkdir(parents=True)
    (abandoned / '.env').write_text('x')
    assert 'removed 2 unused Git commits' in trial.run(app, 'cache', 'gc').stdout
    assert not checkout(app, first).exists() and not abandoned.parent.exists() and checkout(app, second).exists()


def check_changed_sources(trial, app, second):
    """Changed sources are not the commit's: neither locked nor built."""
    library = checkout(app, second) / 'src' / 'lib.elisa'
    original = library.read_bytes()
    lock = (app / 'elisapkg.lock').read_bytes()
    library.write_bytes(original + b'# changed\n')
    for arguments in (('build',), ('resolve', '--offline'), ('tree',)):
        trial.refused(app, 'the sources of `util` from Git were changed in', *arguments, status=3)
    assert (app / 'elisapkg.lock').read_bytes() == lock
    fetched = trial.run(app, 'fetch')
    assert library.read_bytes() == original and fetched.stdout == 'the sources match elisapkg.lock\n', fetched
    assert fetched.stderr == f'downloaded util at commit {second}\n' and trial.run(app, 'fetch').stderr == '', fetched
    library.write_bytes(original + b'# changed\n')
    trial.run(app, 'resolve')
    assert library.read_bytes() == original and (app / 'elisapkg.lock').read_bytes() == lock


def check_fresh_copy(trial, app, util):
    """A fresh copy downloads only when asked to, and gets what is locked."""
    clone = trial.folder / 'clone'
    shutil.copytree(app, clone, ignore=shutil.ignore_patterns('.elisapkg'))
    for arguments in (('build',), ('fetch', '--offline'), ('resolve', '--frozen')):
        trial.refused(clone, 'the sources of the Git dependency `util` have not been downloaded yet', *arguments, status=4)
    trial.run(clone, 'fetch')
    trial.run(clone, 'build', '--frozen')
    # Nothing is downloaded again, so the repository may be gone by now.
    away = util.parent / 'away'
    util.rename(away)
    trial.run(clone, 'resolve')
    (clone / '.elisapkg').rename(trial.folder / 'used')
    trial.refused(clone, 'error: cannot get `util` at commit', 'fetch', status=4)
    away.rename(util)
    assert 'comes from a Git repository' in trial.run(app, 'package').stderr


def check_refusals(trial, app, util, base):
    address = util.as_uri()
    for expected, status, arguments in (
        ('holds a user name or password', 2, ('--git', 'https://me:secret@example.invalid/x')),
        ('holds a user name or password', 2, ('--git', 'https://token@example.invalid/x')),
        ('is not the address of a Git repository', 2, ('--git', 'http://example.invalid/x')),
        # Without `://`, an address is taken as a folder.
        ('there is no folder at `ext::sh -c true`', 2, ('--git', 'ext::sh -c true')),
        ('there is no folder at `missing-folder`', 2, ('--git', 'missing-folder')),
        # Windows would sign in to these servers.
        ('is not the address of a Git repository', 2, ('--git', 'file://server/share')),
        ('is not the address of a Git repository', 2, ('--git', 'file:////server/share')),
        ('is not the address of a Git repository', 2, ('--git', 'file:///%5C%5Cserver/share')),
        ('is not the address of a Git repository', 2, ('--git', 'ssh://-oProxyCommand=true/x')),
        ('is not a full commit hash', 2, ('--git', address, '--rev', 'abc')),
        ('is not a name that a Git branch or tag can have', 2, ('--git', address, '--tag', 'a:b')),
        ('cannot get the tag `none`', 4, ('--git', address, '--tag', 'none')),
        # A missing tag or branch comes with the command that lists them.
        (f'`git ls-remote --tags {address}` lists its tags', 4, ('--git', address, '--tag', 'none')),
        (f'`git ls-remote --heads {address}` lists its branches', 4, ('--git', address, '--branch', 'none')),
        ('is an annotated tag, not a commit', 2, ('--git', address, '--rev', trial.git(util, 'rev-parse', 'v1'))),
        ('holds the package `util`', 3, ('other', '--git', address)),
        ('elisapkg add --git https://example.invalid/x.git', 2, ('git+https://example.invalid/x.git',)),
        ('give package names', 2, ('--tag', 'v1', 'util')),
        ('give package names', 2, ('--git', address, '--path', '../util')),
    ):
        trial.refused(app, expected, 'add', *arguments, status=status)

    # A package from Git may not use a folder that only its author has.
    outside = trial.library('outside')
    trial.run(outside, 'add', '--path', '../base')
    trial.commit(outside)
    trial.refused(app, 'depends on `base`, a folder outside its repository', 'add', '--git', outside.as_uri(), status=3)
    empty = trial.folder / 'empty'
    empty.mkdir()
    trial.git(empty, 'init', '--quiet', '.')
    (empty / 'file').write_text('x')
    trial.commit(empty)
    trial.refused(app, 'holds no usable package', 'add', '--git', empty.as_uri(), status=4)

    manifest = app / 'elisapkg.json'
    good = manifest.read_text()
    for broken in ({'git': address}, {'git': address, 'rev': 'main'}, {'git': address, 'rev': 'a' * 40, 'path': '../util'}, {'git': address, 'rev': 'a' * 40, 'branch': 'main'}):
        manifest.write_text(json.dumps({**json.loads(good), 'dependencies': {'util': broken}}))
        trial.run(app, 'check-manifest', status=2)
    manifest.write_text(good)


def check_several_packages(trial, private):
    """One repository with several packages, found by name in its workspace."""
    many = trial.folder / 'many'
    libraries = many / 'libs'
    libraries.mkdir(parents=True)
    for name, options in (('core', ['--lib']), ('extra', ['--lib']), ('util', [])):
        trial.run(libraries, 'new', name, *options, '--vcs', 'none')
    trial.run(libraries / 'extra', 'add', '--path', '../core')
    trial.run(libraries / 'util', 'add', '--path', '../core')
    (libraries / 'util' / 'src' / 'main.elisa').write_bytes(b'def main() -> i64:\n    Core::add(2, 3) - 5\n')
    (many / 'elisapkg-workspace.json').write_text('{"schema-version": 1, "members": ["libs/core", "libs/extra", "libs/util"]}\n')
    trial.git(many, 'init', '--quiet', '--initial-branch=main', '.')
    commit = trial.commit(many)
    trial.run(trial.folder, 'new', 'user', '--vcs', 'none')
    user, address = trial.folder / 'user', many.as_uri()
    trial.refused(user, 'holds the packages `core`, `extra`, `util`\n', 'add', '--git', address, status=3)
    trial.refused(user, '`util`, not `none`', 'add', 'none', '--git', address, status=3)
    trial.run(user, 'add', 'extra', '--git', address)
    manifest = json.loads((user / 'elisapkg.json').read_text())
    assert manifest['dependencies'] == {'extra': {'git': address, 'rev': commit, 'path': 'libs/extra'}}, manifest
    assert 'nothing changed' in trial.run(user, 'add', 'extra', '--git', address).stdout
    (user / 'src' / 'main.elisa').write_bytes(b'def main() -> i64:\n    Extra::add(2, 3) + Core::add(0, 0) - 5\n')
    trial.run(user, 'run')

    # Also the package that `extra` has beside it must be the commit's.
    core = checkout(user, commit) / 'libs' / 'core' / 'src' / 'lib.elisa'
    original = core.read_bytes()
    core.write_bytes(original + b'# changed\n')
    for arguments in (('build',), ('resolve', '--offline')):
        trial.refused(user, 'from Git were changed in', *arguments, status=3)
    trial.run(user, 'fetch')
    assert core.read_bytes() == original
    good = (user / 'elisapkg.json').read_text()
    for folder in ('../libs/extra', 'libs/../libs/extra', '/libs', 'libs//extra', './libs/extra', 'libs/extra/', '', 'C:/libs'):
        (user / 'elisapkg.json').write_text(good.replace('"libs/extra"', json.dumps(folder)))
        trial.run(user, 'check-manifest', status=2)
    (user / 'elisapkg.json').write_text(good)

    home, prefix = private / 'many-home', private / 'many-prefix'
    home.mkdir(mode=0o700)
    result = trial.run(trial.folder, 'install', '--git', address, 'util', '--root', str(prefix), ELISAPKG_HOME=str(home))
    assert 'installed util to' in result.stdout, result
    assert [path.name for path in (home / 'git' / '.elisapkg' / 'git').iterdir()] == ['repository']
    result = trial.run(trial.folder, 'install', '--git', address, '--root', str(prefix), status=3, ELISAPKG_HOME=str(home))
    assert 'say which one' in result.stderr, result


def private_folder():
    """Where only this user can change files, as installing asks for. On
    Windows, a folder on another drive is open to other accounts."""
    if not WINDOWS:
        return ROOT / 'build'
    if os.name == 'nt':
        return Path.home()
    return Path(subprocess.run(['cygpath', '-u', os.environ['USERPROFILE']], capture_output=True, text=True, check=True).stdout.strip())


def check_installing(trial, app, base, private):
    """`install --git` needs no project, and leaves only the program."""
    tool = trial.library('tool')
    (tool / 'elisapkg.json').write_text((app / 'elisapkg.json').read_text().replace('"app"', '"tool"'))
    (tool / 'src' / 'main.elisa').write_bytes(PROGRAM)
    trial.commit(tool)
    trial.git(tool, 'tag', 'v1')
    home, prefix = private / 'home', private / 'prefix'
    outside = trial.folder / 'elsewhere'
    outside.mkdir()
    home.mkdir(mode=0o700)

    def install(*arguments, status=0):
        return trial.run(outside, 'install', *arguments, status=status, ELISAPKG_HOME=str(home))

    program = prefix / 'bin' / ('tool.exe' if WINDOWS else 'tool')
    assert 'installed tool to' in install('--git', tool.as_uri(), '--tag', 'v1', '--root', str(prefix)).stdout
    subprocess.run([str(program)], check=True, timeout=60)
    kept = sorted(path.name for path in (home / 'git' / '.elisapkg' / 'git').iterdir())
    assert kept == ['repository'] and not list(outside.iterdir()), kept
    # A relative folder starts here, not in the download folder.
    assert 'replaced tool' in install('--git', os.path.relpath(tool, outside), '--root', str(prefix)).stdout
    assert 'replaced tool' in install('--git', tool.as_uri(), '--root', str(prefix), '--release').stdout
    assert 'a library is not run or installed' in install('--git', base.as_uri(), '--root', str(prefix), status=6).stderr
    for arguments in (('--git',), ('--git', tool.as_uri(), '--local'), ('--git', tool.as_uri(), 'tool', 'other'), ('--tag', 'v1'), ('--git', tool.as_uri(), '--path', '.')):
        assert 'give --git URL once' in install(*arguments, status=2).stderr, arguments
    install('--git', tool.as_uri(), '--tag', 'none', status=4)
    if not WINDOWS:
        home.chmod(0o777)
        refused = install('--git', tool.as_uri(), status=7).stderr
        assert 'where no other user can replace it' in refused and str(home) in refused, refused


def main():
    if shutil.which('git') is None:
        print('skipped: Git dependencies need git')
        return
    (ROOT / 'build').mkdir(exist_ok=True)
    # A space and a letter outside ASCII in every path: `add --git FOLDER`
    # must turn them into a file address that Git reads back. The Elisa
    # compiler cannot open a source file whose path holds a letter outside
    # ASCII on Windows yet, so there the folder name has only the space.
    prefix = 'git dependencies.' if WINDOWS else 'git dependencies é.'
    with tempfile.TemporaryDirectory(prefix=prefix, dir=ROOT / 'build') as temporary:
        trial = Trial(Path(temporary).resolve())
        base = trial.library('base')
        trial.commit(base)
        util, first, second, marker = hostile_library(trial, base)
        trial.run(trial.folder, 'new', 'app', '--vcs', 'none')
        app = trial.folder / 'app'
        check_adding(trial, app, util, first, marker)
        check_moving(trial, app, util, first, second)
        check_changed_sources(trial, app, second)
        check_fresh_copy(trial, app, util)
        check_refusals(trial, app, util, base)
        with tempfile.TemporaryDirectory(prefix='elisapkg-git.', dir=private_folder()) as private:
            check_installing(trial, app, base, Path(private).resolve())
            check_several_packages(trial, Path(private).resolve())
        assert not marker.exists()
    print('Git dependency regressions passed')


if __name__ == '__main__':
    main()
