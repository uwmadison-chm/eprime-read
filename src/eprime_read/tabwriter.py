"""Tab-delimited writer for E-Prime data.

Output follows the same conventions as Python's csv module in QUOTE_MINIMAL
mode: fields are quoted only when they have to be, meaning they contain a tab,
a double quote, or a line break. A missing value and an empty value are both
written as an empty field.

The missing/empty distinction is not lost -- it survives in the row dicts as
None versus "", which is where it can actually be acted on.
"""

QUOTE = '"'
COL_SEP = "\t"
ROW_SEP = "\n"

_NEEDS_QUOTING = (QUOTE, COL_SEP, "\r", "\n")


def format_field(value):
    if value is None:
        return ""
    field = str(value)
    if any(ch in field for ch in _NEEDS_QUOTING):
        return QUOTE + field.replace(QUOTE, QUOTE * 2) + QUOTE
    return field


def format_row(values):
    return COL_SEP.join(format_field(v) for v in values)


def write_tabfile(stream, columns, rows, write_column_labels=True):
    """Write columns/rows (list of dicts) as a tab-delimited file."""
    if write_column_labels:
        stream.write(format_row(columns) + ROW_SEP)
    for row in rows:
        stream.write(format_row(row.get(c) for c in columns) + ROW_SEP)
