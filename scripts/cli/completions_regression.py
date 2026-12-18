#!/usr/bin/env python3
"""Check the shell completion scripts `elisapkg completions SHELL` prints.

The bash script is loaded into bash and asked for completions; the zsh and
fish scripts are checked for syntax when those shells are installed.
"""
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BIN = ROOT / 'build/elisapkg'

# (words typed so far, the word being completed, completions expected)
BASH_CASES = [
    (['elisapkg'], 'bu', ['build']),
    (['elisapkg'], 'i', ['info', 'init', 'install']),
    (['elisapkg'], 'sea', ['search']),
    (['elisapkg', 'build'], '--pro', ['--profile']),
    (['elisapkg', 'check'], '--t', ['--test']),
    (['elisapkg'], 'che', ['check', 'check-manifest']),
    (['elisapkg', 'run'], '--re', ['--release']),
    (['elisapkg', 'new'], '--l', ['--lib']),
    (['elisapkg', 'init'], '--l', ['--lib']),
    (['elisapkg', 'add'], '--l', []),
    (['elisapkg', 'add'], '--d', ['--dev']),
    (['elisapkg', 'remove'], '--d', ['--dev']),
    (['elisapkg', 'toolchain'], 'l', ['link', 'list']),
    (['elisapkg', 'registry'], '', ['add-key', 'check', 'create', 'keys', 'release', 'remove', 'remove-key', 'renew', 'revoke', 'root', 'sign', 'sign-root', 'snapshot', 'targets', 'timestamp', 'trust', 'unyank', 'update', 'yank']),
    (['elisapkg', 'help'], 'unin', ['uninstall']),
    (['elisapkg', 'update'], '--w', ['--workspace']),
    (['elisapkg', 'completions'], '', ['bash', 'fish', 'zsh']),
]


def script(shell):
    result = subprocess.run([str(BIN), 'completions', shell], capture_output=True, text=True,
                            timeout=60, check=True)
    assert result.stderr == '', result
    return result.stdout


def check_bash(directory):
    loaded = directory / 'elisapkg.bash'
    loaded.write_text(script('bash'))
    for typed, current, expected in BASH_CASES:
        words = ' '.join(shlex.quote(word) for word in [*typed, current])
        program = (f'source {shlex.quote(str(loaded))}; COMP_WORDS=({words}); '
                   f'COMP_CWORD={len(typed)}; _elisapkg; '
                   'printf "%s\\n" "${COMPREPLY[@]}"')
        offered = subprocess.run(['bash', '--norc', '-c', program], capture_output=True,
                                 text=True, timeout=60, check=True).stdout.split()
        assert sorted(offered) == expected, (typed, current, offered)


def check_syntax(directory, shell, flag):
    if shutil.which(shell) is None:
        print(f'skip: {shell} is not installed')
        return
    saved = directory / f'elisapkg.{shell}'
    saved.write_text(script(shell))
    subprocess.run([shell, flag, str(saved)], timeout=60, check=True)


def main():
    with tempfile.TemporaryDirectory(prefix='completions-', dir=ROOT / 'build') as raw:
        directory = Path(raw)
        check_bash(directory)
        check_syntax(directory, 'zsh', '-n')
        check_syntax(directory, 'fish', '--no-execute')
    fish = script('fish')
    assert "-a build -d 'Build targets'" in fish
    assert "'__fish_seen_subcommand_from build' -l profile" in fish
    print('shell completion regression passed')
    return 0


if __name__ == '__main__':
    sys.exit(main())
