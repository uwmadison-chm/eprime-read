# Changelog

All notable changes to this project are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

First public release.

### Added

- `eprime_read.read()` reads E-Prime text logs (`.txt`) and binary data files from E-Prime 1, 2 and 3 (`.edat`, `.edat2`, `.edat3`) into a list of columns and a list of row dicts, matching E-DataAid's output. Files with other suffixes are sniffed.
- `eprime-read convert` writes one or more files as a single delimited table, with a choice of delimiter, an optional column order taken from an earlier output, and `--no-header`.
- `eprime-read dump` lists the streams inside a binary file and decodes each as far as it can, reporting the byte offset where decoding stopped.
- `eprime_read.read_all()` reads several files into one merged table, ready for `pandas.DataFrame(rows, columns=columns)`. `read()` also accepts a binary file object.
- `convert` reads damaged files as far as they go, warning about what was wrong, and converts the remaining files when one cannot be read. The exit status is 0 for clean input, 2 for incomplete output, and 1 when nothing was written. `--strict` writes nothing if any input has a problem. `-f`/`--force` is accepted for compatibility but does nothing.
- `-` reads standard input, for both commands, and `-o -` writes standard output. `-o` refuses to overwrite an input file.
- `--help` shows examples and exit statuses. `--install-completion` installs shell completion for bash, zsh and fish.
- Library errors derive from `eprime_read.EprimeReadError`.
- The library logs to the `eprime_read` logger and configures nothing else; the CLI shows warnings by default, with `-v` for detail and `-q` for errors only.
- Type annotations throughout, with a `py.typed` marker.

[Unreleased]: https://github.com/uwmadison-chm/eprime-read/commits/main
