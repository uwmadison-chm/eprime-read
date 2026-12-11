"""scripts/release.py: date versions and changelog edits for `just bump`."""

import datetime
import importlib.util
from pathlib import Path

import pytest

_path = Path(__file__).parent.parent / "scripts" / "release.py"
_spec = importlib.util.spec_from_file_location("release", _path)
assert _spec is not None
assert _spec.loader is not None
release = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(release)

DAY = datetime.date(2026, 12, 10)

CHANGELOG = """# Changelog

## [Unreleased]

### Fixed

- A thing.

## [2026.11.2] - 2026-11-02

- Older.

[Unreleased]: https://example.invalid/compare/v2026.11.2...HEAD
[2026.11.2]: https://example.invalid/releases/tag/v2026.11.2
"""


@pytest.fixture
def versions(monkeypatch):
    """Set the tags and pyproject version next_version sees."""

    def set_versions(current, tags=()):
        monkeypatch.setattr(release, "current_version", lambda: current)
        monkeypatch.setattr(release, "tagged_versions", lambda: set(tags))

    return set_versions


def test_default_is_today_without_leading_zeros(versions):
    versions("0.1.0")
    assert release.next_version(today=datetime.date(2026, 3, 4)) == "2026.3.4"


def test_second_release_same_day_gets_a_suffix(versions):
    versions("2026.12.10", tags=["2026.12.10"])
    assert release.next_version(today=DAY) == "2026.12.10.1"
    versions("2026.12.10.1", tags=["2026.12.10", "2026.12.10.1"])
    assert release.next_version(today=DAY) == "2026.12.10.2"


def test_never_goes_backwards(versions):
    """An untagged bump already in pyproject still counts as taken."""
    versions("2026.12.10.1", tags=["2026.12.10"])
    assert release.next_version(today=DAY) == "2026.12.10.2"


@pytest.mark.parametrize("bad", ["2026.01.5", "2026.13.1", "26.1.1", "2026.1.5.0"])
def test_requested_version_must_be_a_date(versions, bad):
    versions("0.1.0")
    with pytest.raises(release.ReleaseError, match="not a date version"):
        release.next_version(bad)


def test_requested_version_must_be_newer(versions):
    versions("2026.12.10", tags=["2026.12.10"])
    with pytest.raises(release.ReleaseError, match="not newer"):
        release.next_version("2026.12.9")
    assert release.next_version("2026.12.11") == "2026.12.11"


def test_changelog_release_retitles_unreleased_and_links_the_tag():
    out = release.release_changelog(CHANGELOG, "2026.12.10", DAY)
    assert "## [Unreleased]\n\n## [2026.12.10] - 2026-12-10\n\n### Fixed" in out
    assert release.has_changelog(out, "2026.12.10")
    refs = [line for line in out.splitlines() if line.startswith("[")]
    assert refs == [
        f"[Unreleased]: {release.REPO_URL}/compare/v2026.12.10...HEAD",
        f"[2026.12.10]: {release.REPO_URL}/releases/tag/v2026.12.10",
        "[2026.11.2]: https://example.invalid/releases/tag/v2026.11.2",
    ]


def test_changelog_with_nothing_unreleased_is_refused():
    done = release.release_changelog(CHANGELOG, "2026.12.10", DAY)
    with pytest.raises(release.ReleaseError, match="nothing under Unreleased"):
        release.release_changelog(done, "2026.12.10.1", DAY)


def test_the_real_changelog_can_be_released():
    text = (Path(__file__).parent.parent / "CHANGELOG.md").read_text(encoding="utf-8")
    out = release.release_changelog(text, "2026.12.10", DAY)
    assert release.has_changelog(out, "2026.12.10")
