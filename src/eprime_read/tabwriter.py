"""Tab-delimited writer matching Ruby's CSV output, as optimus-ep produces it.

Python's csv module can't be used directly: Ruby's CSV distinguishes nil from
the empty string, writing nil as nothing and "" as a quoted empty field.
"""

QUOTE = '"'
COL_SEP = "\t"
ROW_SEP = "\n"

# Ruby's CSV quotes a field containing the quote char, the column separator,
# or a line break.
_NEEDS_QUOTING = (QUOTE, COL_SEP, "\r", "\n")


def format_field(value):
    if value is None:
        return ""
    field = str(value)
    if field == "":
        # Ruby CSV defaults to quote_empty: true.
        return QUOTE + QUOTE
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
