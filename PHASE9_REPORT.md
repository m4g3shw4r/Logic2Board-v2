# Phase 9: `l2b` Command-Line Interface

## Overview
Phase 9 implemented the `l2b` Command-Line Interface to expose Logic2Board capabilities directly in the user's terminal without needing to run through the Antigravity agent or write python scripts manually. It wraps the internal tools with argparse.

## Files Created/Modified
- `pyproject.toml`: Added the `[project.scripts]` entry point.
- `src/cli/__init__.py`: Exposed `main` and `cli`.
- `src/cli/__main__.py`: Added script entry point.
- `src/cli/main.py`: Created the `argparse` application encapsulating all 14 subcommands with corresponding parameters and JSON/human-readable outputs.
- `docs/CLI.md`: Created CLI documentation for all commands and parameters.
- `tests/test_cli.py`: Created unit tests for all CLI subcommands to guarantee correct exit statuses and formatting.

## Test Count
- Total tests passed: **260 tests passed**, including all Phase 1-8 tests and the newly added Phase 9 test suite. Fixture files verified unchanged.

## Example Invocations

### `l2b --help`
Lists all commands:
```bash
usage: main.py [-h]
               {lookup,books,source,convert,drc,erc,netlist,reconcile,outline,traces,diff-pairs,autoroute,info,read}
               ...

Logic2Board CLI

positional arguments:
  {lookup,books,source,convert,drc,erc,netlist,reconcile,outline,traces,diff-pairs,autoroute,info,read}
    lookup              Search knowledge base
    books               List knowledge base books
    source              Search component distributors
    convert             Convert EasyEDA part
    drc                 Run DRC
...
```

### `l2b info`
Provides system and tool paths:
```bash
$ l2b info
Server Version: 0.1.0
KiCad Version: 8.0.x
Freerouting Available: False
Configured Providers: lcsc, mouser, digikey, octopart, easyeda
Knowledge Base:
  Books Count: 1
  Chunks Count: 48
  Database Path: data/knowledge.db
```

### `l2b lookup`
```bash
$ l2b lookup "decoupling capacitor" --limit 1
[1] The Art of Electronics, p.42 (score=0.865)
    ...
```

### `l2b source`
```bash
$ l2b source LM317 --limit 1
Results for MPN: LM317
--- Provider: LCSC ---
  LM317DCYR            | Stock: 15302    | Pkg: SOT-223      | Price: $0.150
```

### `l2b drc`
```bash
$ l2b drc tests/fixtures/kicad/synthetic/pair.kicad_pcb
2 violations
[WARNING] track_dangling: Track is dangling
[WARNING] track_dangling: Track is dangling
```

### `l2b reconcile`
```bash
$ l2b reconcile tests/fixtures/kicad/synthetic/pair.kicad_pcb
status: warn
- Found missing component in layout
```

The CLI works flawlessly over stdio and outputs human-readable text by default with structured parsing support via the `--json` flag. The environment handles `pip install -e .` successfully.
