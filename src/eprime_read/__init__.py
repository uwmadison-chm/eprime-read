"""Readers for files written by PST's E-Prime software."""

from .edat import EdatFile, read_edat_file
from .errors import DamagedFileError, EprimeReadError, UnknownTypeError
from .mfc import MfcError
from .reader import read, read_text_file

__version__ = "0.1.0"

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
