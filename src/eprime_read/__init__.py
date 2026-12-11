"""Readers for files written by PST's E-Prime software."""

import logging
from importlib.metadata import version as _version

from .edat import EdatFile, read_edat_file
from .errors import DamagedFileError, EprimeReadError, UnknownTypeError
from .mfc import MfcError
from .reader import merge_tables, read, read_all, read_text_file

# pyproject.toml is the only place the version is written; bump it with
# `uv version --bump patch|minor|major`.
__version__ = _version("eprime-read")

# A library logs; the application decides where that goes. Without a handler of
# its own here, Python's last-resort handler would print warnings to stderr in
# every program that imports us.
logging.getLogger(__name__).addHandler(logging.NullHandler())

__all__ = [
    "DamagedFileError",
    "EdatFile",
    "EprimeReadError",
    "MfcError",
    "UnknownTypeError",
    "merge_tables",
    "read",
    "read_all",
    "read_edat_file",
    "read_text_file",
]
