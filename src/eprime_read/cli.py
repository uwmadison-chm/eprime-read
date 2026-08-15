"""Command-line conversion of E-Prime files to tab-delimited output."""

import argparse
import os
import signal
import sys

from .reader import read
from .tabwriter import write_tabfile

# What a shell reports when a process dies of SIGPIPE. Windows has no SIGPIPE,
# but it can still break a pipe, so fall back to the usual number.
EPIPE_EXIT = 128 + int(getattr(signal, "SIGPIPE", 13))


def build_parser():
    parser = argparse.ArgumentParser(
        prog="eprime2tab",
        description="Convert E-Prime log (.txt) and data (.edat/.edat2/.edat3) "
        "files to tab-delimited output.",
    )
    parser.add_argument("files", nargs="+", metavar="INPUT_FILE")
    parser.add_argument(
        "-o", "--outfile", help="File to write. Defaults to standard output."
    )
    parser.add_argument(
        "-c",
        "--columns",
        dest="column_file",
        help="A tab-separated file whose first line gives the output column order.",
    )
    parser.add_argument(
        "-f",
        "--force",
        action="store_true",
        help="Keep processing even when a file appears damaged.",
    )
    return parser


def write_to_stdout(columns, rows):
    """Write to stdout, exiting quietly if the reader hangs up.

    `eprime2tab big.edat | head` closes the pipe long before we are done
    writing. Output is buffered, so the resulting EPIPE can surface either
    mid-write or on the final flush; both are inside the try. Repointing
    stdout at the null device stops the interpreter from retrying the flush
    on the way out and printing "Exception ignored" to stderr.
    """
    try:
        write_tabfile(sys.stdout, columns, rows)
        sys.stdout.flush()
    except BrokenPipeError:
        try:
            os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        except (AttributeError, OSError, ValueError):
            pass  # Not a real file descriptor; nothing left to silence.
        return EPIPE_EXIT
    return 0


def main(argv=None):
    args = build_parser().parse_args(argv)

    columns = None
    if args.column_file:
        with open(args.column_file, "r") as f:
            columns = f.readline().strip("\r\n").split("\t")

    merged_columns = list(columns) if columns else []
    seen = set(merged_columns)
    all_rows = []
    for path in args.files:
        try:
            file_columns, rows = read(path, columns=columns, force=args.force)
        # A damaged file can fail in any number of ways down in the decoders.
        # This is the CLI boundary, so turn all of them into one line of advice
        # rather than a traceback.
        except Exception as e:  # noqa: BLE001
            sys.stderr.write(f"{path}: {e}\n")
            sys.stderr.write("Use --force to try processing anyhow\n")
            return 1
        for col in file_columns:
            if col not in seen:
                seen.add(col)
                merged_columns.append(col)
        all_rows.extend(rows)

    if args.outfile:
        with open(args.outfile, "w", newline="") as out:
            write_tabfile(out, merged_columns, all_rows)
        return 0
    return write_to_stdout(merged_columns, all_rows)


if __name__ == "__main__":
    sys.exit(main())
