"""Checks on the parts of the binary format that are understood so far."""

import os

import pytest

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


def test_reading_trial_data_is_not_implemented_yet():
    path = os.path.join(SAMPLES, BINARIES[0])
    with pytest.raises(NotImplementedError):
        read_edat_file(path)
