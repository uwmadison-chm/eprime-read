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

# Build the sdist and wheel into dist/.
build: check test
    rm -rf dist
    uv build

# Build, then check the result as PyPI and a fresh install will see it.
check-dist:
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
    # Install the wheel alone, away from the project, and use it.
    wheel=(dist/*.whl)
    uv run --isolated --no-project --with "${wheel[0]}" eprime-read --version
    uv run --isolated --no-project --with "${wheel[0]}" \
        eprime-read convert tests/data/inputs/PainPracticeRegression-13-1.edat >/dev/null
    echo "dist/ is good"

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
