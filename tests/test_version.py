"""The version is written once, in pyproject.toml, and read from metadata."""

from importlib.metadata import version

import eprime_read
from eprime_read.cli import main


def test_version_comes_from_metadata():
    assert eprime_read.__version__ == version("eprime-read")


def test_cli_reports_the_version(capsys):
    main(["--version"])
    assert capsys.readouterr().out.strip() == version("eprime-read")
