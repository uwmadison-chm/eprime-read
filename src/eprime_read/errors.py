"""Exceptions raised by eprime_read.

Everything the readers raise on purpose is an EprimeReadError, so callers can
catch that one class to mean "this file could not be read". Anything else that
escapes is a bug.
"""


class EprimeReadError(Exception):
    """Base class for every error eprime_read raises on purpose."""


class UnknownTypeError(EprimeReadError):
    """The file is not one eprime_read recognizes as E-Prime output."""


class DamagedFileError(EprimeReadError):
    """The file looks like E-Prime output but does not decode."""
