"""Readers for files written by PST's E-Prime software."""

import logging

from .edat import EdatFile, read_edat_file
from .errors import DamagedFileError, EprimeReadError, UnknownTypeError
from .mfc import MfcError
from .reader import read, read_text_file

__version__ = "0.1.0"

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
    "read",
    "read_edat_file",
    "read_text_file",
]
