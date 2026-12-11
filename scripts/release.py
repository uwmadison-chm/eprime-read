"""Release helpers behind the justfile's version, list-versions and bump recipes.

Versions are dates: YYYY.M.D with no leading zeros (PEP 440 would strip them
anyway), plus .N for the second and later releases on the same day. Tags are
the version with a leading "v". Standard library only, so it runs before the
project environment exists.

    python scripts/release.py next [VERSION]
    python scripts/release.py changelog VERSION
    python scripts/release.py has-changelog VERSION
    python scripts/release.py list
"""

import datetime
import json
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHANGELOG = ROOT / "CHANGELOG.md"
PROJECT = "eprime-read"
REPO_URL = "https://github.com/uwmadison-chm/eprime-read"

DATE_VERSION = re.compile(
    r"^(?P<year>\d{4})\.(?P<month>1[0-2]|[1-9])\.(?P<day>3[01]|[12]\d|[1-9])"
    r"(?:\.(?P<n>[1-9]\d*))?$"
)
UNRELEASED = "## [Unreleased]"


class ReleaseError(Exception):
    """Something a person needs to fix before the release can go ahead."""


def local_today() -> datetime.date:
    """Today in the releaser's own time zone, which is the date they'd expect."""
    return datetime.datetime.now(datetime.UTC).astimezone().date()


def _git(*args: str) -> str:
    result = subprocess.run(
        ["git", *args], cwd=ROOT, capture_output=True, text=True, check=True
    )
    return result.stdout


def tagged_versions() -> set[str]:
    return {tag.removeprefix("v") for tag in _git("tag", "--list", "v*").split()}


def pypi_versions() -> set[str]:
    url = f"https://pypi.org/pypi/{PROJECT}/json"
    try:
        with urllib.request.urlopen(url, timeout=10) as response:
            return set(json.load(response)["releases"])
    except urllib.error.HTTPError as e:
        if e.code == 404:  # Never published.
            return set()
        raise


def current_version() -> str:
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    match = re.search(r'^version = "([^"]+)"', text, re.MULTILINE)
    if match is None:
        raise ReleaseError("no version in pyproject.toml")
    return match.group(1)


def sort_key(version: str) -> tuple[int, ...]:
    return tuple(int(part) if part.isdigit() else -1 for part in version.split("."))


def next_version(
    requested: str | None = None, today: datetime.date | None = None
) -> str:
    """The version to release: `requested`, or today's date, made unique.

    Either way it must sort after every tagged version and the current one, so
    a release can never go backwards.
    """
    taken = tagged_versions() | {current_version()}
    latest = max((sort_key(v) for v in taken), default=())
    if requested:
        if not DATE_VERSION.match(requested):
            raise ReleaseError(
                f"{requested} is not a date version like 2026.12.10 or 2026.12.10.1"
            )
        if sort_key(requested) <= latest:
            raise ReleaseError(
                f"{requested} is not newer than {'.'.join(map(str, latest))}"
            )
        return requested
    day = today or local_today()
    base = f"{day.year}.{day.month}.{day.day}"
    candidate, n = base, 0
    while candidate in taken or sort_key(candidate) <= latest:
        n += 1
        candidate = f"{base}.{n}"
    return candidate


def release_changelog(text: str, version: str, day: datetime.date) -> str:
    """Retitle the Unreleased section as `version` and open a new empty one."""
    lines = text.split("\n")
    try:
        start = lines.index(UNRELEASED)
    except ValueError:
        raise ReleaseError(f"CHANGELOG.md has no {UNRELEASED!r} heading") from None
    end = next(
        (
            i
            for i in range(start + 1, len(lines))
            if lines[i].startswith("## [") or re.match(r"^\[[^\]]+\]: ", lines[i])
        ),
        len(lines),
    )
    if not any(line.strip() for line in lines[start + 1 : end]):
        raise ReleaseError("CHANGELOG.md has nothing under Unreleased to release")
    lines[start : start + 1] = [UNRELEASED, "", f"## [{version}] - {day.isoformat()}"]

    # Link references: Unreleased compares from this tag, and the release links
    # to its own tag. Older references stay as they are, below.
    lines = [line for line in lines if not line.startswith("[Unreleased]: ")]
    while lines and not lines[-1].strip():
        lines.pop()
    refs = [
        f"[Unreleased]: {REPO_URL}/compare/v{version}...HEAD",
        f"[{version}]: {REPO_URL}/releases/tag/v{version}",
    ]
    first_ref = next(
        (i for i, line in enumerate(lines) if re.match(r"^\[[^\]]+\]: ", line)),
        None,
    )
    if first_ref is None:
        lines += ["", *refs]
    else:
        lines[first_ref:first_ref] = refs
    return "\n".join(lines) + "\n"


def has_changelog(text: str, version: str) -> bool:
    return any(line.startswith(f"## [{version}]") for line in text.split("\n"))


def list_versions() -> list[str]:
    tags = tagged_versions()
    try:
        published = pypi_versions()
        pypi_note = ""
    except (urllib.error.URLError, TimeoutError) as e:
        published = set()
        pypi_note = f"(could not reach PyPI: {e})"
    current = current_version()
    versions = sorted(tags | published | {current}, key=sort_key, reverse=True)
    width = max(len("version"), *(len(v) for v in versions))
    out = [f"{'version':<{width}}  tag  PyPI"]
    for version in versions:
        tag = "yes" if version in tags else "-"
        pypi = "yes" if version in published else "-"
        mark = "  <- pyproject.toml" if version == current else ""
        out.append(f"{version:<{width}}  {tag:<3}  {pypi:<4}{mark}".rstrip())
    if pypi_note:
        out.append(pypi_note)
    return out


def main(argv: list[str]) -> int:
    command, *args = argv or ["help"]
    try:
        if command == "next":
            print(next_version(args[0] if args else None))
        elif command == "changelog":
            (version,) = args
            text = CHANGELOG.read_text(encoding="utf-8")
            CHANGELOG.write_text(
                release_changelog(text, version, local_today()),
                encoding="utf-8",
            )
        elif command == "has-changelog":
            (version,) = args
            return (
                0
                if has_changelog(CHANGELOG.read_text(encoding="utf-8"), version)
                else 1
            )
        elif command == "list":
            print("\n".join(list_versions()))
        else:
            print(__doc__)
            return 2
    except ReleaseError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
