"""Damaged files: what is refused without --force, and what --force keeps.

Each damaged file is made from a good sample at test time, so nothing broken
has to be committed and the damage is spelled out next to the assertions.
"""

import logging
import shutil

import olefile
import pytest

from eprime_read import DamagedFileError, EdatFile, read
from eprime_read.cli import main

TEXT = "PainPracticeRegression-13-1.txt"
BINARY = "ASRT_play-8000-2.edat2"


def _cut_text(source, dest, *, mid_frame):
    """Truncate a text log halfway, inside a frame or just after one ends."""
    raw = source.read_bytes()
    end_marker = b"*** LogFrame End ***"
    after = raw.index(end_marker, len(raw) // 2) + len(end_marker)
    if mid_frame:
        # Into the next frame, past its start but before its end.
        start = raw.index(b"*** LogFrame Start ***", after)
        cut = raw.index(b"\n", start) + 1
    else:
        cut = raw.index(b"\n", after) + 1
    dest.write_bytes(raw[:cut])
    return dest


def _scramble_stream(source, dest, stream, keep):
    """Copy an .edat and overwrite all but the first `keep` bytes of a stream."""
    shutil.copy(source, dest)
    ole = olefile.OleFileIO(str(dest), write_mode=True)
    data = ole.openstream(stream).read()
    ole.write_stream(stream, data[:keep] + b"\xee" * (len(data) - keep))
    ole.close()
    return dest


# -- text logs ---------------------------------------------------------------


def test_text_cut_mid_frame_keeps_closed_frames_with_force(inputs, tmp_path, caplog):
    damaged = _cut_text(inputs / TEXT, tmp_path / "cut.txt", mid_frame=True)
    with pytest.raises(DamagedFileError, match="never closed"):
        read(damaged)

    _, good_rows = read(inputs / TEXT)
    with caplog.at_level(logging.WARNING, logger="eprime_read"):
        _, rows = read(damaged, force=True)
    assert 0 < len(rows) < len(good_rows)
    assert "keeping the" in caplog.text


def test_text_cut_between_frames_is_not_silent(inputs, tmp_path, caplog):
    damaged = _cut_text(inputs / TEXT, tmp_path / "cut.txt", mid_frame=False)
    with pytest.raises(DamagedFileError, match="session frame"):
        read(damaged)

    with caplog.at_level(logging.WARNING, logger="eprime_read"):
        _, rows = read(damaged, force=True)
    assert rows
    assert "session frame" in caplog.text


def test_complete_samples_pass_the_session_check(inputs):
    for path in sorted(inputs.glob("*.txt")):
        read(path)


# -- binary files ------------------------------------------------------------


def test_binary_with_damaged_records_keeps_what_decoded(inputs, tmp_path, caplog):
    good = inputs / BINARY
    with olefile.OleFileIO(str(good)) as ole:
        size = ole.get_size("1/stream_data")
    damaged = _scramble_stream(good, tmp_path / "d.edat2", "1/stream_data", size // 2)
    with pytest.raises(DamagedFileError):
        read(damaged)

    _, good_rows = read(good)
    with caplog.at_level(logging.WARNING, logger="eprime_read"):
        _, rows = read(damaged, force=True)
    assert 0 < len(rows) < len(good_rows)
    # Rows that decoded are the same rows, parents and counters included.
    assert rows == good_rows[: len(rows)]
    assert "keeping the" in caplog.text


def test_binary_with_damaged_metadata_raises_even_with_force(inputs, tmp_path):
    damaged = _scramble_stream(
        inputs / BINARY, tmp_path / "d.edat2", "stream_levels", 0
    )
    with pytest.raises(DamagedFileError):
        read(damaged, force=True)


def test_edat_file_is_closed_when_metadata_fails(inputs, tmp_path, monkeypatch):
    damaged = _scramble_stream(
        inputs / BINARY, tmp_path / "d.edat2", "stream_levels", 0
    )
    closed = []
    real_close = olefile.OleFileIO.close

    def spy(self, *args, **kwargs):
        closed.append(self)
        return real_close(self, *args, **kwargs)

    monkeypatch.setattr(olefile.OleFileIO, "close", spy)
    with pytest.raises(DamagedFileError):
        EdatFile(damaged)
    assert closed


# -- the CLI -----------------------------------------------------------------


def test_cli_suggests_force_only_when_not_given(inputs, tmp_path, capsys):
    damaged = _cut_text(inputs / TEXT, tmp_path / "cut.txt", mid_frame=False)
    assert main(["convert", str(damaged)]) == 1
    assert "--force" in capsys.readouterr().err

    assert main(["convert", "-f", str(damaged)]) == 0
    err = capsys.readouterr().err
    assert "--force" not in err
    assert f"{damaged}: WARNING:" in err


def test_quiet_hides_force_warnings(inputs, tmp_path, capsys):
    damaged = _cut_text(inputs / TEXT, tmp_path / "cut.txt", mid_frame=False)
    assert main(["convert", "-f", "-q", str(damaged)]) == 0
    assert capsys.readouterr().err == ""
