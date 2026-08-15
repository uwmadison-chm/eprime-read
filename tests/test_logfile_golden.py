"""Byte-for-byte comparison against expectations derived from optimus-ep.

The files in tests/data/expected started life as optimus-ep output, whose
content is verified against E-DataAid, and were then rewritten through Python's
csv module so the quoting is standard rather than Ruby-specific. See
tools/gen_golden.rb and tools/normalize_golden.py for how to regenerate them.
"""

import csv
import io
import os

import pytest

from eprime_read import read_text_file, write_tabfile
from eprime_read.tabwriter import format_field

HERE = os.path.dirname(os.path.abspath(__file__))
EXPECTED = os.path.join(HERE, "data", "expected")

BASENAMES = sorted(
    os.path.splitext(f)[0] for f in os.listdir(EXPECTED) if f.endswith(".tsv")
)


def render(path):
    columns, rows = read_text_file(path)
    out = io.StringIO()
    write_tabfile(out, columns, rows)
    return out.getvalue()


def assert_same_text(produced, expected):
    """Compare line by line so a failure points at one line, not a 2MB blob."""
    p_lines = produced.split("\n")
    e_lines = expected.split("\n")
    for i, (p, e) in enumerate(zip(p_lines, e_lines), start=1):
        if p != e:
            for col, (pc, ec) in enumerate(zip(p.split("\t"), e.split("\t")), start=1):
                if pc != ec:
                    pytest.fail(
                        "line %d, field %d: produced %r, expected %r" % (i, col, pc, ec)
                    )
            pytest.fail(
                "line %d differs in field count: produced %d, expected %d"
                % (i, len(p.split("\t")), len(e.split("\t")))
            )
    assert len(p_lines) == len(e_lines), "produced %d lines, expected %d" % (
        len(p_lines),
        len(e_lines),
    )


@pytest.mark.parametrize("basename", BASENAMES)
def test_matches_optimus_ep(basename, inputs, expected):
    produced = render(str(inputs / (basename + ".txt")))
    with open(str(expected / (basename + ".tsv")), "r", newline="") as f:
        assert_same_text(produced, f.read())


@pytest.mark.parametrize("basename", BASENAMES)
def test_output_agrees_with_python_csv(basename, inputs):
    """The hand-rolled writer should be indistinguishable from csv.writer.

    That is the property the expectations rely on: they were normalized with
    csv.writer, so any divergence here would show up as a quoting mismatch
    rather than as a data problem.
    """
    columns, rows = read_text_file(str(inputs / (basename + ".txt")))
    out = io.StringIO()
    writer = csv.writer(out, delimiter="\t", quotechar='"', lineterminator="\n")
    writer.writerow(columns)
    writer.writerows([row.get(c) for c in columns] for row in rows)
    assert render(str(inputs / (basename + ".txt"))) == out.getvalue()


def test_missing_and_empty_are_both_blank():
    assert format_field(None) == ""
    assert format_field("") == ""


@pytest.mark.parametrize(
    "value,expected_field",
    [
        ("plain", "plain"),
        ("has\ttab", '"has\ttab"'),
        ('has"quote', '"has""quote"'),
        ("has\nnewline", '"has\nnewline"'),
        (3, "3"),
    ],
)
def test_field_quoting(value, expected_field):
    assert format_field(value) == expected_field


def test_missing_values_survive_as_none_in_rows(inputs):
    """The interchange format keeps missing (None) distinct from empty ("")."""
    columns, rows = read_text_file(str(inputs / "ANT_Practice_mouse_play-1-1.txt"))
    values = [v for row in rows for v in row.values()]
    assert any(v is None for v in values)
    assert any(v == "" for v in values)


def test_inputs_are_paired(inputs):
    """Every .txt input should have a binary partner of the same basename."""
    by_base = {}
    for path in inputs.iterdir():
        by_base.setdefault(path.stem, set()).add(path.suffix.lower())
    unpaired = {
        base: sorted(exts)
        for base, exts in by_base.items()
        if not ({".edat", ".edat2", ".edat3"} & exts) or ".txt" not in exts
    }
    assert unpaired == {}


def test_every_input_has_an_expectation(inputs, expected):
    logs = {p.stem for p in inputs.glob("*.txt")}
    assert logs == {p.stem for p in expected.glob("*.tsv")}
