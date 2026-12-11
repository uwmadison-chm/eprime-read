# Contributing

## Releasing

Releases are published to PyPI by [`.github/workflows/publish.yml`](.github/workflows/publish.yml) when a tag like `v1.2.3` is pushed. PyPI trusts that workflow running in the `pypi` environment, so no API token is involved. The workflow runs the full CI suite, checks the tag against the version in `pyproject.toml`, builds and checks the distribution once, uploads it to PyPI with attestations, and creates a GitHub release whose notes are the changelog section for that version.

1. Bump the version: `uv version --bump patch` (or `minor`, `major`, or `uv version 1.2.3`). This edits `pyproject.toml` and `uv.lock`; nothing else holds the version.
2. In `CHANGELOG.md`, rename `## [Unreleased]` to `## [1.2.3] - YYYY-MM-DD`, start a new empty `## [Unreleased]` above it, and update the link references at the bottom.
3. Commit, open a pull request, and merge it once CI is green.
4. On an up-to-date `main`, run `just release`. It refuses to run on another branch, with uncommitted changes, out of sync with `origin/main`, or without a changelog section for the version, then creates the annotated tag and pushes it.
5. Watch the Publish workflow in the Actions tab.

If a release fails after the tag is pushed, fix the problem, delete the tag locally and on GitHub (`git tag -d v1.2.3 && git push origin :v1.2.3`), and run `just release` again. Once a version is on PyPI it cannot be uploaded again; bump to the next version instead.
