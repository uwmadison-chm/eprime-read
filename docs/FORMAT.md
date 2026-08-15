# E-Prime binary file format notes

Working notes on `.edat`, `.edat2`, and `.edat3`, from the sample files in
`sample_files/`. Anything marked **unknown** has not been worked out yet.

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
| `stream_recordformat`  | **unknown** — presumably maps records to fields  |
| `stream_annotations`   | Empty except in `.edat3`                         |
| `1/stream_data`        | The trial payload — **partly decoded**           |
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

Classes are numbered from 1 in order of first description. So the first
`CDataValue` is written in full and every later one is just `01 80`.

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

## Not yet decoded

### `1/stream_data`

The header decodes: `u32`, `u32` subject, string experiment name, `u32`, an OLE
Automation date, then a run of zeros and a few counts. After that comes a long
run of `CDataValue` objects, each a `u16` type code (4 = string, in every case
seen so far) plus a `CString`.

What is missing is the framing that turns that flat run of values into rows:
which value belongs to which variable, and where each log frame starts, ends,
and sits in the level hierarchy. `stream_recordformat` is the obvious candidate
and has not been looked at yet.

Until that is worked out, `read_edat_file` raises `NotImplementedError` rather
than returning a plausible-looking guess.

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
