"""Entry points for reading E-Prime data files into columns + rows."""

import os

from .logfile import LogfileParser

TEXT_SUFFIXES = (".txt",)
BINARY_SUFFIXES = (".edat", ".edat2", ".edat3")


class UnknownTypeError(Exception):
    """Raised when a file's type can't be determined."""


def decode_text(raw):
    """Decode an E-Prime text log. Newer versions write UTF-16LE with a BOM."""
    if raw.startswith(b"\xff\xfe"):
        return raw[2:].decode("utf-16-le")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        # E-Prime's pre-Unicode files are Windows ANSI.
        return raw.decode("cp1252")


def read_text_file(path, columns=None, force=False):
    with open(path, "rb") as f:
        text = decode_text(f.read())
    if not LogfileParser.can_parse(text):
        # No path in the message: callers know which file they handed over, and
        # the CLI prefixes each error with it.
        raise UnknownTypeError("not an E-Prime log file")
    parser = LogfileParser(text, columns=columns, force=force)
    return parser.to_rows()


def read(path, columns=None, force=False):
    """Read an E-Prime file, returning (columns, rows).

    Rows are dicts keyed by column name -- the list-of-dicts interchange format.
    """
    suffix = os.path.splitext(path)[1].lower()
    if suffix in BINARY_SUFFIXES:
        from .edat import read_edat_file

        return read_edat_file(path, columns=columns, force=force)
    return read_text_file(path, columns=columns, force=force)
