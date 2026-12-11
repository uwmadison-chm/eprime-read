"""Primitives for reading MFC CArchive-serialized data.

E-Prime's .edat/.edat2/.edat3 files are OLE2 compound documents whose streams
are written by MFC's CArchive. Two conventions matter:

Strings (CString::Serialize)
    An optional b"\\xff\\xfe\\xff" marker means the characters are UTF-16LE
    rather than the Windows ANSI code page. The length follows as one byte;
    0xFF escalates to a 16-bit length, and 0xFFFF escalates again to 32-bit.

Objects (CArchive::ReadObject)
    Each object starts with a 16-bit tag:
        0x0000            a null object
        0xFFFF            a new class descriptor follows (schema, name)
        0x8000 | index    an object of an already-seen class
        anything else     a back-reference to an already-seen object

Indices come from a single store shared by classes *and* objects, numbered
from 1 in the order each is first written. Every object read consumes an index
alongside the classes, so in a typical E-Prime stream CDataValue is class 1, its
first 106 objects take 2 through 107, and the CDataRecord class that follows
lands at 108. Counting only classes desynchronizes the stream immediately.
"""

import struct
from dataclasses import dataclass
from typing import Literal

from .errors import DamagedFileError

UNICODE_MARKER = b"\xff\xfe\xff"

NULL_TAG = 0x0000
NEW_CLASS_TAG = 0xFFFF
CLASS_TAG_BIT = 0x8000
# MFC escapes to a 32-bit index once one won't fit in the 15-bit field.
BIG_OBJECT_TAG = 0x7FFF

# Placeholder occupying a slot in the store for an object we don't retain.
OBJECT = object()

# E-Prime's pre-Unicode files use the Windows ANSI code page.
ANSI_ENCODING = "cp1252"


class MfcError(DamagedFileError):
    """Raised when a stream does not decode as MFC CArchive data."""


@dataclass(frozen=True, slots=True)
class ClassRef:
    """A class named in the stream, with the schema version it was written at."""

    name: str
    schema: int


class ArchiveReader:
    """Sequential reader over one MFC CArchive stream."""

    def __init__(self, data: bytes, ansi_encoding: str = ANSI_ENCODING) -> None:
        self.data = data
        self.pos = 0
        self.ansi_encoding = ansi_encoding
        # One store for classes and objects alike; index 0 is unused.
        self.store: list[ClassRef | object | None] = [None]

    # -- low level ---------------------------------------------------------

    @property
    def remaining(self) -> int:
        return len(self.data) - self.pos

    def at_end(self) -> bool:
        return self.pos >= len(self.data)

    def read_bytes(self, n: int) -> bytes:
        if self.pos + n > len(self.data):
            raise MfcError(
                f"wanted {n} bytes at offset {self.pos}, only {self.remaining} remain"
            )
        chunk = self.data[self.pos : self.pos + n]
        self.pos += n
        return chunk

    def read_u8(self) -> int:
        return self.read_bytes(1)[0]

    def read_u16(self) -> int:
        return struct.unpack_from("<H", self.read_bytes(2))[0]

    def read_u32(self) -> int:
        return struct.unpack_from("<I", self.read_bytes(4))[0]

    def read_i32(self) -> int:
        return struct.unpack_from("<i", self.read_bytes(4))[0]

    def read_f64(self) -> float:
        return struct.unpack_from("<d", self.read_bytes(8))[0]

    # -- MFC conventions ---------------------------------------------------

    def read_length(self) -> int:
        """Read a CString length, following MFC's escalating encoding."""
        n = self.read_u8()
        if n < 0xFF:
            return n
        n = self.read_u16()
        if n < 0xFFFF:
            return n
        return self.read_u32()

    def read_string(self) -> str:
        if self.data[self.pos : self.pos + 3] == UNICODE_MARKER:
            self.pos += 3
            count = self.read_length()
            start = self.pos
            try:
                return self.read_bytes(count * 2).decode("utf-16-le")
            except UnicodeDecodeError as e:
                raise MfcError(f"string at offset {start} is not UTF-16: {e}") from e
        count = self.read_length()
        return self.read_bytes(count).decode(self.ansi_encoding, errors="replace")

    def read_class_tag(
        self,
    ) -> (
        tuple[Literal["null"], None]
        | tuple[Literal["class"], ClassRef]
        | tuple[Literal["backref"], int]
    ):
        """Read an object tag, returning (kind, value).

        kind is one of "null", "class", or "backref". For "class" the value is
        a ClassRef naming the class of the object that follows; for "backref"
        it is the index of an object written earlier.
        """
        tag = self.read_u16()
        if tag == NULL_TAG:
            return "null", None
        if tag == NEW_CLASS_TAG:
            schema = self.read_u16()
            name_length = self.read_u16()
            name = self.read_bytes(name_length).decode("ascii", errors="replace")
            ref = ClassRef(name, schema)
            self.store.append(ref)  # the class
            self.store.append(OBJECT)  # the object described by it
            return "class", ref
        if tag & CLASS_TAG_BIT:
            index = tag & ~CLASS_TAG_BIT
            if index == BIG_OBJECT_TAG:
                index = self.read_u32()
            ref = self.store[index] if index < len(self.store) else None
            if not isinstance(ref, ClassRef):
                raise MfcError(
                    f"index {index} at offset {self.pos - 2} does not name a class"
                )
            self.store.append(OBJECT)
            return "class", ref
        if tag == BIG_OBJECT_TAG:
            return "backref", self.read_u32()
        return "backref", tag

    def read_class(self) -> ClassRef:
        """Read an object tag that is expected to name a class."""
        kind, value = self.read_class_tag()
        if not isinstance(value, ClassRef):
            raise MfcError(f"expected a class tag at offset {self.pos}, got {kind}")
        return value
