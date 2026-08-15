"""Reader for E-Prime binary data files (.edat, .edat2, .edat3).

All three generations are OLE2 compound documents holding the same set of
MFC CArchive streams; see docs/FORMAT.md. The metadata streams decode cleanly.
The per-trial payload in "1/stream_data" is still being worked out, so
read_edat_file raises NotImplementedError rather than returning a guess.
"""

import olefile

from .logfile import Column, ColumnList, Frame
from .mfc import ArchiveReader, MfcError

# Fixed-size trailing block on each variable descriptor. Contents not yet known,
# but the size is consistent across every sample of all three generations.
VARIABLE_BLOCK_SIZE = 52

# Session is level 1 and is not listed in stream_levels.
SESSION_LEVEL = 1


class Level:
    """A logging level, e.g. Block or Trial. Session is implicitly level 1."""

    __slots__ = ("name", "number")

    def __init__(self, name, number):
        self.name = name
        self.number = number

    def __repr__(self):
        return "Level(%r, %r)" % (self.name, self.number)


class Session:
    __slots__ = ("subject", "session", "experiment", "guid")

    def __init__(self, subject, session, experiment, guid):
        self.subject = subject
        self.session = session
        self.experiment = experiment
        self.guid = guid

    def __repr__(self):
        return "Session(subject=%r, session=%r, experiment=%r)" % (
            self.subject,
            self.session,
            self.experiment,
        )


class Variable:
    """A logged variable. `key` is the lowercased lookup name E-Prime uses."""

    __slots__ = ("key", "name", "block")

    def __init__(self, key, name, block):
        self.key = key
        self.name = name
        self.block = block

    def __repr__(self):
        return "Variable(%r)" % (self.name,)


class RecordFormat:
    """The field list for records at one level, selected by `selector`."""

    __slots__ = ("selector", "level", "fields")

    def __init__(self, selector, level, fields):
        self.selector = selector
        self.level = level
        self.fields = fields

    def __repr__(self):
        return "RecordFormat(level=%r, %d fields)" % (self.level, len(self.fields))


class Record:
    """One logged frame: its values plus the records nested inside it.

    `selector` names the record format used. A level can have more than one
    format -- an experiment with two trial lists logs different fields for
    each -- so the selector, not the level, decides how a record is read.
    """

    __slots__ = ("record_id", "group_id", "level", "selector", "values", "children")

    def __init__(self, record_id, group_id, level, selector, values):
        self.record_id = record_id
        self.group_id = group_id
        self.level = level
        self.selector = selector
        self.values = values
        self.children = []

    def is_leaf(self):
        return not self.children

    def walk(self):
        yield self
        for child in self.children:
            for node in child.walk():
                yield node

    def __repr__(self):
        return "Record(level=%r, id=%r, %d children)" % (
            self.level,
            self.record_id,
            len(self.children),
        )


def read_levels(data):
    r = ArchiveReader(data)
    levels = []
    for _ in range(r.read_u16()):
        r.read_class()
        name = r.read_string()
        number = r.read_u32()
        r.read_u32()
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
        for node in _postorder(child):
            yield node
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
                "record cites format %d with %d fields, but it declares %d"
                % (selector, count, len(fmt.fields))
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
        raise MfcError("%d bytes left after the record tree" % r.remaining)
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
