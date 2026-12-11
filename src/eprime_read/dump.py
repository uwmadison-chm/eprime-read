"""Forensic listing of the MFC streams inside an E-Prime binary file.

This is what to reach for when a file will not read. The library readers in
edat.py are strict on purpose: they raise as soon as a stream stops making
sense, because a half-decoded experiment is worse than no experiment. The
probes here do the opposite. They decode one item at a time, print what they
got, and when they lose the thread they say at which byte offset -- which is
the thing you need in order to work out what E-Prime wrote there.

Two consequences of that split are deliberate:

* The probes duplicate the shape of the readers in edat.py rather than calling
  them. A reader that returned partial results on failure would be the wrong
  reader; a probe that raised instead of reporting would be the wrong probe.
* A stream that fails does not stop the ones after it, and neither does a
  stream nobody has written a probe for. Both fall back to a hex dump.

Everything is yielded as lines of text, so the caller decides where output goes
and a huge file can be paged rather than buffered.
"""

import os
from collections.abc import Callable, Iterator
from contextlib import suppress
from pathlib import Path

import olefile

from ._typing import FileSource
from .edat import (
    NOT_OLE,
    STRING_VALUE,
    VARIABLE_BLOCK_SIZE,
    RecordFormat,
    is_ole,
    read_record_formats,
)
from .errors import EprimeReadError, UnknownTypeError
from .mfc import ArchiveReader, MfcError

# Bytes to show for a stream with no probe of its own.
DEFAULT_HEX_BYTES = 128

# Bytes of context to show on each side of the offset where a probe gave up.
DESYNC_WINDOW = 64

# Items each probe prints before it starts summarizing. Decoding always runs to
# the end of the stream regardless -- the limit hides output, it does not stop
# the work, because running off the end is exactly what we are testing for.
DEFAULT_LIMIT = 20

# Field names shown per record format before the rest are counted instead.
FORMAT_FIELD_PREVIEW = 8

# Leading bytes shown of each variable's undecoded descriptor block.
BLOCK_PREVIEW = 16

HEX_COLUMNS = 16
INDENT = "  "

# A probe decodes one stream, yielding a line per finding.
Probe = Callable[[ArchiveReader], Iterator[str]]


class UnknownStreamError(EprimeReadError):
    """Raised when the requested stream is not in the file."""


def _hexdump(
    data: bytes, start: int = 0, length: int | None = None, indent: str = INDENT
) -> Iterator[str]:
    """Yield an offset/hex/ASCII listing, the way every other hex viewer does."""
    end = len(data) if length is None else min(start + length, len(data))
    for offset in range(start, end, HEX_COLUMNS):
        chunk = data[offset : offset + HEX_COLUMNS]
        text = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)
        yield f"{indent}{offset:08x}  {chunk.hex(' '):<{HEX_COLUMNS * 3 - 1}}  {text}"
    if end < len(data):
        yield f"{indent}... {len(data) - end} more bytes"


def _desync_context(data: bytes, offset: int) -> Iterator[str]:
    """Show the bytes on either side of where a probe stopped."""
    start = max(0, offset - DESYNC_WINDOW)
    yield f"{INDENT}context around offset {offset}:"
    yield from _hexdump(data, start, DESYNC_WINDOW * 2, indent=INDENT * 2)


def _run_probe(probe: Probe, reader: ArchiveReader, data: bytes) -> Iterator[str]:
    """Yield a probe's lines, reporting a desync rather than raising.

    Anything the probe raises is caught: a stream that is understood only up to
    byte 900 should still print the first 900 bytes' worth of findings. Leftover
    bytes are reported too, since a descriptor read at the wrong size decodes
    every field without complaint and only shows up as a wrong endpoint.
    """
    try:
        for line in probe(reader):
            yield INDENT + line
    # Any decode error is a finding here, not a crash. Probes deliberately read
    # structures that are still being reverse-engineered.
    except Exception as e:  # noqa: BLE001
        yield f"{INDENT}!! stopped at offset {reader.pos}: {e}"
        yield from _desync_context(data, reader.pos)
        return
    if reader.remaining:
        yield f"{INDENT}!! decoded cleanly but {reader.remaining} bytes are left over"
        yield from _desync_context(data, reader.pos)
    else:
        yield f"{INDENT}ok: {reader.pos} bytes, fully decoded"


def _probe_levels(r: ArchiveReader) -> Iterator[str]:
    count = r.read_u16()
    yield f"declared count: {count}"
    for i in range(count):
        cls = r.read_class()
        name = r.read_string()
        number = r.read_u32()
        unknown = r.read_u32()
        yield f"[{i}] {cls.name:<16} name={name!r} number={number} unknown={unknown}"


def _probe_index(r: ArchiveReader) -> Iterator[str]:
    count = r.read_u16()
    yield f"declared count: {count}"
    for i in range(count):
        cls = r.read_class()
        subject = r.read_u32()
        session = r.read_u32()
        experiment = r.read_string()
        unknown = r.read_u32()
        guid = r.read_bytes(16)
        yield (
            f"[{i}] {cls.name:<16} subject={subject} session={session} "
            f"experiment={experiment!r} unknown={unknown} guid={guid.hex()}"
        )


def _probe_variables(limit: int) -> Probe:
    def probe(r: ArchiveReader) -> Iterator[str]:
        count = r.read_u16()
        yield f"declared count: {count}"
        for i in range(count):
            key = r.read_string()
            cls = r.read_class()
            name = r.read_string()
            block = r.read_bytes(VARIABLE_BLOCK_SIZE)
            if limit and i == limit:
                yield f"... {count - limit} more (raise --limit to see them)"
            if limit and i >= limit:
                continue
            yield (
                f"[{i}] {cls.name:<16} key={key!r} name={name!r} "
                f"block={block[:BLOCK_PREVIEW].hex(' ')}..."
            )

    return probe


def _probe_record_formats(limit: int) -> Probe:
    def probe(r: ArchiveReader) -> Iterator[str]:
        count = r.read_u16()
        yield f"declared count: {count}"
        for i in range(count):
            repeated = r.read_u16()
            cls = r.read_class()
            selector = r.read_u32()
            level = r.read_u32()
            field_count = r.read_u16()
            fields = [r.read_string() for _ in range(field_count)]
            if limit and i == limit:
                yield f"... {count - limit} more (raise --limit to see them)"
            if limit and i >= limit:
                continue
            preview = ", ".join(fields[:FORMAT_FIELD_PREVIEW])
            if len(fields) > FORMAT_FIELD_PREVIEW:
                preview += f", +{len(fields) - FORMAT_FIELD_PREVIEW} more"
            yield (
                f"[{i}] {cls.name:<16} selector={selector} level={level} "
                f"repeated={repeated} {field_count} fields"
            )
            yield f"     {preview}"

    return probe


def _probe_data(formats: dict[int, RecordFormat], limit: int) -> Probe:
    """Walk the record tree in 1/stream_data.

    Needs the record formats: a record says which selector it was written with
    and how many values follow, but the field names live in stream_recordformat.
    """

    def probe(r: ArchiveReader) -> Iterator[str]:
        unknown = r.read_u32()
        subject = r.read_u32()
        experiment = r.read_string()
        unknown2 = r.read_u32()
        started = r.read_f64()
        header_tail = r.read_bytes(28)
        yield f"subject={subject} experiment={experiment!r}"
        yield f"unknown={unknown} unknown2={unknown2} started={started!r} (OLE date)"
        yield f"header tail: {header_tail.hex(' ')}"

        shown = 0

        def records(depth: int) -> Iterator[str]:
            nonlocal shown
            record_id = r.read_u32()
            group_id = r.read_u32()
            selector = r.read_u32()
            count = r.read_u16()
            fmt = formats.get(selector)
            if fmt is None:
                known = ", ".join(str(s) for s in sorted(formats))
                raise MfcError(
                    f"record cites format {selector}, which is not one of: {known}"
                )
            if count != len(fmt.fields):
                raise MfcError(
                    f"record cites format {selector} with {count} fields, "
                    f"but it declares {len(fmt.fields)}"
                )
            for name in fmt.fields:
                r.read_class()
                value_type = r.read_u16()
                value = r.read_string()
                if value_type != STRING_VALUE:
                    # 4 (string) in every sample so far, so anything else is
                    # worth seeing even when the record itself is not printed.
                    yield f"!! {name}: unexpected value type {value_type} ({value!r})"
            if limit and shown == limit:
                yield "... more records not shown (raise --limit to see them)"
            if not limit or shown < limit:
                yield (
                    f"{'  ' * depth}level {fmt.level} id={record_id} "
                    f"group={group_id} selector={selector} ({count} values)"
                )
            shown += 1
            # Zero child lists means a leaf, and no count follows at all.
            for _ in range(r.read_u32()):
                for _ in range(r.read_u16()):
                    r.read_class()
                    yield from records(depth + 1)

        yield from records(0)
        yield f"{shown} records"

    return probe


def _probe_for(name: str, formats: dict[int, RecordFormat], limit: int) -> Probe | None:
    """The probe for a stream, or None if nobody has worked that stream out."""
    if name == "stream_levels":
        return _probe_levels
    if name == "stream_index":
        return _probe_index
    if name == "stream_variables":
        return _probe_variables(limit)
    if name == "stream_recordformat":
        return _probe_record_formats(limit)
    if name.endswith("stream_data") and formats:
        return _probe_data(formats, limit)
    return None


def dump_file(
    source: FileSource,
    stream: str | None = None,
    limit: int = DEFAULT_LIMIT,
    hex_bytes: int = DEFAULT_HEX_BYTES,
    name: str | None = None,
) -> Iterator[str]:
    """Yield a forensic listing of an E-Prime binary file, line by line.

    `source` is a path or the file's bytes. `stream` restricts the listing to
    one stream; `limit` caps how many items each probe prints, and `hex_bytes`
    how much of an undecoded stream is shown. Both take 0 to mean "no limit".
    `name` labels the file in the first line; it defaults to the file name.
    """
    if not isinstance(source, bytes):
        source = os.fspath(source)
        name = name or Path(source).name
    if not is_ole(source):
        raise UnknownTypeError(NOT_OLE)

    ole = olefile.OleFileIO(source)
    try:
        names = ["/".join(entry) for entry in ole.listdir(streams=True)]

        # Checked before the first line goes out, so a mistyped --stream is an
        # error rather than a header followed by silence.
        selected = names if stream is None else [n for n in names if n == stream]
        if not selected:
            raise UnknownStreamError(
                f"no stream named {stream!r}. Available streams: {', '.join(names)}"
            )

        yield f"{name or 'input'}: OLE2 compound document, {len(names)} streams"

        # 1/stream_data cannot be read without these, but a file whose formats
        # are unreadable is exactly the sort this command exists for, so a
        # failure here downgrades that one stream to a hex dump instead of
        # abandoning the listing.
        formats: dict[int, RecordFormat] = {}
        with suppress(Exception):
            formats = read_record_formats(ole.openstream("stream_recordformat").read())

        for name in selected:
            data = ole.openstream(name).read()
            yield ""
            yield f"=== {name}  ({len(data)} bytes)"
            probe = _probe_for(name, formats, limit)
            if probe is None:
                yield f"{INDENT}no probe for this stream; showing raw bytes"
                yield from _hexdump(data, length=hex_bytes or None)
            else:
                yield from _run_probe(probe, ArchiveReader(data), data)
    finally:
        ole.close()
