"""Parser for E-Prime text log files (the ones starting with *** Header Start ***).

This is a port of Optimus::Reader::LogfileParser from the optimus-ep Ruby
library, whose output is verified against E-DataAid. Semantics are deliberately
identical, including the quirks noted inline.
"""

import logging
import re
from collections.abc import Iterable, Iterator

from ._typing import Table
from .errors import DamagedFileError
from .frames import Column, ColumnList, Frame, frames_to_rows, number_frames

FRAME_START = "*** LogFrame Start ***"
FRAME_END = "*** LogFrame End ***"
HEADER_START = "*** Header Start ***"
HEADER_END = "*** Header End ***"
LEVEL_KEY = "Level"
LEVEL_NAME_KEY = "LevelName"

# Every log has a session frame at level 1, written after everything else.
SESSION_LEVEL = 1

logger = logging.getLogger(__name__)

# Ruby: l_s.split(/: */, 2) -- a colon followed by any number of spaces.
_KV_SPLIT = re.compile(r": *")


class LogfileParser:
    """Parses an E-Prime log file into rows, one per leaf frame."""

    def __init__(
        self, text: str, columns: Iterable[str] | None = None, force: bool = False
    ) -> None:
        self.text = text
        self.columns = list(columns) if columns else None
        self.force = force
        self.levels = [""]  # Index 0 is intentionally blank.
        self.frames: list[Frame] = []
        self._found_cols = ColumnList()

    @staticmethod
    def can_parse(text: str) -> bool:
        first = text.split("\n", 1)[0]
        return HEADER_START in first

    def _lines(self) -> Iterator[str]:
        # Split on "\n" (not splitlines) to match Ruby's each_line, then strip
        # the trailing "\r" along with surrounding whitespace.
        for line in self.text.split("\n"):
            yield line.strip().strip("\x00")

    def make_frames(self) -> None:
        self._read_levels()
        logger.debug("levels: %s", ", ".join(self.levels[1:]))
        try:
            self._frameify()
        except DamagedFileError as e:
            if not self.force:
                raise
            logger.warning(
                "%s; keeping the %d frames read before it", e, len(self.frames)
            )
        logger.debug("%d frames", len(self.frames))
        self._check_complete()
        self._set_parents()
        self._set_counters()

    def _check_complete(self) -> None:
        """Refuse a log that stops before its session frame.

        E-Prime writes the session frame last, so a log whose final frame is at
        a deeper level was cut off: the frames that would have been its parents
        -- and with them the session-level columns -- are missing. That does
        not trip the unclosed-frame check when the cut falls between frames.
        """
        if not self.frames or self.frames[-1].level == SESSION_LEVEL:
            return
        message = (
            "the log ends before its session frame, so it was probably cut "
            "off; rows are missing their session and other parent columns"
        )
        if not self.force:
            raise DamagedFileError(message)
        logger.warning(message)

    def _read_levels(self) -> None:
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

    def _frameify(self) -> None:
        """Split the log into frames, appending each to self.frames as it closes.

        Appending as we go, rather than returning a list at the end, means the
        frames read before a failure are still there for force=True to report.
        """
        in_frame = False
        frames = self.frames
        frame = Frame(level=0)
        for line_number, line in enumerate(self._lines(), start=1):
            parts = _KV_SPLIT.split(line, maxsplit=1)
            key = parts[0]
            val = parts[1] if len(parts) > 1 else None

            if not in_frame:
                if key == LEVEL_KEY and val is not None:
                    try:
                        frame.level = int(val)
                    except ValueError:
                        raise DamagedFileError(
                            f"line {line_number}: level {val!r} is not a number"
                        ) from None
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

    def _set_parents(self) -> None:
        # Parent frames are written *after* their children, so walking the frame
        # list backwards makes the most recent frame at level-1 the parent.
        parents = {}
        for frame in reversed(self.frames):
            parents[frame.level] = frame
            frame.set_parent(parents.get(frame.level - 1))

    def _set_counters(self) -> None:
        number_frames(self.frames, self.levels, self._found_cols)

    def leaf_frames(self) -> list[Frame]:
        return [f for f in self.frames if f.is_leaf()]

    def to_rows(self) -> Table:
        """Return (columns, rows) where each row is a dict keyed by column name."""
        if not self.frames:
            self.make_frames()
        return frames_to_rows(self.frames, self._found_cols, self.columns)
