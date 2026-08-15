"""Tab-delimited writer for E-Prime data.

Fields are quoted only when they have to be: when they contain a tab, a double
quote, or a line break. A missing value and an empty value are both written as
an empty field.

optimus-ep writes through Ruby's CSV, which additionally renders an empty
string as a quoted "" while rendering nil as an empty field. That is a quirk of
Ruby's CSV (quote_empty: true) rather than anything E-Prime means, and it
affects tens of thousands of fields in a typical file, so it is off by default.
Pass ruby_csv_compat=True to reproduce optimus-ep byte-for-byte.

The missing/empty distinction is not lost -- it survives in the row dicts as
None versus "", which is where it can actually be acted on.
"""

QUOTE = '"'
COL_SEP = "\t"
ROW_SEP = "\n"

_NEEDS_QUOTING = (QUOTE, COL_SEP, "\r", "\n")


def format_field(value, ruby_csv_compat=False):
    if value is None:
        return ""
    field = str(value)
    if field == "":
        return QUOTE + QUOTE if ruby_csv_compat else ""
    if any(ch in field for ch in _NEEDS_QUOTING):
        return QUOTE + field.replace(QUOTE, QUOTE * 2) + QUOTE
    return field


def format_row(values, ruby_csv_compat=False):
    return COL_SEP.join(format_field(v, ruby_csv_compat) for v in values)


def write_tabfile(
    stream, columns, rows, write_column_labels=True, ruby_csv_compat=False
):
    """Write columns/rows (list of dicts) as a tab-delimited file."""
    if write_column_labels:
        stream.write(format_row(columns, ruby_csv_compat) + ROW_SEP)
    for row in rows:
        stream.write(
            format_row((row.get(c) for c in columns), ruby_csv_compat) + ROW_SEP
        )
