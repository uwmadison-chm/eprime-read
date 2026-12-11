"""Entry points for reading E-Prime data files into columns + rows."""

import logging
import os
from collections.abc import Iterable

import olefile

from ._typing import StrPath, Table
from .edat import read_edat_file
from .errors import UnknownTypeError
from .logfile import LogfileParser

logger = logging.getLogger(__name__)

TEXT_SUFFIXES = (".txt",)
BINARY_SUFFIXES = (".edat", ".edat2", ".edat3")


def decode_text(raw: bytes) -> str:
    """Decode an E-Prime text log. Newer versions write UTF-16LE with a BOM."""
    if raw.startswith(b"\xff\xfe"):
        return raw[2:].decode("utf-16-le")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        # E-Prime's pre-Unicode files are Windows ANSI.
        logger.debug("not UTF-8; decoding as cp1252")
        return raw.decode("cp1252")


def read_text_file(
    path: StrPath, columns: Iterable[str] | None = None, force: bool = False
) -> Table:
    """Read an E-Prime text log (.txt), returning (columns, rows).

    See `read` for the meaning of the arguments and the return value.
    """
    with open(path, "rb") as f:
        text = decode_text(f.read())
    if not LogfileParser.can_parse(text):
        # No path in the message: callers know which file they handed over, and
        # the CLI prefixes each error with it.
        raise UnknownTypeError("not an E-Prime log file")
    parser = LogfileParser(text, columns=columns, force=force)
    return parser.to_rows()


def is_binary(path: StrPath) -> bool:
    """Whether `path` should go to the .edat reader rather than the text one.

    The suffix decides when it is one E-Prime uses. Anything else is sniffed,
    so a renamed .edat still reads; what is not an OLE2 file is tried as text.
    """
    suffix = os.path.splitext(os.fspath(path))[1].lower()
    if suffix in BINARY_SUFFIXES:
        return True
    if suffix in TEXT_SUFFIXES:
        return False
    return olefile.isOleFile(path)


def read(
    path: StrPath, columns: Iterable[str] | None = None, force: bool = False
) -> Table:
    """Read an E-Prime file, returning (columns, rows).

    `path` is a str or os.PathLike naming a text log (.txt) or a binary data
    file (.edat, .edat2, .edat3). Other suffixes are sniffed: an OLE2 compound
    document is read as binary, anything else as a text log.

    `columns`, if given, is the column list to return in place of the one found
    in the file -- an output order, as the CLI's --columns uses it. Rows still
    carry every column found.

    `force` keeps going when a file is damaged, returning whatever could be
    read before the damage instead of raising.

    `rows` is a list of dicts keyed by column name, one per lowest-level frame
    (usually a trial). A value is None where the column does not apply at that
    row's level, and "" where E-Prime logged an empty string.
    """
    if is_binary(path):
        logger.debug("reading %s as an E-Prime binary file", path)
        return read_edat_file(path, columns=columns, force=force)
    logger.debug("reading %s as an E-Prime text log", path)
    return read_text_file(path, columns=columns, force=force)
