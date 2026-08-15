"""Command-line behavior that the library-level tests cannot reach."""

import subprocess
import sys

import pytest

from eprime_read.cli import main

# Big enough that the writer is still going when the reader hangs up: anything
# that fits in the pipe buffer would finish before the close is noticed.
BIG = "ASRT_play-8000-2.txt"


def run_cli(args, read_bytes=64):
    """Start the CLI, read a little of its output, then close the pipe."""
    proc = subprocess.Popen(
        [sys.executable, "-m", "eprime_read.cli"] + args,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    stdout = proc.stdout
    assert stdout is not None  # Popen types this Optional; we asked for a pipe.
    stdout.read(read_bytes)
    stdout.close()
    return proc.communicate()[1].decode("utf-8", "replace")


def test_closed_stdout_pipe_is_quiet(inputs):
    """`eprime2tab big.txt | head` should not print a traceback."""
    stderr = run_cli([str(inputs / BIG)])
    assert stderr == ""


def read_raw(path):
    with open(str(path), "r", newline="") as f:
        return f.read()


def test_writes_to_outfile(tmp_path, inputs, expected):
    out = tmp_path / "out.tsv"
    assert main([str(inputs / BIG), "-o", str(out)]) == 0
    assert read_raw(out) == read_raw(expected / "ASRT_play-8000-2.tsv")


def test_unreadable_file_reports_and_exits_nonzero(tmp_path, capsys):
    bad = tmp_path / "not-eprime.txt"
    bad.write_text("this is not an E-Prime log\n")
    assert main([str(bad)]) == 1
    assert str(bad) in capsys.readouterr().err


def test_column_file_sets_output_order(tmp_path, inputs):
    columns = tmp_path / "columns.tsv"
    columns.write_text("Session\tSubject\tExperimentName\n")
    out = tmp_path / "out.tsv"
    assert main([str(inputs / BIG), "-c", str(columns), "-o", str(out)]) == 0
    header = read_raw(out).split("\n", 1)[0].split("\t")
    assert header[:3] == ["Session", "Subject", "ExperimentName"]


@pytest.mark.parametrize("args", [[], ["--nonsense"]])
def test_bad_invocation_exits_nonzero(args):
    with pytest.raises(SystemExit) as exit_info:
        main(args)
    assert exit_info.value.code != 0
