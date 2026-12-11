"""Command-line behavior that the library-level tests cannot reach."""

import csv
import io
import subprocess
import sys

import pytest

from eprime_read.cli import main, read_column_file, resolve_delimiter, write_delimited

# Big enough that the writer is still going when the reader hangs up: anything
# that fits in the pipe buffer would finish before the close is noticed.
BIG = "ASRT_play-8000-2.txt"

BINARY = "PainPracticeRegression-13-1.edat"


def run_cli(args, read_bytes=64):
    """Start the CLI, read a little of its output, then close the pipe."""
    proc = subprocess.Popen(
        [sys.executable, "-m", "eprime_read.cli", *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    stdout = proc.stdout
    assert stdout is not None  # Popen types this Optional; we asked for a pipe.
    stdout.read(read_bytes)
    stdout.close()
    # Not communicate(): on Windows it starts a thread to drain stdout, which
    # is already closed, and that thread dies with "read of closed file".
    stderr = proc.stderr
    assert stderr is not None
    with stderr:
        err = stderr.read()
    proc.wait()
    return err.decode("utf-8", "replace")


def read_raw(path):
    with path.open(newline="", encoding="utf-8") as f:
        return f.read()


def parse(path, delimiter="\t"):
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.reader(f, delimiter=delimiter))


# -- convert ---------------------------------------------------------------


def test_closed_stdout_pipe_is_quiet(inputs):
    """`eprime-read convert big.txt | head` should not print a traceback."""
    assert run_cli(["convert", str(inputs / BIG)]) == ""


def test_writes_to_outfile(tmp_path, inputs, expected):
    out = tmp_path / "out.tsv"
    assert main(["convert", str(inputs / BIG), "-o", str(out)]) == 0
    assert read_raw(out) == read_raw(expected / "ASRT_play-8000-2.tsv")


def test_unreadable_file_reports_and_exits_nonzero(tmp_path, capsys):
    bad = tmp_path / "not-eprime.txt"
    bad.write_text("this is not an E-Prime log\n")
    assert main(["convert", str(bad)]) == 1
    assert str(bad) in capsys.readouterr().err


def test_column_file_sets_output_order(tmp_path, inputs):
    columns = tmp_path / "columns.tsv"
    columns.write_text("Session\tSubject\tExperimentName\n")
    out = tmp_path / "out.tsv"
    assert main(["convert", str(inputs / BIG), "-c", str(columns), "-o", str(out)]) == 0
    assert parse(out)[0][:3] == ["Session", "Subject", "ExperimentName"]


def test_several_files_merge_into_one_table(tmp_path, inputs):
    """Columns are unioned in first-seen order, rows concatenated."""
    names = ["SRT-implicit learning_sequence_A-1-1", "ANT_Practice_mouse_play-1-1"]
    paths = [inputs / (name + ".txt") for name in names]

    merged_file = tmp_path / "merged.tsv"
    assert main(["convert", *[str(p) for p in paths], "-o", str(merged_file)]) == 0
    merged = parse(merged_file)

    separate = [
        parse(tmp_path / f"{i}.tsv")
        for i, path in enumerate(paths)
        if main(["convert", str(path), "-o", str(tmp_path / f"{i}.tsv")]) == 0
    ]
    assert len(separate) == len(paths)

    assert len(merged) - 1 == sum(len(rows) - 1 for rows in separate)
    for rows in separate:
        assert set(rows[0]) <= set(merged[0])
    # The first file's columns come first, in its own order.
    assert merged[0][: len(separate[0][0])] == separate[0][0]


# -- delimiters ------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "separator"),
    [
        ("tab", "\t"),
        ("comma", ","),
        ("semicolon", ";"),
        ("pipe", "|"),
        ("space", " "),
        ("\\t", "\t"),
        (";", ";"),
        ("~", "~"),
    ],
)
def test_delimiter_names_and_escapes(text, separator):
    assert resolve_delimiter(text) == separator


@pytest.mark.parametrize("bad", ["ABC", "", '"', "\n"])
def test_unusable_delimiter_is_rejected(bad, inputs):
    with pytest.raises(SystemExit) as exit_info:
        main(["convert", str(inputs / BIG), "-d", bad])
    assert exit_info.value.code != 0


def test_delimiter_changes_the_separator_but_not_the_data(tmp_path, inputs):
    """A comma-separated run carries exactly what a tab-separated one does."""
    tsv, csv_out = tmp_path / "out.tsv", tmp_path / "out.csv"
    source = str(inputs / BINARY)
    assert main(["convert", source, "-o", str(tsv)]) == 0
    assert main(["convert", source, "-o", str(csv_out), "-d", "comma"]) == 0

    assert parse(tsv, "\t") == parse(csv_out, ",")
    assert "\t" not in read_raw(csv_out)


def test_delimiter_inside_a_value_is_quoted(tmp_path, inputs):
    """bgColor is "135,206,250", which must not become three fields."""
    out = tmp_path / "out.csv"
    assert main(["convert", str(inputs / BINARY), "-o", str(out), "-d", ","]) == 0
    rows = parse(out, ",")
    assert "135,206,250" in rows[1]


def test_no_header_omits_the_column_row(tmp_path, inputs):
    with_header, without = tmp_path / "a.tsv", tmp_path / "b.tsv"
    source = str(inputs / BINARY)
    assert main(["convert", source, "-o", str(with_header)]) == 0
    assert main(["convert", source, "-o", str(without), "--no-header"]) == 0
    assert parse(without) == parse(with_header)[1:]


# -- the writer ------------------------------------------------------------


def render_row(values, columns=None, **kwargs):
    columns = columns or list(values)
    out = io.StringIO()
    write_delimited(out, columns, [values], header=False, **kwargs)
    return out.getvalue()


def test_missing_and_empty_are_both_blank():
    assert render_row({"a": None, "b": "", "c": "x"}) == "\t\tx\n"


@pytest.mark.parametrize(
    ("value", "field"),
    [
        ("plain", "plain"),
        ("has\ttab", '"has\ttab"'),
        ('has"quote', '"has""quote"'),
        ("has\nnewline", '"has\nnewline"'),
        (3, "3"),
    ],
)
def test_field_quoting(value, field):
    assert render_row({"a": value}) == field + "\n"


def test_only_the_chosen_delimiter_forces_quoting():
    """A tab is just a character once commas separate the fields."""
    assert render_row({"a": "has\ttab"}, delimiter=",") == "has\ttab\n"
    assert render_row({"a": "has,comma"}, delimiter=",") == '"has,comma"\n'


def test_column_file_is_read_with_the_output_delimiter(tmp_path):
    """So that keeping the header line of an earlier run works either way."""
    path = tmp_path / "columns.csv"
    path.write_text('Session,"Odd,Name",Subject\n')
    assert read_column_file(path, ",") == ["Session", "Odd,Name", "Subject"]


def test_empty_column_file_yields_no_columns(tmp_path):
    path = tmp_path / "columns.tsv"
    path.write_text("")
    assert read_column_file(path) == []


# -- dump ------------------------------------------------------------------


def test_dump_lists_streams_and_decodes_them(inputs, capsys):
    assert main(["dump", str(inputs / BINARY)]) == 0
    out = capsys.readouterr().out
    for stream in (
        "stream_levels",
        "stream_index",
        "stream_variables",
        "1/stream_data",
    ):
        assert f"=== {stream}" in out
    # Every stream with a probe should decode cleanly on an undamaged file.
    assert "!! stopped at offset" not in out


def test_dump_shows_hex_for_streams_without_a_probe(inputs, capsys):
    assert main(["dump", str(inputs / BINARY)]) == 0
    out = capsys.readouterr().out
    assert "no probe for this stream" in out
    assert "PST Data File" in out  # the ASCII column of stream_version's hex


def test_dump_can_select_one_stream(inputs, capsys):
    assert main(["dump", str(inputs / BINARY), "-s", "stream_levels"]) == 0
    out = capsys.readouterr().out
    assert "=== stream_levels" in out
    assert "=== stream_index" not in out


def test_dump_reports_an_unknown_stream(inputs, capsys):
    assert main(["dump", str(inputs / BINARY), "-s", "nope"]) == 1
    captured = capsys.readouterr()
    assert "no stream named" in captured.err
    assert "stream_levels" in captured.err  # tells you what there is instead
    assert captured.out == ""  # nothing printed before the error


def test_dump_rejects_a_file_that_is_not_ole2(tmp_path, capsys):
    bad = tmp_path / "not-eprime.edat"
    bad.write_text("this is not an E-Prime data file\n")
    assert main(["dump", str(bad)]) == 1
    assert "OLE2" in capsys.readouterr().err


def test_dump_limit_caps_what_is_printed(inputs, capsys):
    assert (
        main(["dump", str(inputs / BINARY), "-s", "stream_variables", "-n", "3"]) == 0
    )
    capped = capsys.readouterr().out
    assert "more (raise --limit to see them)" in capped

    assert (
        main(["dump", str(inputs / BINARY), "-s", "stream_variables", "-n", "0"]) == 0
    )
    full = capsys.readouterr().out
    assert "raise --limit" not in full
    assert len(full) > len(capped)


def test_dump_reports_the_offset_where_a_stream_desyncs(tmp_path, inputs, capsys):
    """The whole point of the command: say where it stopped making sense."""
    import olefile

    broken = tmp_path / "broken.edat"
    broken.write_bytes((inputs / BINARY).read_bytes())
    ole = olefile.OleFileIO(str(broken), write_mode=True)
    data = bytearray(ole.openstream("stream_variables").read())
    data[0:2] = b"\xff\xff"  # claim 65535 descriptors; the stream holds 122
    ole.write_stream("stream_variables", bytes(data))
    ole.close()

    assert main(["dump", str(broken), "-s", "stream_variables", "-n", "3"]) == 0
    out = capsys.readouterr().out
    assert "!! stopped at offset" in out
    assert "context around offset" in out


# -- invocation ------------------------------------------------------------


def test_no_arguments_prints_help(capsys):
    assert main([]) == 0
    out = capsys.readouterr().out
    assert "convert" in out
    assert "dump" in out


@pytest.mark.parametrize("args", [["--nonsense"], ["convert"], ["nope"]])
def test_bad_invocation_exits_nonzero(args):
    with pytest.raises(SystemExit) as exit_info:
        main(args)
    assert exit_info.value.code != 0


def test_missing_file_reports_and_exits_nonzero(tmp_path, capsys):
    missing = tmp_path / "missing.txt"
    assert main(["convert", str(missing)]) == 1
    err = capsys.readouterr().err
    assert str(missing) in err
    assert "Traceback" not in err


# -- standard input and output -----------------------------------------------


def _run_with_stdin(args, data):
    return subprocess.run(
        [sys.executable, "-m", "eprime_read.cli", *args],
        input=data,
        capture_output=True,
        check=False,
    )


@pytest.mark.parametrize("name", [BIG, BINARY, "PainPracticeRegression-13-1.txt"])
def test_dash_reads_standard_input(inputs, tmp_path, name):
    from_file = tmp_path / "from_file.tsv"
    assert main(["convert", str(inputs / name), "-o", str(from_file)]) == 0
    result = _run_with_stdin(["convert", "-"], (inputs / name).read_bytes())
    assert result.returncode == 0, result.stderr
    assert result.stdout == from_file.read_bytes()


def test_dash_output_is_standard_output(inputs, capsys):
    assert main(["convert", str(inputs / BINARY), "-o", "-"]) == 0
    assert capsys.readouterr().out.startswith("ExperimentName")


def test_standard_input_can_only_be_read_once(capsys):
    assert main(["convert", "-", "-"]) == 1
    assert "only be read once" in capsys.readouterr().err


def test_dump_reads_standard_input(inputs):
    result = _run_with_stdin(["dump", "-"], (inputs / BINARY).read_bytes())
    assert result.returncode == 0, result.stderr
    assert result.stdout.startswith(b"<stdin>: OLE2 compound document")


# -- protecting inputs ---------------------------------------------------------


def test_output_may_not_overwrite_an_input(inputs, tmp_path, capsys):
    victim = tmp_path / "session.txt"
    victim.write_bytes((inputs / "PainPracticeRegression-13-1.txt").read_bytes())
    before = victim.read_bytes()
    assert main(["convert", str(victim), "-o", str(victim)]) == 1
    assert "refusing to overwrite" in capsys.readouterr().err
    assert victim.read_bytes() == before


# -- help ----------------------------------------------------------------------


def test_help_has_examples_and_exit_status(capsys):
    main(["convert", "--help"])
    out = capsys.readouterr().out
    assert "eprime-read convert -o all.tsv" in out
    assert "Exit status" in out
    assert "[default: False]" not in out
