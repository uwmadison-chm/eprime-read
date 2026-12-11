"""The top-level `read` entry point: dispatch by suffix, sniffing, paths."""

import shutil

import pytest

from eprime_read import UnknownTypeError, read

EDAT = "PainPracticeRegression-13-1.edat"
TEXT = "PainPracticeRegression-13-1.txt"


def test_accepts_pathlike(inputs):
    columns, rows = read(inputs / TEXT)
    assert columns
    assert rows


def test_binary_and_text_agree_on_rows(inputs):
    _, binary_rows = read(inputs / EDAT)
    _, text_rows = read(inputs / TEXT)
    assert len(binary_rows) == len(text_rows)


def test_renamed_edat_is_sniffed(inputs, tmp_path):
    renamed = tmp_path / "session.dat"
    shutil.copy(inputs / EDAT, renamed)
    assert read(renamed) == read(inputs / EDAT)


def test_unknown_suffix_falls_back_to_text(inputs, tmp_path):
    renamed = tmp_path / "session.log"
    shutil.copy(inputs / TEXT, renamed)
    assert read(renamed) == read(inputs / TEXT)


def test_other_files_are_not_eprime(tmp_path):
    other = tmp_path / "notes.csv"
    other.write_text("a,b\n1,2\n")
    with pytest.raises(UnknownTypeError):
        read(other)


def test_errors_share_a_base_class():
    from eprime_read import DamagedFileError, EprimeReadError, MfcError

    assert issubclass(UnknownTypeError, EprimeReadError)
    assert issubclass(DamagedFileError, EprimeReadError)
    assert issubclass(MfcError, DamagedFileError)


def test_edat_suffix_on_a_text_file_is_unknown_type(tmp_path):
    bogus = tmp_path / "bogus.edat"
    bogus.write_text("not OLE2\n")
    with pytest.raises(UnknownTypeError, match="OLE2"):
        read(bogus)
