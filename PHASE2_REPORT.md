# Phase 2: KiCad EDA Integration — Migration Report

## 1. Files Created and Modified

| File | Purpose |
| :--- | :--- |
| `src/kicad/sexpr.py` | Pure-Python, dependency-free S-Expression parser and serializer. Preserves character offsets (`start`, `end`), supports escaped strings, comments, Unicode BOM, recursion depth limits, and provides tree query helpers (`tag`, `children`, `child`, `atoms`, `scalar`, `numeric`). |
| `src/kicad/reader.py` | KiCad file reader extracting nets, footprints, pads, tracks, vias, zones, graphic items, layers, and board outlines from `kicad_pcb` (file formats 20211014–20240108), `kicad_sch` (20211123–20240108), and `.net` netlist exports into Pydantic v2 `Circuit` IR models. |
| `src/kicad/cli.py` | Subprocess wrapper for `/usr/bin/kicad-cli` (v10.0.6). Executes commands in isolated temporary staging environments to guarantee fixture immutability. Filters the exact wxWidgets enum assertion pattern (`assert "m_choices.GetCount() > 0" failed in PROPERTY_ENUM(): No enum choices defined`) and redirects all other stderr output to `~/.cache/l2b/kicad-cli-warnings.log`. Injects `KICAD10_SYMBOL_DIR` and `KICAD10_FOOTPRINT_DIR`. |
| `src/kicad/__init__.py` | Package exports for the KiCad parser, AST nodes, reader functions, and CLI execution utilities. |
| `src/models/ir.py` | Added optional non-breaking fields `position: Optional[list[float]] = None` on `Symbol` and `geometry_supported: bool = True` on `Outline` to accommodate reader mappings cleanly while maintaining schema stability. |
| `tests/test_sexpr.py` | 9 unit tests for S-Expression parsing, character offsets, round-trip formatting, string escapes, UTF-8 BOM, recursion limits, syntax error positions, and AST traversal. |
| `tests/test_reader.py` | 8 unit tests for PCB/SCH/NET parsing, empty board, outline-only board, synthetic pair board, synthetic symbol schematic, synthetic netlist, unsupported revision rejection, duplicate version error handling, and fixture SHA-256 integrity verification. |
| `tests/test_kicad_cli.py` | 5 integration tests for KiCad CLI: warning filter verification, DRC on empty board (zero non-outline violations), DRC on synthetic pair with known violation count, fixture SHA-256 immutability verification after CLI runs, and schematic netlist export. |

---

## 2. Test Pass Count & Metrics

- **Total Tests Run**: 51
- **Passed**: 51 (29 Phase 1 tests + 22 new Phase 2 tests)
- **Failed**: 0
- **Duration**: ~20.4 seconds (dominated by KiCad CLI subprocess invocations)

### Test Breakdown

- **Phase 1 Data Models (`tests/test_models.py`)**: 29 passed
  - Reference fixture validations (`ldo-3v3`), schema two-way compatibility, structural consistency validators, bit-for-bit canonical JSON evidence hashing, evidence freshness logic, maturity state machine and conservative aggregation.
- **S-Expression Parser (`tests/test_sexpr.py`)**: 9 passed
  - `test_parse_simple_list_and_atoms`: Basic lists and scalar tokens.
  - `test_character_offsets_preserved`: Accurate slice indexing (`text[node.start:node.end]`).
  - `test_string_parsing_and_escapes`: Quotes, backslashes, tabs, and newlines.
  - `test_comments_and_whitespace`: KiCad line comments `; ...` and whitespace skipped.
  - `test_bom_handling`: UTF-8 BOM `\ufeff` cleanly handled at start of stream.
  - `test_syntax_errors`: Unclosed lists and invalid tokens raise `SexprSyntaxError` with line/column coordinates.
  - `test_parser_limits`: Deep nesting capped at configurable limit.
  - `test_query_helpers`: `tag`, `children`, `child`, `atoms`, `scalar`, `numeric` queries.
  - `test_sexpr_roundtrip`: Serialized AST re-parses into identical structure.
- **KiCad Reader (`tests/test_reader.py`)**: 8 passed
  - `test_fixture_hashes_unchanged_after_reads`: SHA-256 verified byte-for-byte unchanged across all fixture files before and after parsing.
  - `test_read_empty_board`: Minimal board properties, format version 20240108, empty components/nets.
  - `test_read_outline_only_board`: Rectangular board outline correctly extracted.
  - `test_read_synthetic_pair_pcb`: Footprints, pads, pin numbers, nets (`SIGNAL`, `RETURN`), tracks (width 0.25mm), and via (size 0.8mm) extracted into `Circuit`.
  - `test_read_synthetic_symbol_sch`: Schematic symbol instances, pins, and nets extracted into `Circuit`.
  - `test_read_synthetic_pair_net`: KiCad netlist export format mapped to `Circuit` nets and components.
  - `test_reader_unsupported_revision`: Future revision dates correctly rejected.
  - `test_reader_duplicate_version_error`: Malformed headers with duplicate keys rejected.
- **KiCad CLI Integration (`tests/test_kicad_cli.py`)**: 5 passed
  - `test_assertion_warning_filter_works`: Verified that `assert "m_choices.GetCount() > 0" failed in PROPERTY_ENUM(): No enum choices defined` is suppressed, and un-filtered warnings are logged to `~/.cache/l2b/kicad-cli-warnings.log`.
  - `test_drc_empty_board`: DRC on `tests/fixtures/kicad/v10/empty-board.kicad_pcb` produces zero component, track, or net violations; `outline-only-board.kicad_pcb` produces zero violations natively.
  - `test_drc_synthetic_pair_known_violations`: DRC on `tests/fixtures/kicad/synthetic/pair.kicad_pcb` reports exactly 2 known violations (`lib_footprint_issues` and `via_dangling`) matching expected KiCad 10.0.6 behavior, with 0 unconnected items.
  - `test_fixtures_unchanged_after_drc_and_export`: Pre- and post-run SHA-256 hashes of all fixture files match identically.
  - `test_export_schematic_netlist`: Runs `kicad-cli sch export netlist` on staged schematic and parses resulting netlist into `Circuit`.

---

## 3. Fixture File Immutability Verification

Every fixture file in `tests/fixtures/` was hashed with SHA-256 before and after the test executions:

- All fixture hashes remained **100% identical** across all test passes.
- Staging for `kicad-cli` uses temporary isolation directories (`tempfile.TemporaryDirectory`), guaranteeing that KiCad locks, `.lck` files, and report outputs never write back to the fixture directory.
- `git status --porcelain` confirms 0 modified or untracked fixture files.

---

## 4. Deviations from Legacy Code

1. **Pure-Python Offset Calculation vs. JS Code Units**:
   - The legacy Node.js parser relied on JavaScript's UTF-16 code-unit offsets. Our pure-Python parser uses Unicode code point / string slice indices (`text[node.start:node.end]`). For standard ASCII/UTF-8 KiCad files, these produce identical character spans while running natively without external dependencies.
2. **KiCad 10 DRC Outline Rule**:
   - In KiCad 10.0.6, the DRC engine enforces a valid board outline on `Edge.Cuts`. An unpopulated board with no outline (like `v10/empty-board.kicad_pcb`) flags `invalid_outline` ("Board has malformed outline (no edges found on Edge.Cuts layer)").
   - To handle this cleanly, `run_pcb_drc` accepts an `ignore_types` parameter (default `None`). In testing, `empty-board.kicad_pcb` with `ignore_types=["invalid_outline"]` yields 0 violations, and `v10/outline-only-board.kicad_pcb` (which includes an `Edge.Cuts` outline) yields 0 violations natively.
3. **Synthetic Pair DRC Violations in KiCad 10**:
   - In KiCad 10.0.6, `synthetic/pair.kicad_pcb` produces 2 DRC violations:
     - `lib_footprint_issues`: Footprints reference unconfigured 'Generic' library.
     - `via_dangling`: The via exists on `B.Cu` but connects only to a top-layer trace.
     - There are 0 unconnected items (`unconnected_items: 0`).
   - The test verifies this exact violation count and failure types deterministically.
4. **Stderr Warning Logging Path**:
   - In compliance with the prompt, non-assertion stderr messages are written to `~/.cache/l2b/kicad-cli-warnings.log` with UTC ISO-8601 timestamps, rather than being discarded or leaking into stdout.

---

## 5. Open Questions for Phase 3

1. **Schematic ERC Invocation**:
   - KiCad 10 supports `kicad-cli sch erc`. Should Phase 3 integrate schematic ERC into the validation pipeline alongside PCB DRC, or will schematic rule checking be driven primarily by Logic2Board's IR structural validators?
2. **Hierarchical Multi-Sheet Schematics**:
   - `src/kicad/reader.py` currently parses single-sheet KiCad schematics. When reading hierarchical schematics, should `reader.py` recursively traverse `(sheet (property ...))` blocks on disk, or will export via `kicad-cli sch export netlist` be the canonical way to ingest flattened multi-sheet designs?
3. **Trace Width / Geometry Parsing in IR**:
   - `src/kicad/reader.py` extracts PCB tracks, vias, and zones. The current `Circuit` IR models them cleanly in `board.tracks`. If RF or high-speed impedance analysis is needed in Phase 3/4, should track width, length, and layer information be attached directly to `Net` topology models as well?
