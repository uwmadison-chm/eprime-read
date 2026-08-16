"""Reader for E-Prime binary data files (.edat, .edat2, .edat3).

All three generations are OLE2 compound documents holding the same set of
MFC CArchive streams; see docs/FORMAT.md. The readers here are strict: a stream
that stops making sense raises rather than returning a partial experiment. Use
`eprime-read dump` (see dump.py) to find out where and why one stopped.
"""

from dataclasses import dataclass, field

import olefile

from .logfile import Column, ColumnList, Frame
from .mfc import ArchiveReader, MfcError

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
    fields: list

    def __repr__(self):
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
    values: dict
    children: list = field(default_factory=list)

    def is_leaf(self):
        return not self.children

    def walk(self):
        yield self
        for child in self.children:
            yield from child.walk()

    def __repr__(self):
        return (
            f"Record(level={self.level!r}, id={self.record_id!r}, "
            f"{len(self.children)} children)"
        )


def read_levels(data):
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


def read_index(data):
    r = ArchiveReader(data)
    sessions = []
    for _ in range(r.read_u16()):
        r.read_class()
        subject = r.read_u32()
        session = r.read_u32()
        experiment = r.read_string()
        r.read_u32()
        guid = r._take(16)
        sessions.append(Session(subject, session, experiment, guid))
    return sessions


def read_variables(data):
    r = ArchiveReader(data)
    variables = []
    for _ in range(r.read_u16()):
        key = r.read_string()
        r.read_class()
        name = r.read_string()
        block = r._take(VARIABLE_BLOCK_SIZE)
        variables.append(Variable(key, name, block))
    return variables


def _postorder(record):
    """Children before parents -- the order frames appear in the text export."""
    for child in record.children:
        yield from _postorder(child)
    yield record


def read_record_formats(data):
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


def read_data(data, formats):
    """Decode 1/stream_data into a tree of Records, returning the root."""
    r = ArchiveReader(data)
    r.read_u32()
    r.read_u32()  # subject, repeated from stream_index
    r.read_string()  # experiment name
    r.read_u32()
    r.read_f64()  # session start, as an OLE Automation date
    r._take(28)

    def read_record():
        record_id = r.read_u32()
        group_id = r.read_u32()
        selector = r.read_u32()
        count = r.read_u16()
        fmt = formats[selector]
        if count != len(fmt.fields):
            raise MfcError(
                f"record cites format {selector} with {count} fields, "
                f"but it declares {len(fmt.fields)}"
            )
        values = {}
        for name in fmt.fields:
            r.read_class()
            r.read_u16()  # value type; 4 (string) in every sample so far
            values[name] = r.read_string()
        record = Record(record_id, group_id, fmt.level, selector, values)
        # Zero child lists means a leaf, and no count follows at all.
        for _ in range(r.read_u32()):
            for _ in range(r.read_u16()):
                r.read_class()
                record.children.append(read_record())
        return record

    root = read_record()
    if r.remaining:
        raise MfcError(f"{r.remaining} bytes left after the record tree")
    return root


class EdatFile:
    """The decoded metadata of an E-Prime binary data file."""

    def __init__(self, path):
        self.path = path
        self.ole = olefile.OleFileIO(path)
        self.levels = read_levels(self._stream("stream_levels"))
        self.sessions = read_index(self._stream("stream_index"))
        self.variables = read_variables(self._stream("stream_variables"))
        self.formats = read_record_formats(self._stream("stream_recordformat"))
        self._root = None

    def _stream(self, name):
        return self.ole.openstream(name).read()

    def stream_names(self):
        return ["/".join(entry) for entry in self.ole.listdir(streams=True)]

    def level_names(self):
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

    def _session_identity(self):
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

    def records(self):
        """The record tree, decoded lazily."""
        if self._root is None:
            self._root = read_data(self._stream("1/stream_data"), self.formats)
        return self._root

    def to_rows(self, columns=None):
        """Return (columns, rows), one row per leaf record.

        Frames are built the same way the text parser builds them, so both
        readers agree on column naming, ordering and the per-level counters.
        """
        levels = self.level_names()
        found = ColumnList(levels)
        frames = []
        by_record = {}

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

        counts = [0] * (len(levels) + 1)
        for frame in frames:
            counts[frame.level] += 1
            key = levels[frame.level]
            found.store(Column(key, frame.level))
            if frame[key] is None:
                frame[key] = counts[frame.level]
            for i in range(frame.level + 1, len(levels) + 1):
                counts[i] = 0

        pairs = found.names_with_cols()
        out_columns = list(columns) if columns else [name for name, _ in pairs]
        rows = [
            {name: frame.get(col) for name, col in pairs}
            for frame in frames
            if frame.is_leaf()
        ]
        return out_columns, rows

    def close(self):
        self.ole.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def read_edat_file(path, columns=None, force=False):
    with EdatFile(path) as f:
        return f.to_rows(columns=columns)
