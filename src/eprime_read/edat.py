"""Reader for E-Prime binary data files (.edat, .edat2, .edat3).

All three generations are OLE2 compound documents holding the same set of
MFC CArchive streams; see docs/FORMAT.md. The readers here are strict: a stream
that stops making sense raises rather than returning a partial experiment. Use
`eprime-read dump` (see dump.py) to find out where and why one stopped.
"""

import logging
import os
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from typing import Self

import olefile

from ._typing import FileSource, Table
from .errors import DamagedFileError, UnknownTypeError
from .frames import Column, ColumnList, Frame, frames_to_rows, number_frames
from .mfc import ArchiveReader, MfcError

logger = logging.getLogger(__name__)

# Fixed-size trailing block on each variable descriptor. Contents not yet known,
# but the size is consistent across every sample of all three generations.
VARIABLE_BLOCK_SIZE = 52

# Session is level 1 and is not listed in stream_levels.
SESSION_LEVEL = 1

# Highest level number a file may claim. E-Prime's text export pads out to
# LogLevel10, so this is already far past anything real. The bound matters
# because level_names() pads its list up to whatever number it is handed: a
# damaged file that says 4294967295 would otherwise allocate until the process
# dies, rather than reporting that it is damaged.
MAX_LEVEL = 100

# The type every value in stream_data has had in every sample so far.
STRING_VALUE = 4

NOT_OLE = "not an OLE2 compound document, so not an .edat/.edat2/.edat3 file"


@dataclass(slots=True)
class Level:
    """A logging level, e.g. Block or Trial. Session is implicitly level 1."""

    name: str
    number: int


@dataclass(slots=True)
class Session:
    subject: int
    session: int
    experiment: str
    # 16 raw bytes, which say nothing useful in a traceback.
    guid: bytes = field(repr=False)


@dataclass(slots=True)
class Variable:
    """A logged variable. `key` is the lowercased lookup name E-Prime uses."""

    key: str
    name: str
    # Contents still unknown; see VARIABLE_BLOCK_SIZE.
    block: bytes = field(repr=False)


@dataclass(slots=True, repr=False)
class RecordFormat:
    """The field list for records at one level, selected by `selector`."""

    selector: int
    level: int
    fields: list[str]

    def __repr__(self) -> str:
        # A format can carry over a hundred field names; count them instead.
        return f"RecordFormat(level={self.level!r}, {len(self.fields)} fields)"


# eq=False keeps identity comparison. Records form a tree, so a generated
# __eq__ would walk every descendant on each comparison.
@dataclass(slots=True, eq=False, repr=False)
class Record:
    """One logged frame: its values plus the records nested inside it.

    `selector` names the record format used. A level can have more than one
    format -- an experiment with two trial lists logs different fields for
    each -- so the selector, not the level, decides how a record is read.
    """

    record_id: int
    group_id: int
    level: int
    selector: int
    values: dict[str, str]
    children: list[Self] = field(default_factory=list)

    def is_leaf(self) -> bool:
        return not self.children

    def walk(self) -> Iterator[Self]:
        yield self
        for child in self.children:
            yield from child.walk()

    def __repr__(self) -> str:
        return (
            f"Record(level={self.level!r}, id={self.record_id!r}, "
            f"{len(self.children)} children)"
        )


def is_ole(source: FileSource) -> bool:
    """Whether `source` (a path, or a file's bytes) starts like an OLE2 file."""
    if isinstance(source, bytes):
        return olefile.isOleFile(data=source)
    return olefile.isOleFile(os.fspath(source))


def read_levels(data: bytes) -> list[Level]:
    r = ArchiveReader(data)
    levels = []
    for _ in range(r.read_u16()):
        r.read_class()
        name = r.read_string()
        number = r.read_u32()
        r.read_u32()
        if not SESSION_LEVEL < number <= MAX_LEVEL:
            raise MfcError(
                f"level {name!r} claims number {number}; levels run from "
                f"{SESSION_LEVEL + 1} to {MAX_LEVEL}"
            )
        levels.append(Level(name, number))
    return levels


def read_index(data: bytes) -> list[Session]:
    r = ArchiveReader(data)
    sessions = []
    for _ in range(r.read_u16()):
        r.read_class()
        subject = r.read_u32()
        session = r.read_u32()
        experiment = r.read_string()
        r.read_u32()
        guid = r.read_bytes(16)
        sessions.append(Session(subject, session, experiment, guid))
    return sessions


def read_variables(data: bytes) -> list[Variable]:
    r = ArchiveReader(data)
    variables = []
    for _ in range(r.read_u16()):
        key = r.read_string()
        r.read_class()
        name = r.read_string()
        block = r.read_bytes(VARIABLE_BLOCK_SIZE)
        variables.append(Variable(key, name, block))
    return variables


def _postorder(record: Record) -> Iterator[Record]:
    """Children before parents -- the order frames appear in the text export."""
    for child in record.children:
        yield from _postorder(child)
    yield record


def read_record_formats(data: bytes) -> dict[int, RecordFormat]:
    """Return {selector: RecordFormat}. Selectors are what stream_data cites."""
    r = ArchiveReader(data)
    formats = {}
    for _ in range(r.read_u16()):
        r.read_u16()  # repeats the selector below
        r.read_class()
        selector = r.read_u32()
        level = r.read_u32()
        count = r.read_u16()
        fields = [r.read_string() for _ in range(count)]
        formats[selector] = RecordFormat(selector, level, fields)
    return formats


def read_data(
    data: bytes, formats: dict[int, RecordFormat], force: bool = False
) -> Record:
    """Decode 1/stream_data into a tree of Records, returning the root.

    With `force`, a stream that stops decoding partway returns the records
    read before that point -- each one complete, attached to its parent --
    instead of raising. It still raises if not even the root record decodes.
    """
    r = ArchiveReader(data)
    r.read_u32()
    r.read_u32()  # subject, repeated from stream_index
    r.read_string()  # experiment name
    r.read_u32()
    r.read_f64()  # session start, as an OLE Automation date
    r.read_bytes(28)

    def read_record(siblings: list[Record]) -> None:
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
        values = {}
        for name in fmt.fields:
            r.read_class()
            value_type = r.read_u16()
            values[name] = r.read_string()
            if value_type != STRING_VALUE:
                logger.warning(
                    "%s: value type %d where %d (string) was expected; "
                    "reading it as a string anyway",
                    name,
                    value_type,
                    STRING_VALUE,
                )
        record = Record(record_id, group_id, fmt.level, selector, values)
        # Attached before its children are read, so that if they fail the
        # record is still in the tree for force=True to report.
        siblings.append(record)
        # Zero child lists means a leaf, and no count follows at all.
        for _ in range(r.read_u32()):
            for _ in range(r.read_u16()):
                r.read_class()
                read_record(record.children)

    roots: list[Record] = []
    try:
        read_record(roots)
        if r.remaining:
            raise MfcError(f"{r.remaining} bytes left after the record tree")
    except MfcError as e:
        if not force or not roots:
            raise
        kept = sum(1 for _ in roots[0].walk())
        logger.warning("%s; keeping the %d records read before it", e, kept)
    return roots[0]


class EdatFile:
    """The decoded metadata of an E-Prime binary data file."""

    def __init__(self, source: FileSource, force: bool = False) -> None:
        """Open `source` -- a path, or the file's bytes -- and decode its metadata.

        `force` applies to the record data only: the metadata is needed to make
        sense of any of it, so damage there raises regardless.
        """
        if not isinstance(source, bytes):
            source = os.fspath(source)
        # None when the file was handed over as bytes.
        self.path = None if isinstance(source, bytes) else source
        self.force = force
        if not is_ole(source):
            raise UnknownTypeError(NOT_OLE)
        self.ole = olefile.OleFileIO(source)
        try:
            self._read_metadata()
        except BaseException:
            self.ole.close()
            raise
        self._root: Record | None = None

    def _read_metadata(self) -> None:
        self.levels = read_levels(self._stream("stream_levels"))
        self.sessions = read_index(self._stream("stream_index"))
        self.variables = read_variables(self._stream("stream_variables"))
        self.formats = read_record_formats(self._stream("stream_recordformat"))
        logger.debug(
            "%d levels, %d sessions, %d variables, %d record formats",
            len(self.levels),
            len(self.sessions),
            len(self.variables),
            len(self.formats),
        )

    def _stream(self, name: str) -> bytes:
        if not self.ole.exists(name):
            raise DamagedFileError(f"no {name} stream")
        return self.ole.openstream(name).read()

    def stream_names(self) -> list[str]:
        return ["/".join(entry) for entry in self.ole.listdir(streams=True)]

    def level_names(self) -> list[str]:
        """Level names indexed by level number, with index 0 blank.

        Session is level 1 and is not listed in stream_levels, matching the
        LevelName order in the text export.
        """
        names = ["", "Session"]
        for level in sorted(self.levels, key=lambda lv: lv.number):
            while len(names) < level.number:
                names.append("")
            names.append(level.name)
        return names

    def _session_identity(self) -> dict[str, str]:
        """Session fields E-Prime keeps in stream_index rather than in the records.

        The text export carries these as ordinary session-level columns, so add
        them back. Their position in the text varies by experiment, so they go
        at the front here rather than guessing a rule.
        """
        if not self.sessions:
            return {}
        session = self.sessions[0]
        return {
            "ExperimentName": session.experiment,
            "Subject": str(session.subject),
            "Session": str(session.session),
        }

    def records(self) -> Record:
        """The record tree, decoded lazily."""
        if self._root is None:
            data = self._stream("1/stream_data")
            self._root = read_data(data, self.formats, force=self.force)
        return self._root

    def to_rows(self, columns: Iterable[str] | None = None) -> Table:
        """Return (columns, rows), one row per leaf record.

        Frames are built the same way the text parser builds them, so both
        readers agree on column naming, ordering and the per-level counters.
        """
        levels = self.level_names()
        found = ColumnList(levels)
        frames: list[Frame] = []
        by_record: dict[int, Frame] = {}

        # Post-order matches the order frames appear in the text export, which
        # is what fixes column discovery order and the counters below.
        for record in _postorder(self.records()):
            frame = Frame(level=record.level)
            values = record.values
            if record.level == SESSION_LEVEL:
                values = dict(self._session_identity(), **values)
            for name, value in values.items():
                frame[name] = value
                found.store(Column(name, record.level))
            frames.append(frame)
            by_record[id(record)] = frame

        for record in _postorder(self.records()):
            for child in record.children:
                by_record[id(child)].set_parent(by_record[id(record)])

        number_frames(frames, levels, found)
        return frames_to_rows(frames, found, columns)

    def close(self) -> None:
        self.ole.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def read_edat_file(
    source: FileSource, columns: Iterable[str] | None = None, force: bool = False
) -> Table:
    """Read an E-Prime binary data file, returning (columns, rows).

    `source` is a path or the file's bytes. See `eprime_read.read` for the
    other arguments and the return value.
    """
    with EdatFile(source, force=force) as f:
        return f.to_rows(columns=columns)
