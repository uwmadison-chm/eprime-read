"""Reader for E-Prime binary data files (.edat, .edat2, .edat3).

All three generations are OLE2 compound documents holding the same set of
MFC CArchive streams; see docs/FORMAT.md. The metadata streams decode cleanly.
The per-trial payload in "1/stream_data" is still being worked out, so
read_edat_file raises NotImplementedError rather than returning a guess.
"""

import olefile

from .mfc import ArchiveReader

# Fixed-size trailing block on each variable descriptor. Contents not yet known,
# but the size is consistent across every sample of all three generations.
VARIABLE_BLOCK_SIZE = 52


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


class EdatFile:
    """The decoded metadata of an E-Prime binary data file."""

    def __init__(self, path):
        self.path = path
        self.ole = olefile.OleFileIO(path)
        self.levels = read_levels(self._stream("stream_levels"))
        self.sessions = read_index(self._stream("stream_index"))
        self.variables = read_variables(self._stream("stream_variables"))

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

    def close(self):
        self.ole.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def read_edat_file(path, columns=None, force=False):
    raise NotImplementedError(
        "Reading trial data out of %s is not implemented yet. The metadata "
        "streams decode (see EdatFile), but the record payload in "
        "1/stream_data is still being reverse engineered. Use the paired .txt "
        "export in the meantime." % path
    )
