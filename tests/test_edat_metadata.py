"""Checks on the parts of the binary format that are understood so far."""

import os

import pytest

from eprime_read import read_text_file
from eprime_read.edat import EdatFile, read_edat_file

HERE = os.path.dirname(os.path.abspath(__file__))
SAMPLES = os.path.join(os.path.dirname(HERE), "sample_files")

BINARIES = sorted(
    f for f in os.listdir(SAMPLES) if os.path.splitext(f)[1] in (".edat", ".edat2", ".edat3")
)

EXPECTED_STREAMS = {
    "stream_version",
    "stream_interface",
    "stream_levels",
    "stream_index",
    "stream_variables",
    "stream_recordformat",
    "stream_annotations",
    "1/stream_data",
    "1/stream_annotations",
}


@pytest.fixture(params=BINARIES)
def edat(request):
    with EdatFile(os.path.join(SAMPLES, request.param)) as f:
        yield f


def test_has_expected_streams(edat):
    assert EXPECTED_STREAMS.issubset(set(edat.stream_names()))


def test_levels_decode(edat):
    assert edat.levels
    for level in edat.levels:
        assert level.name
        assert level.number >= 2  # Session is level 1 and lives outside this stream.


def test_index_decodes_one_session(edat):
    assert len(edat.sessions) == 1
    session = edat.sessions[0]
    assert session.experiment
    assert len(session.guid) == 16


def test_index_matches_filename(edat):
    """Sample files are named Experiment-Subject-Session, so they should agree."""
    stem = os.path.splitext(os.path.basename(edat.path))[0]
    experiment, subject, session = stem.rsplit("-", 2)
    assert edat.sessions[0].experiment == experiment
    assert edat.sessions[0].subject == int(subject)
    assert edat.sessions[0].session == int(session)


def test_variables_decode_completely(edat):
    """A wrong descriptor size would desync and leave trailing bytes."""
    assert edat.variables
    assert all(v.name for v in edat.variables)
    assert any(v.name == "RandomSeed" for v in edat.variables)


# stroop_scanner-1-1.edat2 and stroop_scanner-1-1.txt are not the same run.
# The binary's session timestamp is 2014-09-10 13:08:44 and it holds a full
# session; the text export is from 2016-08-17 11:33:19 and contains only three
# log frames. They share an experiment name and subject/session numbering, which
# is why the basenames collide.
MISPAIRED = {"stroop_scanner-1-1"}


def test_variable_names_appear_in_text_export(edat):
    """Variable names should line up with the columns of the paired .txt file."""
    stem = os.path.splitext(os.path.basename(edat.path))[0]
    if stem in MISPAIRED:
        pytest.skip("%s: binary and text export are different sessions" % stem)
    with open(os.path.join(SAMPLES, stem + ".txt"), "rb") as f:
        raw = f.read()
    text = raw[2:].decode("utf-16-le") if raw.startswith(b"\xff\xfe") else raw.decode("cp1252")
    missing = [v.name for v in edat.variables if v.name not in text]
    assert missing == []


def test_level_names_match_text_export(edat):
    stem = os.path.splitext(os.path.basename(edat.path))[0]
    with open(os.path.join(SAMPLES, stem + ".txt"), "rb") as f:
        raw = f.read()
    text = raw[2:].decode("utf-16-le") if raw.startswith(b"\xff\xfe") else raw.decode("cp1252")
    declared = [
        line.strip().split(": ", 1)[1]
        for line in text.split("\n")
        if line.strip().startswith("LevelName: ")
    ]
    names = edat.level_names()
    # The text export pads out to LogLevel10; compare only what the binary names.
    assert names[1:] == declared[: len(names) - 1]


def test_a_level_may_have_several_formats():
    """Levels are not one-to-one with formats, so records cite a selector.

    The SRT experiments declare 13 different formats at level 2.
    """
    path = os.path.join(SAMPLES, "SRT-implicit learning_sequence_A-1-1.edat3")
    with EdatFile(path) as f:
        at_level_2 = [fmt for fmt in f.formats.values() if fmt.level == 2]
    assert len(at_level_2) > 1
    assert len({tuple(fmt.fields) for fmt in at_level_2}) > 1


def test_record_formats_cover_every_level(edat):
    levels = {fmt.level for fmt in edat.formats.values()}
    assert levels == {lv.number for lv in edat.levels} | {1}


def test_record_tree_is_consistent(edat):
    root = edat.records()
    assert root.level == 1
    records = list(root.walk())
    assert records
    for record in records:
        fmt = edat.formats[record.selector]
        assert record.level == fmt.level
        assert set(record.values) == set(fmt.fields)
    # Children always sit one or more levels deeper than their parent.
    for record in records:
        for child in record.children:
            assert child.level > record.level


@pytest.mark.parametrize("basename", [os.path.splitext(b)[0] for b in BINARIES])
def test_binary_matches_text_export(basename):
    """The binary and its .txt partner should carry the same data."""
    if basename in MISPAIRED:
        pytest.skip("%s: binary and text export are different sessions" % basename)
    binary = next(
        os.path.join(SAMPLES, b) for b in BINARIES if b.startswith(basename + ".")
    )
    binary_columns, binary_rows = read_edat_file(binary)
    text_columns, text_rows = read_text_file(os.path.join(SAMPLES, basename + ".txt"))

    assert set(binary_columns) == set(text_columns)
    assert len(binary_rows) == len(text_rows)
    for i, (b, t) in enumerate(zip(binary_rows, text_rows)):
        for column in text_columns:
            assert b.get(column) == t.get(column), "row %d, column %s" % (i, column)


@pytest.mark.parametrize("basename", [os.path.splitext(b)[0] for b in BINARIES])
def test_column_order_matches_text_apart_from_reinserted_fields(basename):
    """Order agrees once the fields E-Prime stores outside the records are set aside.

    ExperimentName, Subject and Session live in stream_index rather than in the
    record data. The text export puts them wherever E-Prime logged them, which
    varies per experiment, so the binary reader puts them first instead.
    """
    if basename in MISPAIRED:
        pytest.skip("%s: binary and text export are different sessions" % basename)
    binary = next(
        os.path.join(SAMPLES, b) for b in BINARIES if b.startswith(basename + ".")
    )
    reinserted = {"ExperimentName", "Subject", "Session"}
    binary_columns, _ = read_edat_file(binary)
    text_columns, _ = read_text_file(os.path.join(SAMPLES, basename + ".txt"))
    assert [c for c in binary_columns if c not in reinserted] == [
        c for c in text_columns if c not in reinserted
    ]
