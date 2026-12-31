# SPDX-License-Identifier: GPL-3.0-only
"""GitHub releases: one tag and one release per publication of the blueprints.

    python tools/release.py notes     # show the next release, without publishing anything
    python tools/release.py publish   # create the tag and the release, when there is a new one

The number of a release is the highest version among the families (tools/versioning.py):
« bump » gives the next number to the families that change, so a blueprint carries the
number of the release that last changed it. A commit that changes no blueprint (guides,
tools, tests) keeps the same highest number and publishes nothing.

The notes are the changelog entries added since the previous release, in French then in
English, so nothing is lost when a validation failed or was skipped in between.

« publish » runs in the workflows, on main, only once every test has passed. The tag and
the release are created by a single call to GitHub: never one without the other. Running
it again does nothing. It needs the tags and the history (checkout with fetch-depth: 0).

Standard library only.
"""
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import versioning  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
CHANGELOGS = {'Français': 'CHANGELOG.md', 'English': 'CHANGELOG.en.md'}


def run(*command, stdin=None):
    """Output of a command; a failure stops the script with the message of the command."""
    return subprocess.run(command, cwd=ROOT, input=stdin, check=True, text=True,
                          stdout=subprocess.PIPE).stdout


def key(number):
    """Order of the numbers: 2026.12.4.10 comes after 2026.12.4.9."""
    return tuple(int(part) for part in number.split('.'))


def previous():
    """The latest published release, or None. Tags of another form are ignored."""
    tags = [tag for tag in run('git', 'tag', '--list').split() if versioning.VERSION.fullmatch(tag)]
    return max(tags, key=key, default=None)


def entries(text):
    """The entries of a changelog, latest first: [(title, body)]."""
    return [tuple(part.partition('\n')[::2]) for part in text.split('\n## ')[1:]]


def new_entries(text, before, release):
    """The entries added since the previous release.

    The first release has no previous one: it describes the current Home Assistant
    release, from its validation to the latest change.
    """
    if before is not None:
        known = {title for title, _ in entries(before)}
        return [entry for entry in entries(text) if entry[0] not in known]
    found = []
    for title, body in entries(text):
        found.append((title, body))
        if title.startswith(f'Home Assistant {release} '):
            break
    return found


def notes(tag):
    """The text of the next release, in both languages; « tag » is the previous one."""
    blocks = []
    for language, name in CHANGELOGS.items():
        before = None if tag is None else run('git', 'show', f'{tag}:{name}')
        added = new_entries((ROOT / name).read_text(), before, versioning.tested_ha())
        assert added, f'{name}: no entry describes the new version'
        blocks.append(f'## {language}')
        blocks += [f'### {title}\n\n{body.strip()}' for title, body in added]
    return '\n\n'.join(blocks) + '\n'


def publish():
    """Create the release of the checked out commit; return its number, or None."""
    number, latest = versioning.highest(), previous()
    # An older commit whose tests end after a later publication is already part of it.
    if latest is not None and key(number) <= key(latest):
        print(f'Nothing to publish: {number} is not newer than the release {latest}')
        return None
    commit = run('git', 'rev-parse', 'HEAD').strip()
    run('gh', 'release', 'create', number, '--target', commit, '--title', number, '--notes-file', '-',
        stdin=notes(latest))
    print(f'Published: {number} ({commit})')
    return number


if __name__ == '__main__':
    if sys.argv[1:] == ['publish']:
        publish()
    elif sys.argv[1:] == ['notes']:
        print(f'{versioning.highest()} (previous release: {previous()})\n\n{notes(previous())}')
    else:
        sys.exit(__doc__)
