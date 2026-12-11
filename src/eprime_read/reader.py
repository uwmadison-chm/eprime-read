"""Entry points for reading E-Prime data files into columns + rows."""

import logging
import os
from collections.abc import Iterable
from pathlib import Path
from typing import BinaryIO

from ._typing import StrPath, Table
from .edat import is_ole, read_edat_file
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


def parse_text(
    raw: bytes, columns: Iterable[str] | None = None, force: bool = False
) -> Table:
    """Parse the bytes of an E-Prime text log, returning (columns, rows)."""
    text = decode_text(raw)
    if not LogfileParser.can_parse(text):
        # No path in the message: callers know which file they handed over, and
        # the CLI prefixes each error with it.
        raise UnknownTypeError("not an E-Prime log file")
    parser = LogfileParser(text, columns=columns, force=force)
    return parser.to_rows()


def read_text_file(
    path: StrPath, columns: Iterable[str] | None = None, force: bool = False
) -> Table:
    """Read an E-Prime text log (.txt), returning (columns, rows).

    See `read` for the meaning of the arguments and the return value.
    """
    return parse_text(Path(path).read_bytes(), columns=columns, force=force)


def is_binary(path: StrPath) -> bool:
    """Whether `path` should go to the .edat reader rather than the text one.

    The suffix decides when it is one E-Prime uses. Anything else is sniffed,
    so a renamed .edat still reads; what is not an OLE2 file is tried as text.
    """
    suffix = Path(path).suffix.lower()
    if suffix in BINARY_SUFFIXES:
        return True
    if suffix in TEXT_SUFFIXES:
        return False
    return is_ole(path)


def read(
    source: StrPath | BinaryIO,
    columns: Iterable[str] | None = None,
    force: bool = False,
) -> Table:
    """Read an E-Prime file, returning (columns, rows).

    `source` is a str or os.PathLike naming a text log (.txt) or a binary data
    file (.edat, .edat2, .edat3), or a binary file object open for reading,
    such as sys.stdin.buffer. A path with any other suffix, and anything read
    from a file object, is sniffed: an OLE2 compound document is read as
    binary, anything else as a text log. A file object is read to the end.

    `columns`, if given, is the column list to return in place of the one found
    in the file -- an output order, as the CLI's --columns uses it. Rows still
    carry every column found.

    `force` keeps going when a file is damaged, returning whatever could be
    read before the damage instead of raising DamagedFileError. What was wrong
    is logged as a warning on the eprime_read logger.

    `rows` is a list of dicts keyed by column name, one per lowest-level frame
    (usually a trial). A value is None where the column does not apply at that
    row's level, and "" where E-Prime logged an empty string.
    """
    if not isinstance(source, (str, os.PathLike)):
        data = source.read()
        if is_ole(data):
            logger.debug("reading a file object as an E-Prime binary file")
            return read_edat_file(data, columns=columns, force=force)
        logger.debug("reading a file object as an E-Prime text log")
        return parse_text(data, columns=columns, force=force)
    if is_binary(source):
        logger.debug("reading %s as an E-Prime binary file", source)
        return read_edat_file(source, columns=columns, force=force)
    logger.debug("reading %s as an E-Prime text log", source)
    return read_text_file(source, columns=columns, force=force)


def merge_tables(
    tables: Iterable[Table], columns: Iterable[str] | None = None
) -> Table:
    """Combine several (columns, rows) tables into one.

    Columns are unioned in the order they are first seen, after any `columns`
    given; rows are concatenated. A row lacks the keys of columns its own file
    did not have.
    """
    merged = list(columns) if columns else []
    seen = set(merged)
    rows = []
    for table_columns, table_rows in tables:
        for column in table_columns:
            if column not in seen:
                seen.add(column)
                merged.append(column)
        rows.extend(table_rows)
    return merged, rows


def read_all(
    sources: StrPath | Iterable[StrPath],
    columns: Iterable[str] | None = None,
    force: bool = False,
) -> Table:
    """Read one or more E-Prime files into a single (columns, rows) table.

    `sources` is a path or an iterable of paths, of any kind `read` takes.
    The tables are merged the way `eprime-read convert` merges them: columns in
    the order first seen, rows concatenated. `columns` and `force` mean what
    they do for `read`; without `force`, the first damaged file raises.

    The result goes straight into a data frame, keeping the column order::

        columns, rows = read_all(Path("data").glob("*.edat3"))
        df = pandas.DataFrame(rows, columns=columns)  # or polars.DataFrame(rows)
    """
    if isinstance(sources, (str, os.PathLike)):
        sources = [sources]
    columns = list(columns) if columns else None
    return merge_tables(
        (read(source, columns=columns, force=force) for source in sources), columns
    )
