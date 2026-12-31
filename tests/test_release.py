# SPDX-License-Identifier: GPL-3.0-only
"""GitHub releases (tools/release.py), run in a temporary git repository.

git is the real one; only the call that creates the release on GitHub is recorded instead
of being sent.
"""
import subprocess
import sys
from pathlib import Path

import pytest
from homeassistant.util.yaml import load_yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
import release  # noqa: E402
import versioning  # noqa: E402

HA = '2026.12.4'


# ---------------------------------------------------------------- repository consistency

@pytest.mark.parametrize('name', release.CHANGELOGS.values())
def test_the_current_number_is_described_in_both_changelogs(name):
    """Otherwise the release would be created with a text that ignores its own version."""
    number = versioning.highest()
    titles = [title for title, _ in release.entries((ROOT / name).read_text())]
    if number.endswith('.0'):
        number = f'Home Assistant {versioning.tested_ha()}'
    assert any(f'{number} ' in title for title in titles)


def test_both_changelogs_have_the_same_entries():
    french, english = (release.entries((ROOT / name).read_text()) for name in release.CHANGELOGS.values())
    assert [title.split(' — ')[:-1] for title, _ in french] == [title.split(' — ')[:-1] for title, _ in english]


def test_the_release_waits_for_every_test_and_only_runs_on_main():
    workflow = load_yaml(str(ROOT / '.github/workflows/validate.yml'))
    job = workflow['jobs']['release']
    assert job['needs'] == 'native-tests' and "github.ref == 'refs/heads/main'" in job['if']
    assert "github.event_name != 'pull_request'" in job['if']
    # Only this job may write to the repository.
    assert workflow['permissions'] == {'contents': 'read'} and job['permissions'] == {'contents': 'write'}
    follow = load_yaml(str(ROOT / '.github/workflows/ha-release.yml'))['jobs']['follow']['steps']
    commands = [step.get('run', '') for step in follow]
    published = next(i for i, run in enumerate(commands) if 'git push origin HEAD:main' in run)
    created = next(i for i, run in enumerate(commands) if 'release.py publish' in run)
    assert created > published > next(i for i, run in enumerate(commands) if 'pytest' in run)
    for steps in (job['steps'], follow):
        assert steps[0]['with']['fetch-depth'] == 0


# ---------------------------------------------------------------- releases of a small project

class Project:
    """A git repository with the files read by the script."""

    def __init__(self, path):
        self.path = path
        self.created = []
        self.git('init', '-q', '-b', 'main')
        self.git('config', 'user.name', 'Test')
        self.git('config', 'user.email', 'test@example.invalid')
        for family in versioning.FAMILIES:
            (path / 'src' / family).mkdir(parents=True)
        (path / 'requirements-test.txt').write_text(f'homeassistant=={HA}\n')
        self.titles = []

    def git(self, *command):
        return subprocess.run(['git', *command], cwd=self.path, check=True, text=True,
                              stdout=subprocess.PIPE).stdout.strip()

    def commit(self, *titles, ha=HA, **versions):
        """Commit the given versions (« .0 » by default) and new changelog entries, latest first."""
        self.titles = [*titles, *self.titles]
        (self.path / 'requirements-test.txt').write_text(f'homeassistant=={ha}\n')
        for family in versioning.FAMILIES:
            file = self.path / 'src' / family / 'VERSION'
            if family in versions or not file.exists() or not file.read_text().startswith(f'{ha}.'):
                file.write_text(f'{ha}.{versions.get(family, 0)}\n')
        for name, language in [('CHANGELOG.md', 'fr'), ('CHANGELOG.en.md', 'en')]:
            text = '\n'.join(f'## {title} — date\n\n- {language}: {title}.\n' for title in self.titles)
            (self.path / name).write_text(f'# Title\n\nLinks\n\n{text}')
        self.git('add', '-A')
        self.git('commit', '-q', '--allow-empty', '-m', 'Change')
        return self.git('rev-parse', 'HEAD')


@pytest.fixture
def project(tmp_path, monkeypatch):
    project = Project(tmp_path)
    monkeypatch.setattr(release, 'ROOT', tmp_path)
    monkeypatch.setattr(versioning, 'ROOT', tmp_path)
    real = release.run

    def run(*command, stdin=None):
        if command[0] != 'gh':
            return real(*command, stdin=stdin)
        assert command[:3] == ('gh', 'release', 'create')
        options = dict(zip(command[4::2], command[5::2], strict=True))
        assert options['--title'] == command[3] and options['--notes-file'] == '-'
        project.created.append((command[3], options['--target'], stdin))
        project.git('tag', command[3], options['--target'])  # What GitHub does with the call.
        return ''

    monkeypatch.setattr(release, 'run', run)
    return project


def test_first_release_describes_the_current_home_assistant_release(project):
    commit = project.commit('Lighting 2026.12.4.1', f'Home Assistant {HA}', 'Lighting 2026.12.3.1', lighting=1)
    assert release.publish() == '2026.12.4.1'
    [(tag, target, notes)] = project.created
    assert (tag, target) == ('2026.12.4.1', commit)
    assert notes == (
        '## Français\n\n### Lighting 2026.12.4.1 — date\n\n- fr: Lighting 2026.12.4.1.\n\n'
        '### Home Assistant 2026.12.4 — date\n\n- fr: Home Assistant 2026.12.4.\n\n'
        '## English\n\n### Lighting 2026.12.4.1 — date\n\n- en: Lighting 2026.12.4.1.\n\n'
        '### Home Assistant 2026.12.4 — date\n\n- en: Home Assistant 2026.12.4.\n')


def test_a_release_only_describes_what_is_new(project):
    project.commit(f'Home Assistant {HA}')
    release.publish()
    # Two publications whose validation failed or was skipped, then a third one that passes.
    project.commit('Lighting 2026.12.4.1', lighting=1)
    project.commit('UPS watch 2026.12.4.2', ups_watch=2)
    assert release.publish() == '2026.12.4.2'
    notes = project.created[-1][2]
    assert 'UPS watch 2026.12.4.2' in notes and 'Lighting 2026.12.4.1' in notes
    assert 'Home Assistant' not in notes


def test_nothing_is_published_twice_or_without_a_new_version(project):
    project.commit(f'Home Assistant {HA}')
    assert release.publish() == '2026.12.4.0'
    assert release.publish() is None
    project.commit()  # Guides, tools or tests.
    assert release.publish() is None
    assert len(project.created) == 1


def test_an_older_commit_is_not_published_after_a_later_release(project):
    older = project.commit('Lighting 2026.12.4.10', f'Home Assistant {HA}', lighting=10)
    project.commit('Home Assistant 2026.12.5', ha='2026.12.5')
    assert release.publish() == '2026.12.5.0'
    project.git('checkout', '-q', older)
    assert release.publish() is None


def test_tags_are_compared_as_numbers_and_others_are_ignored(project):
    project.commit(f'Home Assistant {HA}')
    for tag in ['2026.12.4.9', '2026.12.4.10', 'v9999.1.0', 'archive']:
        project.git('tag', tag)
    assert release.previous() == '2026.12.4.10'


def test_a_version_without_a_changelog_entry_is_refused(project):
    project.commit(f'Home Assistant {HA}')
    release.publish()
    project.commit(lighting=1)
    with pytest.raises(AssertionError, match='no entry'):
        release.publish()
    assert len(project.created) == 1
