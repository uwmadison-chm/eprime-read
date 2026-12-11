# Task runner for eprime-read.
#
# Everything goes through `uv run`, which resolves and syncs the project
# environment from uv.lock on demand. No venv needs to be active, and none of
# these recipes care whether one is.
#
# `just` itself is a dev dependency, so `uv run just <recipe>` works without
# installing it system-wide.
#
# The interpreter comes from .python-version. That pin matters: uv resolves a
# different dependency set per version and ty reads annotations differently, so
# an unpinned `just check` can pass or fail depending on which interpreter uv
# happens to find. Use `just test-all` to cover the versions the package claims.

# Python versions the package supports, per requires-python. The pinned
# development version goes last so it is what the venv is left on.
python_versions := "3.11 3.12 3.13 3.14"

# Format, check and test -- everything that should pass before a release.
default: format check test

# Rewrite files to the project's formatting.
format:
    uv run ruff format .

# Apply every fix ruff is confident about, then reformat.
fix:
    uv run ruff check --fix .
    uv run ruff format .

# Lint, formatting and types. Reports problems; changes nothing.
check: lint typecheck

# Lint, and confirm everything is already formatted.
lint:
    uv run ruff check .
    uv run ruff format --check .

typecheck:
    uv run ty check

# Run the test suite. Extra arguments go to pytest: `just test -k cli -x`.
test *ARGS:
    uv run pytest -q -n auto {{ ARGS }}

# Run the test suite on every Python version the package supports.
test-all:
    #!/usr/bin/env bash
    set -euo pipefail
    for version in {{ python_versions }}; do
        echo "==> Python $version"
        uv run --python "$version" pytest -q
    done

# Checks: twine's strict check, no test files or sample data in the sdist, and
# the CLI run from the wheel in an isolated environment.
#
# Build the sdist and wheel into dist/, and check them as PyPI will see them.
build:
    #!/usr/bin/env bash
    set -euo pipefail
    rm -rf dist
    uv build
    uvx twine check --strict dist/*
    # Tests and sample data live in git only; see tests/data/README.md.
    if tar tzf dist/*.tar.gz | grep -E '^[^/]+/tests/'; then
        echo "error: the sdist contains test files" >&2
        exit 1
    fi
    wheel=(dist/*.whl)
    uv run --isolated --no-project --with "${wheel[0]}" eprime-read --version
    uv run --isolated --no-project --with "${wheel[0]}" \
        eprime-read convert tests/data/inputs/PainPracticeRegression-13-1.edat >/dev/null
    echo "dist/ is good"

# -- Releasing (see CONTRIBUTING.md) -------------------------------------------
#
# Versions are dates, YYYY.M.D, with .N added for a second release the same
# day. The usual sequence: `just bump` on a branch, merge it, then
# `just tag-release` on main.

# Standard library only, so it needs no project environment.
release_py := "uv run --no-project --quiet python scripts/release.py"

# Print the version in pyproject.toml.
version:
    @uv version --short

# List versions with whether each is tagged and on PyPI.
list-versions:
    @git fetch --quiet --tags origin || echo "(could not fetch tags; showing local ones)"
    @{{ release_py }} list

# Set the version (default: today's date), date the changelog, and commit.
bump version="":
    #!/usr/bin/env bash
    set -euo pipefail
    fail() { echo "error: $*" >&2; exit 1; }
    [ -z "$(git status --porcelain)" ] || fail "commit or stash your changes first"
    git fetch --quiet --tags origin || echo "warning: could not fetch tags" >&2
    version="$({{ release_py }} next {{ version }})"
    # The changelog first: it is the step that refuses (nothing to release), and
    # it changes nothing when it does. Undo it if setting the version fails.
    {{ release_py }} changelog "$version"
    uv version --quiet "$version" || { git checkout -- CHANGELOG.md; exit 1; }
    git add pyproject.toml uv.lock CHANGELOG.md
    git commit --quiet -m "Release $version"
    echo "Committed version $version. Merge it to main, then run: just tag-release"

# Pushing the tag starts the Publish workflow, which uploads to PyPI.
#
# Tag the pyproject.toml version on an up-to-date main and push the tag.
tag-release:
    #!/usr/bin/env bash
    set -euo pipefail
    version="$(uv version --short)"
    tag="v$version"
    fail() { echo "error: $*" >&2; exit 1; }
    [ "$(git branch --show-current)" = main ] || fail "tag releases on main"
    [ -z "$(git status --porcelain)" ] || fail "commit or stash your changes first"
    git fetch --quiet --tags origin main
    [ "$(git rev-parse HEAD)" = "$(git rev-parse origin/main)" ] \
        || fail "main and origin/main differ; pull or push first"
    {{ release_py }} has-changelog "$version" \
        || fail "CHANGELOG.md has no section for $version; run just bump"
    git rev-parse -q --verify "refs/tags/$tag" >/dev/null \
        && fail "$tag already exists; run just bump for a new version"
    git tag -a "$tag" -m "eprime-read $version"
    git push --quiet origin "$tag"
    echo "Pushed $tag; the Publish workflow on GitHub takes it from here."

# Install or update the development environment.
sync:
    uv sync

# Delete build output and tool caches.
clean:
    rm -rf dist .ruff_cache .pytest_cache
    find . -name __pycache__ -type d -prune -not -path './.venv/*' -exec rm -rf {} +

# List the available recipes.
help:
    @just --list
