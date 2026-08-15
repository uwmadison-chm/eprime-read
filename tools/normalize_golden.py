#!/usr/bin/env python3
"""Rewrite optimus-ep output through Python's csv module.

optimus-ep writes through Ruby's CSV, which renders an empty string as a
quoted "" and a nil as a bare empty field. That distinction is an artifact of
Ruby's CSV (quote_empty: true) rather than anything E-Prime means. Reading each
file back and rewriting it with QUOTE_MINIMAL collapses both spellings to a
bare empty field and puts every other field in standard csv quoting, so the
expectation says what the data is instead of which library produced it.

Usage:
    uv run python tools/normalize_golden.py INPUT.tsv OUTPUT.tsv
"""

import csv
import sys

# Ruby CSV and Python csv agree on delimiter/quoting; only the line terminator
# has to be spelled out, since Python defaults to \r\n.
DIALECT = dict(delimiter="\t", quotechar='"', lineterminator="\n")

# Some experiments log a whole instruction screen into one field.
csv.field_size_limit(1 << 24)


def normalize(src, dest):
    with open(src, "r", newline="", encoding="utf-8") as f_in:
        rows = list(csv.reader(f_in, **DIALECT))
    with open(dest, "w", newline="", encoding="utf-8") as f_out:
        csv.writer(f_out, **DIALECT).writerows(rows)


def main(argv):
    if len(argv) != 3:
        sys.stderr.write(__doc__)
        return 2
    normalize(argv[1], argv[2])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
