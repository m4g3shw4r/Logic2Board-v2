# Phase 5 Completion Report: Autorouting Bridge & Trace Geometry Analysis

## 1. Executive Summary

Phase 5 delivers the autorouting bridge and trace geometry verification subsystem for `Logic2Board-v2`. It bridges KiCad's native board representation with external Specctra-compatible autorouters (specifically Freerouting v2.4.1) and provides high-speed electrical routing analysis (per-net trace length calculation, layer transitions, and differential pair skew evaluation).

The deliverables are:
1. **Freerouting Process Orchestration (`src/routing/freerouting.py`)**:
   - Prioritized auto-discovery chain resolving the Freerouting JAR across options, environment variables (`FREEROUTING_JAR`), home directories (`~/tools/freerouting/*.jar`), system paths (`/opt/freerouting/*.jar`), and `PATH` binaries.
   - Subprocess execution wrapper with process-group isolation (`start_new_session=True`), automatic SIGTERM/SIGKILL cleanup on timeouts, and stdout parsing for final routing metrics.
   - Suffix enforcement ensuring temporary staging files end in `.ses`, allowing Freerouting to detect the output dialect in headless mode without stalling.
2. **Specctra DSN Export & SES Import Bridge (`src/routing/specctra.py`)**:
   - `export_dsn`: Uses `pcbnew.ExportSpecctraDSN` within isolated staging to export valid Specctra DSN netlists and routing constraints without modifying input boards.
   - `import_ses`: Uses `pcbnew.ImportSpecctraSES` to merge routed tracks and vias into KiCad boards.
   - `refill_zones`: Executes zone filling via `kicad-cli pcb drc --refill-zones --save-board` (with direct temporary output) to recalculate copper clearances and prevent false-positive DRC violations.
   - `roundtrip_routing`: End-to-end autorouting pipeline orchestrating DSN export, Freerouting execution, SES import, zone refill, and KiCad DRC validation.
3. **Trace Geometry & High-Speed Analysis Engine (`src/routing/trace_geometry.py`)**:
   - Computes per-net trace lengths, segment counts, via counts, and layer distributions directly from `Circuit.board.tracks` and `Circuit.board.vias`.
   - Exact Euclidean segment length and 3-point circular arc length calculations.
   - High-speed differential pair analysis computing absolute skew, percentage mismatch, and tolerance-based status classification (`matched`, `warning`, `fail`).
   - Heuristic candidate filtering for impedance-controlled transmission lines (> 10.0mm threshold, excluding power rails).
4. **Unified API Export (`src/routing/__init__.py`)**.

All 122 tests from Phases 1–4 continue to pass. Phase 5 adds 27 new tests for a total of **149 passing tests**.

---

## 2. Deliverables Summary

| File | Status | Description |
|---|---|---|
| [`src/routing/freerouting.py`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/routing/freerouting.py) | Created | Freerouting auto-discovery, process orchestration, process-group timeout cleanup, and stdout metric parser. |
| [`src/routing/specctra.py`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/routing/specctra.py) | Created | Specctra DSN export, SES import, zone refill, and full roundtrip autorouting pipeline. |
| [`src/routing/trace_geometry.py`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/routing/trace_geometry.py) | Created | Per-net length computation, multi-layer via transition tracking, differential pair skew analysis, and impedance candidate detection. |
| [`src/routing/__init__.py`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/routing/__init__.py) | Updated | Public exports for all routing and geometry analysis modules. |
| [`tests/test_freerouting.py`](file:///home/m4/Projects/L2B/Logic2Board-v2/tests/test_freerouting.py) | Created | 9 tests covering discovery priority, missing JAR diagnostics, timeout killpg, summary parsing, and live execution. |
| [`tests/test_specctra.py`](file:///home/m4/Projects/L2B/Logic2Board-v2/tests/test_specctra.py) | Created | 7 tests covering DSN export structure, SES import routing, zone refilling, and live end-to-end roundtrip autorouting. |
| [`tests/test_trace_geometry.py`](file:///home/m4/Projects/L2B/Logic2Board-v2/tests/test_trace_geometry.py) | Created | 11 tests covering pair fixture geometry, 2D segment Euclidean lengths, circular arc lengths, multi-layer via transitions, and differential pair skew. |
| [`PHASE5_REPORT.md`](file:///home/m4/Projects/L2B/Logic2Board-v2/PHASE5_REPORT.md) | Created | Phase 5 completion report, architectural decisions, and Gotchas. |

---

## 3. Test Suite & Verification Results

```
============================= test session starts ==============================
platform linux -- Python 3.14.7, pytest-9.1.1, pluggy-1.6.0
rootdir: /home/m4/Projects/L2B/Logic2Board-v2
configfile: pyproject.toml
collected 149 items

tests/test_geometry.py .....................                             [ 14%] (21 tests)
tests/test_kicad_cli.py .....                                            [ 17%] ( 5 tests)
tests/test_models.py .............................                        [ 36%] (29 tests)
tests/test_reader.py ........                                            [ 42%] ( 8 tests)
tests/test_reconcile.py ......................                           [ 57%] (22 tests)
tests/test_sexpr.py .........                                            [ 63%] ( 9 tests)
tests/test_specctra.py .......                                            [ 67%] ( 7 tests)
tests/test_trace_geometry.py ...........                                  [ 75%] (11 tests)
tests/test_transactions.py ................                              [ 85%] (16 tests)
tests/test_evidence.py ............                                      [ 93%] (12 tests)
tests/test_freerouting.py .........                                      [100%] ( 9 tests)

======================= 149 passed, 1 warning in 48.41s ========================
```

- **Phase 1 (Models & Schemas)**: 29 tests passing
- **Phase 2 (KiCad Parser, Reader, CLI)**: 22 tests passing
- **Phase 3 (Reconciliation & Outline Geometry)**: 43 tests passing
- **Phase 4 (Transactions & Evidence Engine)**: 28 tests passing
- **Phase 5 (Autorouting Bridge & Trace Geometry)**: 27 tests passing
- **Total Test Count**: **149 passed (100%)**

### Fixture Immutability Verification
All fixture files in `tests/fixtures/` remain bit-for-bit unchanged:
- Git diff exit status: `0`
- SHA-256 fixture checksum checks passed across all 11 test suites.

---

## 4. Freerouting Availability & Live Integration

1. **Discovery**:
   Freerouting v2.4.1 (build-date: 2026-09-03) was successfully discovered at `/home/m4/tools/freerouting/freerouting.jar` via the `~/tools/freerouting/*.jar` search rule.
2. **Real Subprocess Execution**:
   - `test_real_freerouting_execution_with_jar` executed live Freerouting against `tests/fixtures/kicad/synthetic/pair.kicad_pcb` exported as DSN. Freerouting completed pass #1 in 0.01 seconds with a routing score of 999.99 (0 unrouted and 0 violations).
   - `test_roundtrip_routing_full_cycle` executed the complete live cycle: DSN export -> Freerouting autoroute -> SES session import -> KiCad zone refill -> DRC check. All tracks were verified and DRC passed.

---

## 5. KiCad 10 `pcbnew` Findings & Gotchas

1. **`ExportSpecctraDSN` and `ImportSpecctraSES` Availability**:
   Both methods remain available and functional in KiCad 10.0.6:
   - `pcbnew.ExportSpecctraDSN(board, str(dsn_path))` returns `True` and writes a valid Specctra DSN file with structure, layer, and net records.
   - `pcbnew.ImportSpecctraSES(board, str(ses_path))` returns `True` and parses Specctra SES route session files into the in-memory `BOARD` object.
2. **Freerouting Output Extension Requirement**:
   Freerouting v2.4+ inspects the file extension of the `-do` argument to decide whether to save a session (`.ses`), board (`.dsn`), or script (`.scr`). If a temporary file with a generic extension (e.g., `.stage`) is passed, Freerouting fails to deduce the output format and defaults to interactive GUI mode, hanging headlessly. Staged temporary outputs must strictly end in `.stage.ses`.
3. **Python 3.14 SWIG Iterator Incompatibility**:
   In Python 3.14, `/usr/lib/python3.14/site-packages/pcbnew.py` line 12810 contains a legacy SWIG call: `item = it.next()`. When calling `board.GetTracks()`, this raises `AttributeError: 'SwigPyIterator' object has no attribute 'next'`. Rather than relying on broken SWIG bindings, `Logic2Board-v2` saves the board to disk and uses its native, pure-Python S-expression parser (`src.kicad.reader.read_file`), yielding clean `Track` and `Via` models without C-extension defects.
4. **DRC Report Output in CWD**:
   Running `kicad-cli pcb drc --refill-zones --save-board` without an explicit `--output` parameter deposits `<stem>-drc.rpt` into the current working directory. Directing output to a temporary file via `--output <temp_rpt>` ensures the working tree remains pristine.

---

## 6. Open Questions for Phase 6

1. **Freerouting Pre-Route Constraints**:
   Should `export_dsn` include keepouts or net classes defined in `Circuit.requirements`? Phase 5 passes KiCad's native board rules directly; if custom design rules are specified in IR, we can synthesize `.rules` files for Freerouting's `-dr` flag in Phase 6.
2. **Length Tuning & Meander Synthesis**:
   When differential pair skew analysis detects `"warning"` or `"fail"` status, should the mutation engine automatically synthesize serpentine meanders on the shorter trace, or emit actionable DRC findings for operator review?
