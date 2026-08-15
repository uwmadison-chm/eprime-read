# E-Prime binary file format notes

Working notes on `.edat`, `.edat2`, and `.edat3`, from the sample files in
`tests/data/inputs/`. Anything marked **unknown** has not been worked out yet.

## Container

All three generations are **OLE2 compound documents** (a.k.a. Compound File
Binary / MS structured storage) — not a bespoke container. `olefile` reads them.

Every sample, across all three generations, has the same stream layout:

| Stream                 | Contents                                        |
| ---------------------- | ----------------------------------------------- |
| `stream_version`       | `PST Data File` magic, version fields            |
| `stream_interface`     | 12 zero bytes in every sample                    |
| `stream_levels`        | Level descriptors (Block, Trial, …)              |
| `stream_index`         | Session identity (subject, session, experiment)  |
| `stream_variables`     | Declared variable names                          |
| `stream_recordformat`  | Field lists, one per record format               |
| `stream_annotations`   | Empty except in `.edat3`                         |
| `1/stream_data`        | The record tree — the actual logged data         |
| `1/stream_annotations` | Empty in every sample                            |

The `1` storage is presumably the session number; `stream_index` reports one
session in all samples, so multi-session files have not been observed.

## Serialization

Stream contents are written by **MFC's `CArchive`**. Two conventions cover
almost everything, implemented in `src/eprime_read/mfc.py`.

### Strings (`CString::Serialize`)

An optional `FF FE FF` marker means the characters are UTF-16LE; without it they
are in the Windows ANSI code page. The length follows as one byte, where `FF`
escalates to a 16-bit length and `FFFF` escalates again to 32-bit.

This is the main difference between generations:

- `.edat` — ANSI: `16 "PainPracticeRegression"`
- `.edat2` / `.edat3` — Unicode: `FF FE FF 0E` + UTF-16LE

The structure is otherwise the same, which is why one reader handles all three.

### Objects (`CArchive::ReadObject`)

Each object begins with a 16-bit tag:

| Tag              | Meaning                                     |
| ---------------- | ------------------------------------------- |
| `0x0000`         | null object                                 |
| `0xFFFF`         | new class: schema (u16), name length, name  |
| `0x8000 \| n`    | an object of already-described class `n`    |
| anything else    | back-reference to an already-written object |

Indices come from **one store shared by classes and objects**, numbered from 1
in the order each is first written. Every object read consumes an index
alongside the classes. This is the single easiest thing to get wrong: in a
typical stream `CDataValue` is class 1, the session record's 106 values take
indices 2 through 107, and the `CDataRecord` class described next lands at
**108** — so it is referenced as `6C 80`, not `02 80`. Counting only classes
desynchronizes the stream at the first record boundary.

MFC escapes to a 32-bit index via `0x7FFF` once one no longer fits in the
15-bit field. No sample here is large enough to hit that, but it is handled.

### Dates

An 8-byte double holding an **OLE Automation date** — days since 1899-12-30.
`stream_version` and `1/stream_data` both carry one.

## Decoded streams

### `stream_levels`

`u16` count, then that many `CLevelDescriptor`: string name, `u32` level number,
`u32` (zero in every sample). Session is level 1 and is *not* listed here, which
matches the `LevelName:` ordering in the text export.

### `stream_index`

`u16` count, then that many `CSession`: `u32` subject, `u32` session, string
experiment name, `u32`, 16-byte GUID.

Subject and session agree with the `Experiment-Subject-Session` filename
convention on all eight samples.

### `stream_variables`

`u16` count, then that many entries of:

    string key           lowercased lookup name, e.g. "randomseed"
    class tag            CVariableDescriptor
    string name          display name, e.g. "RandomSeed"
    52 bytes             fixed-size block, contents unknown

The 52-byte size is consistent across all three generations; every sample
decodes with exactly zero trailing bytes, which is good evidence it is right.
Names line up with the columns of the paired text export.

### `stream_recordformat`

`u16` count, then that many entries of:

    u16 selector         repeats the selector below
    class tag            CRecordFormatDescriptor
    u32 selector         what a record in stream_data cites
    u32 level            1 = Session, 2 = Block, 3 = Trial, …
    u16 field count
    field names          that many strings

**A level can have several formats.** An experiment with two trial lists logs
different fields for each, so a record's *selector* — not its level — decides
how to read it. The SRT samples declare 13 formats at level 2. The two plain
`.edat` samples have exactly one format per level, which makes them by far the
easiest place to work the format out.

Selectors happen to count down (3, 2, 1) while levels count up, so they are
easy to mistake for each other on a three-level file. They are not related.

### `1/stream_data`

A header, then a single root record holding the whole tree:

    u32
    u32 subject          repeated from stream_index
    string               experiment name
    u32
    f64                  session start, an OLE Automation date
    28 zero bytes
    root record

Each record is:

    u32 record id
    u32 group id         not the parent's record id; meaning unclear
    u32 selector         indexes stream_recordformat
    u16 field count      must equal the format's field count
    values               one CDataValue per field, in the format's field order:
                         a u16 type code (4 = string everywhere so far)
                         followed by a CString
    u32 child list count
      per list: u16 record count, then that many CDataRecord objects

A leaf has a child list count of zero, and **no record count follows** — that
trailing `u16` is only present when there is at least one list. Reading it
unconditionally desynchronizes at the first leaf.

Nesting comes from this containment structure, not from the group id. Walking
the tree post-order — children before parents — reproduces the order frames
appear in the text export, which is what makes the two readers agree on column
discovery order and on the per-level counters.

### Fields that are not in the records

`ExperimentName`, `Subject` and `Session` are in `stream_index`, not in the
record data, though the text export carries them as ordinary session-level
columns. The binary reader adds them back at the front of the session record.
The text export instead places them wherever E-Prime logged them, which varies
per experiment, so column *order* differs by those three; the column set and
every value agree.

## Verification

For seven of the eight samples the binary reader and the text reader produce
the same column set, the same row count, and identical values in every cell.
The eighth is the mispaired stroop file below.

## Sample data notes

`stroop_scanner-1-1.edat2` and `stroop_scanner-1-1.txt` **are not the same
session**, despite the matching basename:

| | Session timestamp | Content |
| --- | --- | --- |
| `.edat2` | 2014-09-10 13:08:44 | full session, 63 variables |
| `.txt` | 2016-08-17 11:33:19 | 3 log frames, 1 data row |

They share an experiment name and subject/session numbering, which is how the
basenames collided. The other seven pairs check out: every variable name in the
binary appears in its text partner. `tests/test_edat_metadata.py` skips this one
pair explicitly.
