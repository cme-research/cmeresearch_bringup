# Copyright 2026 CME Research
# SPDX-License-Identifier: GPL-3.0-only
"""
No sudo rule in this repo may give passwordless root to a user-writable path.

A NOPASSWD rule for a script that the user can edit (home directory, /tmp, a
relative path, a wildcard) is passwordless root for that user. This test scans
every text file in the repo (sudoers snippets as well as README examples that
get copied into /etc/sudoers.d) and checks each NOPASSWD command.
"""

import pathlib
import re

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SELF = pathlib.Path(__file__).resolve()
SKIP_DIRS = {'.git', 'build', 'log', '.claude', '__pycache__'}

# Directories a normal user can write to, or that belong to a user.
USER_WRITABLE_PREFIXES = (
    '/home/', '/tmp/', '/var/tmp/', '/dev/shm/', '/run/user/', '/run/shm/',
    '/var/lib/docker/',
)
NOPASSWD_RE = re.compile(r'\bNOPASSWD\s*:(?P<cmds>.*)$')
# Other sudoers tags that may follow NOPASSWD: on the same rule.
TAG_RE = re.compile(r'^\s*(?:[A-Z_]+\s*:\s*)+')


def nopasswd_commands(line):
    """Return the commands granted by a NOPASSWD rule in *line* (else [])."""
    match = NOPASSWD_RE.search(line)
    if not match:
        return []
    cmds = []
    for part in match.group('cmds').split(','):
        part = TAG_RE.sub('', part).strip().strip('`')
        if part:
            cmds.append(part)
    return cmds


def problems_in_command(cmd):
    """Return why a NOPASSWD command is unsafe; empty list if it is fine."""
    path = cmd.split()[0]
    problems = []
    if path == 'ALL':
        problems.append('NOPASSWD: ALL')
        return problems
    if not path.startswith('/'):
        problems.append(f'not an absolute path: {path}')
    if path.startswith('~') or path.startswith('$'):
        problems.append(f'path depends on the user: {path}')
    if any(c in path for c in '*?['):
        problems.append(f'wildcard in path: {path}')
    if path.startswith(USER_WRITABLE_PREFIXES):
        problems.append(f'user-writable location: {path}')
    return problems


def repo_text_files():
    """Yield (path, text) for every UTF-8 file in the repo."""
    for path in sorted(ROOT.rglob('*')):
        rel = path.relative_to(ROOT)
        if any(part in SKIP_DIRS for part in rel.parts[:-1]):
            continue
        if not path.is_file() or path.resolve() == SELF:
            continue
        try:
            yield path, path.read_text(encoding='utf-8')
        except (UnicodeDecodeError, OSError):
            continue


@pytest.mark.parametrize('cmd', [
    '/home/robot/ros2_ws/src/cmeresearch_bringup/install/bin/cme_shutdown',
    '~/bin/cme_shutdown',
    'ALL',
    'install/bin/cme_shutdown',
    '/usr/local/sbin/*',
    '/tmp/x.sh',
])
def test_checker_rejects(cmd):
    assert problems_in_command(cmd)


@pytest.mark.parametrize('cmd', [
    '/sbin/shutdown -h now',
    '/usr/sbin/reboot ""',
    '/usr/local/sbin/cme-power off',
])
def test_checker_accepts(cmd):
    assert not problems_in_command(cmd)


def test_parse_rule_with_tags():
    line = 'robot ALL=(root) NOPASSWD: NOEXEC: /sbin/shutdown -h now, /tmp/a'
    assert nopasswd_commands(line) == ['/sbin/shutdown -h now', '/tmp/a']


def test_no_nopasswd_to_user_writable_path():
    found = []
    for path, text in repo_text_files():
        for lineno, line in enumerate(text.splitlines(), 1):
            if line.lstrip().startswith('#'):
                continue
            for cmd in nopasswd_commands(line):
                for problem in problems_in_command(cmd):
                    found.append(f'{path.relative_to(ROOT)}:{lineno}: {problem}')
    assert not found, 'unsafe NOPASSWD sudo rules:\n' + '\n'.join(found)
