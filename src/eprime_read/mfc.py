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

Classes are numbered in the order they are first described, starting at 1.
"""

import struct

UNICODE_MARKER = b"\xff\xfe\xff"

NULL_TAG = 0x0000
NEW_CLASS_TAG = 0xFFFF
CLASS_TAG_BIT = 0x8000

# E-Prime's pre-Unicode files use the Windows ANSI code page.
ANSI_ENCODING = "cp1252"


class MfcError(Exception):
    """Raised when a stream does not decode as MFC CArchive data."""


class ClassRef:
    """A class named in the stream, with the schema version it was written at."""

    __slots__ = ("name", "schema")

    def __init__(self, name, schema):
        self.name = name
        self.schema = schema

    def __repr__(self):
        return "ClassRef(%r, schema=%r)" % (self.name, self.schema)


class ArchiveReader:
    """Sequential reader over one MFC CArchive stream."""

    def __init__(self, data, ansi_encoding=ANSI_ENCODING):
        self.data = data
        self.pos = 0
        self.ansi_encoding = ansi_encoding
        # Class 0 is unused; MFC numbers described classes from 1.
        self.classes = [None]

    # -- low level ---------------------------------------------------------

    @property
    def remaining(self):
        return len(self.data) - self.pos

    def at_end(self):
        return self.pos >= len(self.data)

    def _take(self, n):
        if self.pos + n > len(self.data):
            raise MfcError(
                "wanted %d bytes at offset %d, only %d remain"
                % (n, self.pos, self.remaining)
            )
        chunk = self.data[self.pos : self.pos + n]
        self.pos += n
        return chunk

    def read_u8(self):
        return self._take(1)[0]

    def read_u16(self):
        return struct.unpack_from("<H", self._take(2))[0]

    def read_u32(self):
        return struct.unpack_from("<I", self._take(4))[0]

    def read_i32(self):
        return struct.unpack_from("<i", self._take(4))[0]

    def read_f64(self):
        return struct.unpack_from("<d", self._take(8))[0]

    # -- MFC conventions ---------------------------------------------------

    def read_length(self):
        """Read a CString length, following MFC's escalating encoding."""
        n = self.read_u8()
        if n < 0xFF:
            return n
        n = self.read_u16()
        if n < 0xFFFF:
            return n
        return self.read_u32()

    def read_string(self):
        if self.data[self.pos : self.pos + 3] == UNICODE_MARKER:
            self.pos += 3
            count = self.read_length()
            return self._take(count * 2).decode("utf-16-le")
        count = self.read_length()
        return self._take(count).decode(self.ansi_encoding, errors="replace")

    def read_class_tag(self):
        """Read an object tag, returning (kind, value).

        kind is one of "null", "class", or "backref". For "class" the value is
        a ClassRef; for "backref" it is the referenced object index.
        """
        tag = self.read_u16()
        if tag == NULL_TAG:
            return "null", None
        if tag == NEW_CLASS_TAG:
            schema = self.read_u16()
            name_length = self.read_u16()
            name = self._take(name_length).decode("ascii", errors="replace")
            ref = ClassRef(name, schema)
            self.classes.append(ref)
            return "class", ref
        if tag & CLASS_TAG_BIT:
            index = tag & ~CLASS_TAG_BIT
            if index >= len(self.classes):
                raise MfcError(
                    "class index %d at offset %d was never described"
                    % (index, self.pos - 2)
                )
            return "class", self.classes[index]
        return "backref", tag

    def read_class(self):
        """Read an object tag that is expected to name a class."""
        kind, value = self.read_class_tag()
        if kind != "class":
            raise MfcError("expected a class tag at offset %d, got %s" % (self.pos, kind))
        return value
