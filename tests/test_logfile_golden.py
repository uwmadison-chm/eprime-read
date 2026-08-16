"""Byte-for-byte comparison against the expectations in tests/data/expected.

Those files started life as optimus-ep output, whose content is verified
against E-DataAid, and were rewritten through Python's csv module so the
quoting is standard rather than Ruby-specific. They are checked in as plain
fixtures now, so a diff here means the reader changed what it reads.
"""

import io
import os

import pytest

from eprime_read import read_text_file
from eprime_read.cli import write_delimited

HERE = os.path.dirname(os.path.abspath(__file__))
EXPECTED = os.path.join(HERE, "data", "expected")

BASENAMES = sorted(
    os.path.splitext(f)[0] for f in os.listdir(EXPECTED) if f.endswith(".tsv")
)


def render(path):
    columns, rows = read_text_file(path)
    out = io.StringIO()
    write_delimited(out, columns, rows)
    return out.getvalue()


def assert_same_text(produced, expected):
    """Compare line by line so a failure points at one line, not a 2MB blob."""
    p_lines = produced.split("\n")
    e_lines = expected.split("\n")
    for i, (p, e) in enumerate(zip(p_lines, e_lines), start=1):
        if p == e:
            continue
        p_fields = p.split("\t")
        e_fields = e.split("\t")
        for col, (pc, ec) in enumerate(zip(p_fields, e_fields), start=1):
            if pc != ec:
                pytest.fail(f"line {i}, field {col}: produced {pc!r}, expected {ec!r}")
        pytest.fail(
            f"line {i} differs in field count: "
            f"produced {len(p_fields)}, expected {len(e_fields)}"
        )
    assert len(p_lines) == len(e_lines), (
        f"produced {len(p_lines)} lines, expected {len(e_lines)}"
    )


@pytest.mark.parametrize("basename", BASENAMES)
def test_matches_expected_output(basename, inputs, expected):
    produced = render(str(inputs / (basename + ".txt")))
    with open(str(expected / (basename + ".tsv")), "r", newline="") as f:
        assert_same_text(produced, f.read())


def test_missing_values_survive_as_none_in_rows(inputs):
    """The interchange format keeps missing (None) distinct from empty ("")."""
    _, rows = read_text_file(str(inputs / "ANT_Practice_mouse_play-1-1.txt"))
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
