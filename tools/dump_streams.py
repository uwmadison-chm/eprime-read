"""Exploratory dump of the MFC-serialized streams inside an .edat file.

Not part of the library -- this is the scratchpad used to work out the format.

    uv run python tools/dump_streams.py tests/data/inputs/foo.edat2 [stream]
"""

import sys

import olefile

sys.path.insert(0, "src")
from eprime_read.mfc import ArchiveReader  # noqa: E402


def dump_levels(data):
    r = ArchiveReader(data)
    count = r.read_u16()
    print("  level count: %d" % count)
    for _ in range(count):
        cls = r.read_class()
        name = r.read_string()
        a, b = r.read_u32(), r.read_u32()
        print("    %-18s %-10s a=%d b=%d" % (cls.name, name, a, b))
    print("  trailing bytes: %d" % r.remaining)


def dump_index(data):
    r = ArchiveReader(data)
    count = r.read_u16()
    print("  session count: %d" % count)
    for _ in range(count):
        cls = r.read_class()
        subject = r.read_u32()
        session = r.read_u32()
        name = r.read_string()
        n = r.read_u32()
        guid = r._take(16)
        print(
            "    %-10s subject=%d session=%d experiment=%r n=%d guid=%s"
            % (cls.name, subject, session, name, n, guid.hex())
        )
    print("  trailing bytes: %d" % r.remaining)


def dump_variables(data, limit=12):
    r = ArchiveReader(data)
    count = r.read_u16()
    print("  declared count: %d" % count)
    first = r.read_string()
    print("  first string: %r" % first)
    shown = 0
    while not r.at_end() and shown < limit:
        try:
            cls = r.read_class()
            name = r.read_string()
            tail = r._take(min(48, r.remaining))
            print("    %-20s %-24s %s" % (cls.name, name, tail.hex(" ")))
        except Exception as e:
            print("    stopped: %s" % e)
            break
        shown += 1


def hexdump(data, length=256):
    print("  len=%d" % len(data))
    print("  " + data[:length].hex(" "))
    print("  " + repr(data[:length]))


DUMPERS = {
    "stream_levels": dump_levels,
    "stream_index": dump_index,
    "stream_variables": dump_variables,
}


def main(argv):
    path = argv[0]
    only = argv[1] if len(argv) > 1 else None
    ole = olefile.OleFileIO(path)
    names = ["/".join(e) for e in ole.listdir(streams=True)]
    for name in names:
        if only and name != only:
            continue
        data = ole.openstream(name).read()
        print("=== %s (%d bytes)" % (name, len(data)))
        dumper = DUMPERS.get(name)
        if dumper:
            try:
                dumper(data)
            except Exception as e:
                print("  FAILED: %s" % e)
                hexdump(data)
        else:
            hexdump(data)
        print()
    ole.close()


if __name__ == "__main__":
    main(sys.argv[1:])
