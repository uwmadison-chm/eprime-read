"""Exploratory dump of the MFC-serialized streams inside an .edat file.

Not part of the library -- this is the scratchpad used to work out the format.

    uv run python tools/dump_streams.py tests/data/inputs/foo.edat2 [stream]
"""

import sys

import olefile

from eprime_read.mfc import ArchiveReader


def dump_levels(data):
    r = ArchiveReader(data)
    count = r.read_u16()
    print(f"  level count: {count}")
    for _ in range(count):
        cls = r.read_class()
        name = r.read_string()
        a, b = r.read_u32(), r.read_u32()
        print(f"    {cls.name:<18} {name:<10} a={a} b={b}")
    print(f"  trailing bytes: {r.remaining}")


def dump_index(data):
    r = ArchiveReader(data)
    count = r.read_u16()
    print(f"  session count: {count}")
    for _ in range(count):
        cls = r.read_class()
        subject = r.read_u32()
        session = r.read_u32()
        name = r.read_string()
        n = r.read_u32()
        guid = r._take(16)
        print(
            f"    {cls.name:<10} subject={subject} session={session} "
            f"experiment={name!r} n={n} guid={guid.hex()}"
        )
    print(f"  trailing bytes: {r.remaining}")


def dump_variables(data, limit=12):
    r = ArchiveReader(data)
    count = r.read_u16()
    print(f"  declared count: {count}")
    first = r.read_string()
    print(f"  first string: {first!r}")
    shown = 0
    while not r.at_end() and shown < limit:
        try:
            cls = r.read_class()
            name = r.read_string()
            tail = r._take(min(48, r.remaining))
            print(f'    {cls.name:<20} {name:<24} {tail.hex(" ")}')
        # Desyncing is the normal outcome while a stream is still being worked
        # out; report where it stopped and keep the tool usable.
        except Exception as e:  # noqa: BLE001
            print(f"    stopped: {e}")
            break
        shown += 1


def hexdump(data, length=256):
    print(f"  len={len(data)}")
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
        print(f"=== {name} ({len(data)} bytes)")
        dumper = DUMPERS.get(name)
        if dumper:
            try:
                dumper(data)
            # A dumper that cannot read its stream should fall back to hex,
            # not abandon the remaining streams.
            except Exception as e:  # noqa: BLE001
                print(f"  FAILED: {e}")
                hexdump(data)
        else:
            hexdump(data)
        print()
    ole.close()


if __name__ == "__main__":
    main(sys.argv[1:])
