"""Type aliases shared across the package."""

import os
from typing import TypeAlias

Value: TypeAlias = str | int | None
"""A cell: a logged string, a level counter, or None where nothing applies."""

Row: TypeAlias = dict[str, Value]
"""One output row, keyed by column name."""

Table: TypeAlias = tuple[list[str], list[Row]]
"""What every reader returns: the column names, then the rows."""

StrPath: TypeAlias = str | os.PathLike[str]
"""A file path, as a string or a path-like object."""

FileSource: TypeAlias = StrPath | bytes
"""A file path, or a whole file's contents already in memory."""
