"""The row model shared by the text and binary readers.

Both readers turn a file into a list of Frames -- one per logged frame, in the
order E-Prime writes them to the text export, children before parents -- and
then hand that list to `number_frames` and `frames_to_rows`. Keeping those two
steps here is what makes the readers agree on column naming, column order and
the per-level counters.
"""

from collections.abc import Iterable, Sequence
from contextlib import suppress
from dataclasses import dataclass
from typing import Self

from ._typing import Table, Value
from .errors import DamagedFileError


# frozen, not merely slotted: ColumnList keeps these in a set, and a plain
# dataclass sets __hash__ to None as soon as it generates __eq__.
@dataclass(frozen=True, slots=True)
class Column:
    """A column name bound to the log level it was found at."""

    name: str
    level: int

    def __str__(self) -> str:
        # Load-bearing: this is the key Frame stores its values under.
        return f"{self.name}[{self.level}]"


class Frame:
    """One LogFrame. Values are keyed by "name[level]" using the frame's level."""

    def __init__(self, level: int = 0) -> None:
        # 0 means "no LogLevel seen yet", which is what the text parser starts
        # each frame at. Levels the file actually uses begin at 1 (Session).
        self.level = level
        self.parent: Self | None = None
        self.children: list[Self] = []
        self.data: dict[str, Value] = {}

    def set_parent(self, new_parent: Self | None) -> None:
        if self.parent is not None and new_parent is not self.parent:
            with suppress(ValueError):
                self.parent.children.remove(self)
        self.parent = new_parent
        if new_parent is not None:
            new_parent.children.append(self)

    def is_leaf(self) -> bool:
        return not self.children

    def __getitem__(self, key: str) -> Value:
        return self.data.get(str(Column(key, self.level)))

    def __setitem__(self, key: str, value: Value) -> None:
        self.data[str(Column(key, self.level))] = value

    def get(self, col: Column) -> Value:
        """Fetch a column's value, walking up to parents for shallower levels."""
        if col.level == self.level:
            return self.data.get(str(col))
        if self.parent is not None and col.level < self.level:
            return self.parent.get(col)
        return None


class ColumnList:
    """Ordered, de-duplicated set of columns, tracking how many levels use a name."""

    def __init__(self, levels: Iterable[str] | None = None) -> None:
        self.levels: list[str] = list(levels) if levels else []
        self._cols: list[Column] = []
        self._seen: set[Column] = set()
        self._name_uses: dict[str, int] = {}

    def store(self, col: Column) -> None:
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

    def sorted_cols(self) -> list[Column]:
        # Sort by level, then by original insertion order.
        ordered = sorted(enumerate(self._cols), key=lambda p: (p[1].level, p[0]))
        return [col for _, col in ordered]

    def names_with_cols(self) -> list[tuple[str, Column]]:
        """(output_name, column) pairs. Names used at >1 level get a [Level] suffix."""
        out = []
        for col in self.sorted_cols():
            if self._name_uses[col.name] == 1:
                name = col.name
            else:
                name = f"{col.name}[{self.levels[col.level]}]"
            out.append((name, col))
        return out

    def names(self) -> list[str]:
        return [name for name, _ in self.names_with_cols()]


def number_frames(
    frames: Iterable[Frame], levels: Sequence[str], found: ColumnList
) -> None:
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


def frames_to_rows(
    frames: Iterable[Frame], found: ColumnList, columns: Iterable[str] | None = None
) -> Table:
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
