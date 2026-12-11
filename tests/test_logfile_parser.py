"""Parser edge cases: a fresh parser, and log files that are not well formed.

The samples in tests/data cover the happy path. These pin down what happens
around it, where the parser used to carry None sentinels that only surfaced as
a TypeError several calls later.
"""

import pytest

from eprime_read.frames import Frame
from eprime_read.logfile import DamagedFileError, LogfileParser

HEADER = (
    "*** Header Start ***\n"
    "LevelName: Session\n"
    "LevelName: Block\n"
    "LevelName: Trial\n"
    "*** Header End ***\n"
)

# E-Prime writes children before their parents, so the deepest frame comes
# first and only it is a leaf.
WELL_FORMED = HEADER + (
    "\tLevel: 3\n\t*** LogFrame Start ***\n\tStim: cat\n\tRT: 421\n"
    "\t*** LogFrame End ***\n"
    "\tLevel: 2\n\t*** LogFrame Start ***\n\tBlockName: b1\n\t*** LogFrame End ***\n"
    "\tLevel: 1\n\t*** LogFrame Start ***\n\tSubject: 1\n\t*** LogFrame End ***\n"
)

UNCLOSED = HEADER + "\tLevel: 3\n\t*** LogFrame Start ***\n\tStim: cat\n"


def test_frame_starts_at_level_zero():
    """0 is "no LogLevel seen yet"; real levels start at 1."""
    assert Frame().level == 0


def test_unparsed_parser_has_no_frames():
    parser = LogfileParser("")
    assert parser.frames == []
    assert parser.leaf_frames() == []


def test_well_formed_file_rows():
    """One row per leaf frame, with parent values inherited down the tree."""
    columns, rows = LogfileParser(WELL_FORMED).to_rows()
    assert "Stim" in columns
    assert len(rows) == 1
    assert rows[0]["Stim"] == "cat"
    assert rows[0]["BlockName"] == "b1"
    assert rows[0]["Subject"] == "1"


def test_unclosed_frame_is_an_error():
    with pytest.raises(DamagedFileError):
        LogfileParser(UNCLOSED).to_rows()


def test_force_reports_what_it_managed_to_read():
    columns, rows = LogfileParser(UNCLOSED, force=True).to_rows()
    assert rows == []
    assert columns  # Columns discovered before the failure are still reported.


def test_valueless_header_line_leaves_the_level_unnamed():
    """A LevelName line with no value should not name a level None."""
    parser = LogfileParser("*** Header Start ***\nLevelName\n*** Header End ***\n")
    parser._read_levels()
    assert parser.levels == ["", ""]


def test_valueless_level_line_does_not_crash_the_split():
    """A bare "Level" used to reach int(None); it should be a reportable error."""
    text = "*** Header Start ***\nLevelName: Session\n*** Header End ***\n"
    text += "\tLevel\n\t*** LogFrame Start ***\n\tStim: cat\n\t*** LogFrame End ***\n"
    with pytest.raises(DamagedFileError, match="level 0"):
        LogfileParser(text).to_rows()


def test_non_numeric_level_is_a_damaged_file():
    text = "*** Header Start ***\nLevelName: Session\n*** Header End ***\n"
    text += "\tLevel: x\n\t*** LogFrame Start ***\n\t*** LogFrame End ***\n"
    with pytest.raises(DamagedFileError, match="line 4"):
        LogfileParser(text).to_rows()
    assert LogfileParser(text, force=True).to_rows() == ([], [])
