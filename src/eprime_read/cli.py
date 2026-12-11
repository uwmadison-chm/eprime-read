"""Command-line conversion and inspection of E-Prime files."""

import csv
import errno
import io
import logging
import os
import signal
import sys
from collections.abc import Callable, Iterable, Sequence
from contextlib import suppress
from pathlib import Path
from typing import Annotated, TextIO

from cyclopts import App, Parameter

from . import __version__
from ._typing import Row, StrPath, Table
from .dump import DEFAULT_HEX_BYTES, DEFAULT_LIMIT, dump_file
from .errors import DamagedFileError, EprimeReadError
from .reader import merge_tables, read

# Exit statuses. See EXIT_STATUS_HELP below for what each means to a user.
EXIT_OK = 0
EXIT_FAILED = 1
EXIT_INCOMPLETE = 2
# What a shell reports when a process dies of SIGPIPE. Windows has no SIGPIPE,
# but it can still break a pipe, so fall back to the usual number.
EPIPE_EXIT = 128 + int(getattr(signal, "SIGPIPE", 13))

# Spelled "-" on the command line: standard input as a file, standard output as
# an --output.
STDIO = "-"

logger = logging.getLogger(__name__)

# Names for the separators that are painful to type at a shell prompt. A tab is
# the worst of them: most shells swallow it or complete on it.
DELIMITER_NAMES = {
    "tab": "\t",
    "comma": ",",
    "semicolon": ";",
    "pipe": "|",
    "space": " ",
}

# What a shell leaves behind when someone quotes an escape instead of typing
# the character, as in `-d '\t'`.
DELIMITER_ESCAPES = {"\\t": "\t", "\\0": "\0"}

# csv quotes fields containing these, so they cannot also separate them.
UNUSABLE_DELIMITERS = '"\r\n'

app = App(
    name="eprime-read",
    help="Read E-Prime log (.txt) and data (.edat/.edat2/.edat3) files.",
    version=__version__,
    # Hand the return value back to main() instead of calling sys.exit here, so
    # the subcommands stay ordinary functions that tests can call directly.
    result_action="return_value",
)


def resolve_delimiter(text: str) -> str:
    """Turn a --delimiter value into the single character csv should use."""
    if text in DELIMITER_NAMES:
        return DELIMITER_NAMES[text]
    return DELIMITER_ESCAPES.get(text, text)


def _validate_delimiter(type_: object, value: str) -> None:
    """Reject delimiters at parse time, where cyclopts can format the error."""
    separator = resolve_delimiter(value)
    if len(separator) != 1:
        raise ValueError(
            f"expected a single character or one of: {', '.join(DELIMITER_NAMES)}"
        )
    if separator in UNUSABLE_DELIMITERS:
        raise ValueError("a quote or line break cannot separate fields")


Delimiter = Annotated[
    str,
    Parameter(name=["-d", "--delimiter"], validator=_validate_delimiter),
]

# Flags only: there is no --no-verbose to speak of.
# Flags default to off, which needs no "[default: False]" in the help.
Verbose = Annotated[
    bool, Parameter(name=["-v", "--verbose"], negative="", show_default=False)
]
Quiet = Annotated[
    bool, Parameter(name=["-q", "--quiet"], negative="", show_default=False)
]

# Input files, which may be "-" for standard input.
InputFile = Annotated[Path, Parameter(allow_leading_hyphen=True)]
InputFiles = Annotated[list[Path], Parameter(allow_leading_hyphen=True)]


class _CurrentFile(logging.Filter):
    """Prefix each log line with the file being read, as errors already are."""

    def __init__(self) -> None:
        super().__init__()
        self.path: Path | str | None = None

    def filter(self, record: logging.LogRecord) -> bool:
        record.source = str(self.path) if self.path is not None else app.name
        return True


class _Formatter(logging.Formatter):
    """Lines like "session.txt: warning: ...", the way compilers report."""

    def format(self, record: logging.LogRecord) -> str:
        level = record.levelname.lower()
        source = getattr(record, "source", app.name)
        return f"{source}: {level}: {record.getMessage()}"


_current_file = _CurrentFile()
_handler: logging.Handler | None = None


def _configure_logging(verbose: bool, quiet: bool) -> None:
    """Send the library's log records to stderr, at the level asked for.

    Only the eprime_read logger is touched, never the root logger. Each call
    replaces the handler the previous one installed, so calling main() more
    than once (as the tests do) does not print every line twice.
    """
    global _handler
    logger = logging.getLogger("eprime_read")
    if _handler is not None:
        logger.removeHandler(_handler)
    _handler = logging.StreamHandler(sys.stderr)
    _handler.addFilter(_current_file)
    _handler.setFormatter(_Formatter())
    if verbose:
        _handler.setLevel(logging.DEBUG)
    elif quiet:
        _handler.setLevel(logging.ERROR)
    else:
        _handler.setLevel(logging.WARNING)
    # The logger's own level only needs lowering for --verbose; otherwise leave
    # it unset so whoever embeds us keeps control of it.
    logger.setLevel(logging.DEBUG if verbose else logging.NOTSET)
    logger.addHandler(_handler)
    _current_file.path = None


def write_delimited(
    stream: TextIO,
    columns: Sequence[str],
    rows: Iterable[Row],
    delimiter: str = "\t",
    header: bool = True,
) -> None:
    """Write columns/rows (a list of dicts) as a delimited file.

    Quoting follows csv's QUOTE_MINIMAL: a field is quoted only when it holds
    the delimiter, a double quote, or a line break. A missing value and an empty
    one are both written as an empty field; the distinction is not lost, it
    survives in the row dicts as None versus "", where it can be acted on.
    """
    writer = csv.writer(stream, delimiter=delimiter, quotechar='"', lineterminator="\n")
    if header:
        writer.writerow(columns)
    writer.writerows([row.get(column) for column in columns] for row in rows)


def read_column_file(path: StrPath, delimiter: str = "\t") -> list[str]:
    """Read the output column order from the first line of a delimited file.

    Parsed with the same delimiter as the output, so the usual way of building
    one -- keeping the header line of an earlier run -- works whatever separator
    that run used.
    """
    with Path(path).open(newline="", encoding="utf-8-sig") as f:
        for row in csv.reader(f, delimiter=delimiter, quotechar='"'):
            return row
    return []


def write_to_stdout(write: Callable[[TextIO], None]) -> int:
    """Run `write(stdout)`, exiting quietly if the reader hangs up.

    `eprime-read convert big.edat | head` closes the pipe long before we are
    done writing. Output is buffered, so the resulting EPIPE can surface either
    mid-write or on the final flush; both are inside the try. Repointing stdout
    at the null device stops the interpreter from retrying the flush on the way
    out and printing "Exception ignored" to stderr.
    """
    try:
        write(sys.stdout)
        sys.stdout.flush()
    except OSError as e:
        if not _is_closed_pipe(e):
            raise
        # Not a real file descriptor if this fails; nothing left to silence.
        with suppress(AttributeError, OSError, ValueError):
            os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return EPIPE_EXIT
    return 0


def _is_closed_pipe(error: OSError) -> bool:
    """Whether a write failed because the reading end of a pipe went away.

    POSIX says so with EPIPE (BrokenPipeError). Windows reports the same thing
    as EINVAL when the pipe is closed under a buffered write.
    """
    if isinstance(error, BrokenPipeError):
        return True
    return sys.platform == "win32" and error.errno == errno.EINVAL


def _reconfigure_stdout(**options: str) -> None:
    """Apply TextIOWrapper.reconfigure options to stdout, where it has them.

    Under pytest and friends stdout may not be a real text stream, hence the
    guard rather than a bare call.
    """
    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if callable(reconfigure):
        reconfigure(**options)


def _untranslated_stdout() -> None:
    """Write delimited output to stdout as UTF-8, with line endings untouched.

    Windows turns every "\\n" written to a text stream into "\\r\\n", including
    the ones inside a quoted field, which corrupts the value. Its default
    encoding for a pipe or file is also the ANSI code page, which cannot hold
    every character E-Prime logs. Output files are opened the same way.
    """
    _reconfigure_stdout(newline="", encoding="utf-8")


def _is_stdio(path: Path) -> bool:
    return str(path) == STDIO


def _same_file(a: Path, b: Path) -> bool:
    try:
        return a.samefile(b)
    except OSError:
        return False  # Either one does not exist (yet), so they cannot clash.


def _read_input(
    path: Path, column_order: list[str] | None, strict: bool
) -> tuple[Table | None, bool]:
    """Read one input as far as it goes, reporting problems as it does.

    Returns (table, damaged). `table` is None when nothing could be read. A
    damaged file is read again with force=True, which keeps what came before
    the damage and logs a warning saying what was wrong; with `strict` it is
    reported and not read again.
    """
    if _is_stdio(path):
        # Read once, since a pipe cannot be rewound for the second attempt.
        data = sys.stdin.buffer.read()

        def source() -> io.BytesIO | Path:
            return io.BytesIO(data)

    else:

        def source() -> io.BytesIO | Path:
            return path

    # Errors the readers raise on purpose, and files that cannot be opened,
    # become one line each. Anything else is a bug and keeps its traceback.
    try:
        try:
            return read(source(), columns=column_order), False
        except DamagedFileError as e:
            if strict:
                logger.error("%s", e)
                return None, True
        try:
            return read(source(), columns=column_order, force=True), True
        except DamagedFileError as e:
            # Damaged somewhere nothing can be read past, like the metadata.
            logger.error("%s", e)
            return None, True
    except EprimeReadError as e:
        logger.error("%s", e)
    except OSError as e:
        logger.error("%s", e.strerror or e)
    return None, False


@app.command
def convert(
    # Positional-only: these are file arguments, not a --files option.
    files: InputFiles,
    /,
    *,
    output: Annotated[
        Path | None,
        Parameter(name=["-o", "--output"], allow_leading_hyphen=True),
    ] = None,
    columns: Annotated[Path | None, Parameter(name=["-c", "--columns"])] = None,
    delimiter: Delimiter = "tab",
    header: Annotated[bool, Parameter(show_default=False)] = True,
    strict: Annotated[bool, Parameter(negative="", show_default=False)] = False,
    force: Annotated[
        bool, Parameter(name=["-f", "--force"], negative="", show=False)
    ] = False,
    verbose: Verbose = False,
    quiet: Quiet = False,
) -> int:
    """Convert E-Prime files to delimited text.

    Several files are merged into one table: columns are unioned in the order
    they are first seen, and rows are concatenated.

    A damaged file -- a session that crashed partway, say -- is read as far as
    it goes: the rows before the damage are kept, a warning says what was
    wrong, and the exit status is 2. Use --strict to write nothing instead.

    Examples:

        eprime-read convert session.edat2 > session.tsv
        eprime-read convert -o all.tsv data/*.edat3
        eprime-read convert -d comma -c order.csv -o out.csv *.txt
        cat session.txt | eprime-read convert -

    Exit status: 0 when every input was read cleanly; 2 when output was written
    but is incomplete, because an input was damaged or unreadable; 1 when
    nothing was written. 141 means whatever was reading the output stopped.

    Parameters
    ----------
    files
        The .txt, .edat, .edat2 or .edat3 files to read. "-" reads standard
        input.
    output
        File to write. Defaults to standard output, as does "-".
    columns
        A delimited file whose first line gives the output column order.
    delimiter
        Field separator: a single character, or one of tab, comma, semicolon,
        pipe, space.
    header
        Write the column-name row. On by default.
    strict
        Write nothing if any input is damaged or unreadable.
    force
        Deprecated: reading damaged files as far as possible is now the default.
    verbose
        Report what each file contains as it is read.
    quiet
        Report errors only, not warnings about damaged files.
    """
    _configure_logging(verbose, quiet)
    separator = resolve_delimiter(delimiter)

    if force:
        logger.warning(
            "--force is no longer needed and will be removed: damaged files "
            "are always read as far as possible. Use --strict to refuse them."
        )
    if sum(_is_stdio(path) for path in files) > 1:
        logger.error('standard input ("-") can only be read once')
        return EXIT_FAILED
    to_stdout = output is None or _is_stdio(output)
    if output is not None and not to_stdout:
        for path in files:
            if not _is_stdio(path) and _same_file(path, output):
                logger.error("refusing to overwrite input file %s", path)
                return EXIT_FAILED

    column_order = None
    if columns is not None:
        try:
            column_order = read_column_file(columns, separator)
        except OSError as e:
            _current_file.path = columns
            logger.error("%s", e.strerror or e)
            return EXIT_FAILED

    tables: list[Table] = []
    damaged = unreadable = 0
    for path in files:
        _current_file.path = "<stdin>" if _is_stdio(path) else path
        table, was_damaged = _read_input(path, column_order, strict)
        damaged += was_damaged
        if table is None:
            unreadable += not was_damaged
        else:
            tables.append(table)
    _current_file.path = None

    problems = damaged + unreadable
    if strict and problems:
        logger.error(
            "nothing written: %d of %d inputs damaged or unreadable (--strict)",
            problems,
            len(files),
        )
        return EXIT_FAILED
    if not tables:
        logger.error("nothing written: no input could be read")
        return EXIT_FAILED
    merged_columns, all_rows = merge_tables(tables, column_order)

    def write(out: TextIO) -> None:
        write_delimited(out, merged_columns, all_rows, separator, header)

    if to_stdout:
        _untranslated_stdout()
        status = write_to_stdout(write)
        if status != EXIT_OK:
            return status
    else:
        assert output is not None
        try:
            with output.open("w", newline="", encoding="utf-8") as out:
                write(out)
        except OSError as e:
            _current_file.path = output
            logger.error("%s", e.strerror or e)
            return EXIT_FAILED

    if problems:
        logger.warning(
            "output is incomplete: %d of %d inputs damaged, %d unreadable",
            damaged,
            len(files),
            unreadable,
        )
        return EXIT_INCOMPLETE
    return EXIT_OK


@app.command
def dump(
    file: InputFile,
    /,
    *,
    stream: Annotated[str | None, Parameter(name=["-s", "--stream"])] = None,
    limit: Annotated[int, Parameter(name=["-n", "--limit"])] = DEFAULT_LIMIT,
    hex_bytes: int = DEFAULT_HEX_BYTES,
    verbose: Verbose = False,
    quiet: Quiet = False,
) -> int:
    """Dump the internal layout of an E-Prime binary file.

    A debugging aid for files that will not read. Each stream is decoded as far
    as it can be; where that stops, the byte offset and the surrounding bytes
    are printed. Streams nobody has worked out yet are shown as hex.

    Examples:

        eprime-read dump session.edat2 | less
        eprime-read dump -s stream_variables -n 0 broken.edat3

    Exit status: 0 when the listing was printed, even if it shows damage; 1
    when the file could not be opened as an E-Prime binary file at all.

    Parameters
    ----------
    file
        The .edat, .edat2 or .edat3 file to inspect. "-" reads standard input.
    stream
        Show only this stream, e.g. "stream_variables" or "1/stream_data".
    limit
        Items to print per stream before summarizing the rest. 0 shows all.
    hex_bytes
        Bytes to show of a stream that has no decoder. 0 shows all.
    verbose
        Report debugging detail on stderr.
    quiet
        Report errors only.
    """
    _configure_logging(verbose, quiet)
    stdin = _is_stdio(file)
    _current_file.path = "<stdin>" if stdin else file
    source = sys.stdin.buffer.read() if stdin else file
    # Values are printed with repr(), but stream names and E-Prime strings can
    # still hold characters a Windows code page lacks.
    _reconfigure_stdout(errors="backslashreplace")

    def emit(out: TextIO) -> None:
        out.writelines(
            line + "\n"
            for line in dump_file(
                source, stream, limit, hex_bytes, name="<stdin>" if stdin else None
            )
        )

    try:
        return write_to_stdout(emit)
    # Same boundary rule as convert. Damage inside a stream is caught by the
    # probes and reported in the listing; what reaches here is a file that is
    # not OLE2, a --stream that does not exist, or one that cannot be opened.
    # Whatever was printed before the failure stays printed.
    except EprimeReadError as e:
        logger.error("%s", e)
        return EXIT_FAILED
    except OSError as e:
        logger.error("%s", e.strerror or e)
        return EXIT_FAILED


# `eprime-read --install-completion` writes a completion script for the
# current shell (bash, zsh or fish) and sources it from the shell's startup
# file. Run only when asked for, so nothing is installed behind anyone's back.
app.register_install_completion_command()


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point. Returns the exit code rather than raising SystemExit."""
    result = app(argv)
    return result if isinstance(result, int) else 0


if __name__ == "__main__":
    sys.exit(main())
