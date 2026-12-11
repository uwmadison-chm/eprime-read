"""The row model shared by the text and binary readers.

Both readers turn a file into a list of Frames -- one per logged frame, in the
order E-Prime writes them to the text export, children before parents -- and
then hand that list to `number_frames` and `frames_to_rows`. Keeping those two
steps here is what makes the readers agree on column naming, column order and
the per-level counters.
"""

from dataclasses import dataclass

from .errors import DamagedFileError


# frozen, not merely slotted: ColumnList keeps these in a set, and a plain
# dataclass sets __hash__ to None as soon as it generates __eq__.
@dataclass(frozen=True, slots=True)
class Column:
    """A column name bound to the log level it was found at."""

    name: str
    level: int

    def __str__(self):
        # Load-bearing: this is the key Frame stores its values under.
        return f"{self.name}[{self.level}]"


class Frame:
    """One LogFrame. Values are keyed by "name[level]" using the frame's level."""

    def __init__(self, level=0):
        # 0 means "no LogLevel seen yet", which is what the text parser starts
        # each frame at. Levels the file actually uses begin at 1 (Session).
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
            raise DamagedFileError(
                f"{col.name!r} logged at level {col.level}, but the file "
                f"declares levels 1 to {len(self.levels) - 1}"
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


def number_frames(frames, levels, found):
    """Fill in each frame's level counter, the way E-DataAid does.

    Every frame gets a column named after its level (Block, Trial, ...) holding
    its 1-based position among the frames at that level since the last frame
    at a shallower level. A value the file logged under that name wins: this
    only fills in what is missing (Ruby's ||= in optimus-ep).
    """
    counts = [0] * (len(levels) + 1)
    for frame in frames:
        counts[frame.level] += 1
        key = levels[frame.level]
        found.store(Column(key, frame.level))
        if frame[key] is None:
            frame[key] = counts[frame.level]
        for i in range(frame.level + 1, len(levels) + 1):
            counts[i] = 0


def frames_to_rows(frames, found, columns=None):
    """Return (columns, rows): one row per leaf frame, keyed by output name.

    `columns`, when given, replaces the column list returned but not the keys
    of each row, so the caller can pick and order columns from the full set.
    """
    pairs = found.names_with_cols()
    out_columns = list(columns) if columns else [name for name, _ in pairs]
    rows = [
        {name: frame.get(col) for name, col in pairs}
        for frame in frames
        if frame.is_leaf()
    ]
    return out_columns, rows
