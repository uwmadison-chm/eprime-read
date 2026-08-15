"""Parser for E-Prime text log files (the ones starting with *** Header Start ***).

This is a port of Optimus::Reader::LogfileParser from the optimus-ep Ruby
library, whose output is verified against E-DataAid. Semantics are deliberately
identical, including the quirks noted inline.
"""

import re

FRAME_START = "*** LogFrame Start ***"
FRAME_END = "*** LogFrame End ***"
HEADER_START = "*** Header Start ***"
HEADER_END = "*** Header End ***"
LEVEL_KEY = "Level"
LEVEL_NAME_KEY = "LevelName"

# Ruby: l_s.split(/: */, 2) -- a colon followed by any number of spaces.
_KV_SPLIT = re.compile(r": *")


class DamagedFileError(Exception):
    """Raised when a log frame is opened but never closed."""


class Column:
    """A column name bound to the log level it was found at."""

    __slots__ = ("level", "name")

    def __init__(self, name, level):
        self.name = name
        self.level = level

    def __eq__(self, other):
        return (
            isinstance(other, Column)
            and self.name == other.name
            and self.level == other.level
        )

    def __hash__(self):
        return hash(str(self))

    def __str__(self):
        return f"{self.name}[{self.level}]"

    def __repr__(self):
        return f"Column({self.name!r}, {self.level!r})"


class Frame:
    """One LogFrame. Values are keyed by "name[level]" using the frame's level."""

    def __init__(self, level=0):
        # 0 means "no LogLevel seen yet", which is what the parser starts each
        # frame at. Levels the file actually uses begin at 1 (Session).
        self.level = level
        self.parent = None
        self.children = []
        self.data = {}

    def set_parent(self, new_parent):
        if self.parent is not None and new_parent is not self.parent:
            try:
                self.parent.children.remove(self)
            except ValueError:
                pass
        self.parent = new_parent
        if new_parent is not None:
            new_parent.children.append(self)

    def is_leaf(self):
        return not self.children

    def __getitem__(self, key):
        return self.data.get(str(Column(key, self.level)))

    def __setitem__(self, key, value):
        self.data[str(Column(key, self.level))] = value

    def get(self, col):
        """Fetch a column's value, walking up to parents for shallower levels."""
        if col.level == self.level:
            return self.data.get(str(col))
        if self.parent is not None and col.level < self.level:
            return self.parent.get(col)
        return None


class ColumnList:
    """Ordered, de-duplicated set of columns, tracking how many levels use a name."""

    def __init__(self, levels=None):
        self.levels = list(levels) if levels else []
        self._cols = []
        self._seen = set()
        self._name_uses = {}

    def store(self, col):
        if col.level >= len(self.levels) or col.level < 1:
            raise IndexError(
                f"Level {col.level} must be between 1 and {len(self.levels) - 1}"
            )
        if col in self._seen:
            return
        self._seen.add(col)
        self._cols.append(col)
        self._name_uses[col.name] = self._name_uses.get(col.name, 0) + 1

    def sorted_cols(self):
        # Sort by level, then by original insertion order.
        ordered = sorted(enumerate(self._cols), key=lambda p: (p[1].level, p[0]))
        return [col for _, col in ordered]

    def names_with_cols(self):
        """(output_name, column) pairs. Names used at >1 level get a [Level] suffix."""
        out = []
        for col in self.sorted_cols():
            if self._name_uses[col.name] == 1:
                name = col.name
            else:
                name = f"{col.name}[{self.levels[col.level]}]"
            out.append((name, col))
        return out

    def names(self):
        return [name for name, _ in self.names_with_cols()]


class LogfileParser:
    """Parses an E-Prime log file into rows, one per leaf frame."""

    def __init__(self, text, columns=None, force=False):
        self.text = text
        self.columns = list(columns) if columns else None
        self.force = force
        self.levels = [""]  # Index 0 is intentionally blank.
        self.frames = []
        self._found_cols = ColumnList()

    @staticmethod
    def can_parse(text):
        first = text.split("\n", 1)[0]
        return HEADER_START in first

    def _lines(self):
        # Split on "\n" (not splitlines) to match Ruby's each_line, then strip
        # the trailing "\r" along with surrounding whitespace.
        for line in self.text.split("\n"):
            yield line.strip().strip("\x00")

    def make_frames(self):
        self._read_levels()
        self.frames = self._frameify()
        self._set_parents()
        self._set_counters()

    def _read_levels(self):
        in_header = False
        for line in self._lines():
            # Ruby splits on ': ' here (no limit), taking the first two fields.
            parts = line.split(": ")
            key = parts[0]
            val = parts[1] if len(parts) > 1 else None
            if not in_header:
                if key == HEADER_START:
                    in_header = True
            else:
                if key == HEADER_END:
                    break
                if key == LEVEL_NAME_KEY:
                    # A bare "LevelName" with no value leaves the level unnamed
                    # rather than named None.
                    self.levels.append(val or "")
        self._found_cols.levels = self.levels

    def _frameify(self):
        in_frame = False
        frames = []
        frame = Frame(level=0)
        for line in self._lines():
            parts = _KV_SPLIT.split(line, maxsplit=1)
            key = parts[0]
            val = parts[1] if len(parts) > 1 else None

            if not in_frame:
                if key == LEVEL_KEY and val is not None:
                    frame.level = int(val)
                elif key == FRAME_START:
                    in_frame = True
            else:
                if key == FRAME_END:
                    in_frame = False
                    frames.append(frame)
                    frame = Frame()
                else:
                    # Experiment gets renamed to ExperimentName, matching E-DataAid.
                    if key == "Experiment":
                        key = "ExperimentName"
                    frame[key] = val
                    self._found_cols.store(Column(key, frame.level))
        if in_frame:
            raise DamagedFileError("Last frame never closed")
        return frames

    def _set_parents(self):
        # Parent frames are written *after* their children, so walking the frame
        # list backwards makes the most recent frame at level-1 the parent.
        parents = {}
        for frame in reversed(self.frames):
            parents[frame.level] = frame
            frame.set_parent(parents.get(frame.level - 1))

    def _set_counters(self):
        counts = [0] * (len(self.levels) + 1)
        for frame in self.frames:
            counts[frame.level] += 1
            key = self.levels[frame.level]
            self._found_cols.store(Column(key, frame.level))
            # Ruby's ||= -- only fills in when nothing was logged for this key.
            if frame[key] is None:
                frame[key] = counts[frame.level]
            for i in range(frame.level + 1, len(self.levels) + 1):
                counts[i] = 0

    def leaf_frames(self):
        return [f for f in self.frames if f.is_leaf()]

    def to_rows(self):
        """Return (columns, rows) where each row is a dict keyed by column name."""
        if not self.frames:
            try:
                self.make_frames()
            except Exception:
                if not self.force:
                    raise
                # With --force, whatever frames were built before the failure
                # are what we report.

        pairs = self._found_cols.names_with_cols()
        columns = self.columns or [name for name, _ in pairs]
        rows = []
        for frame in self.leaf_frames():
            rows.append({name: frame.get(col) for name, col in pairs})
        return columns, rows
