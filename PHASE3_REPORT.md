# Phase 3: Domain Reconciliation & Geometric Verification Engine — Migration Report

## 1. Files Created and Modified

| File | Purpose |
| :--- | :--- |
| `src/verification/reconcile.py` | Schematic-to-PCB Domain Reconciliation Engine. Reconciles logical netlist/schematic symbols against physical board footprints: component references, multi-unit symbol coherence (e.g. `U1A`/`U1B` mapping to a single physical footprint), footprint library IDs, part values, pin-to-pad parity, net parity, board-only components (warns, never fails), power symbols, multi-pad assignments, and unplaced footprints. |
| `src/verification/geometry.py` | Board Outline & Geometric Topology Validator. Pure Python, dependency-free topological verification on PCB edge cutouts (`Edge.Cuts` layer). Builds an adjacency graph of straight-line, rectangular, and circular primitives, computes 2D cross-products to detect intersecting or overlapping edges, and proves contours form closed, non-branching polygons (every vertex degree = 2) without relying on KiCad DRC. |
| `src/verification/__init__.py` | Verification package public interface exporting `reconcile`, `validate_outline`, `ReconcileResult`, `OutlineValidationResult`, math helpers (`segments_intersect`, `circle_segments_intersect`, `build_adjacency_graph`), and data models. |
| `src/models/ir.py` | Enhanced `Circuit` consistency validators (`_validate_unique_references`, `_validate_net_membership`, `_validate_pin_to_pad_parity`) to cleanly accommodate multi-unit symbol representations with distinct unit indices, and made `start`/`end` optional on `Outline` to support circular primitives seamlessly. |
| `tests/test_reconcile.py` | 22 comprehensive test cases covering paired design baseline, footprint library ID / value discrepancies, duplicate references, missing footprints, multi-unit symbol coherence, repeated physical pad numbers, net mismatches, unknown net parity, unplaced footprints, board-only components, global net inventories, hierarchical net slashes, `ldo-3v3/parts.json` fixture reconciliation, and adversarial multi-unit/conflicting net scenarios. |
| `tests/test_geometry.py` | 21 comprehensive test cases covering live parsing of `outline-only-board.kicad_pcb`, synthetic closed/open/self-intersecting/branched/circular/mixed/invalid/unsupported outlines, pure math helpers (`segments_intersect`, `circle_segments_intersect`, `build_adjacency_graph`), and fixture hash verification. |

---

## 2. Test Pass Count & Metrics

- **Total Tests Run**: 94
- **Passed**: 94
- **Failed**: 0
- **Duration**: ~22.6 seconds

### Test Breakdown

- **Phase 1 Data Models (`tests/test_models.py`)**: 29 passed
- **Phase 2 KiCad S-Expression Parser (`tests/test_sexpr.py`)**: 9 passed
- **Phase 2 KiCad Reader (`tests/test_reader.py`)**: 8 passed
- **Phase 2 KiCad CLI Integration (`tests/test_kicad_cli.py`)**: 5 passed
- **Phase 3 Reconciliation Engine (`tests/test_reconcile.py`)**: 22 passed
  - `test_reconciliation_paired_design_passes`: Valid paired design passes with 0 findings, 1 match, status `pass`.
  - `test_reconciliation_reports_footprint_and_value_mismatches`: Catches `footprint_mismatch` and `value_mismatch`.
  - `test_reconciliation_reports_duplicate_pcb_reference`: Duplicate PCB references flagged as `duplicate_reference`.
  - `test_reconciliation_reports_missing_footprint`: On-board symbol without PCB footprint flags `missing_footprint`.
  - `test_reconciliation_reports_missing_unusable_reference`: References with `?` (e.g. `R?`) flagged as `missing_reference`.
  - `test_multi_unit_symbols_reconcile_once`: Multi-unit symbol (U1A/U1B) reconciles to a single match without false duplicate references.
  - `test_multi_unit_symbols_duplicate_unit_fails`: Duplicate unit indices (both unit 1) flag `duplicate_reference`.
  - `test_multi_unit_incoherent_attributes_fails`: Conflicting values/footprints across units flag `duplicate_reference`.
  - `test_repeated_physical_pad_numbers_legal`: Repeated pad numbers with matching nets (e.g. multiple thermal pads) pass.
  - `test_net_mismatch_on_repeated_pad`: Repeated pad numbers with differing nets flag `net_mismatch`.
  - `test_missing_pad_and_unmatched_pad`: Detects both missing pads and unmatched physical pads.
  - `test_unknown_net_parity_does_not_infer_connection`: Unknown pin net state flags `unknown_net_parity` with status `warn`.
  - `test_unplaced_footprint_reported`: Unplaced or coordinate-less footprints flag `unplaced_footprint`.
  - `test_board_only_footprint_warns_never_fails`: Board-only components (fiducials, mounting holes) generate `board_only_footprint` warning, status `warn` (never `fail`).
  - `test_excluded_schematic_symbols_honor_intent`: Symbols with `on_board=False` do not require physical footprints.
  - `test_global_net_parity_inventory_checks`: Flags `missing_board_net` and `unmatched_board_net`.
  - `test_hierarchical_net_slash_normalization`: Normalizes `/SIGNAL` vs `SIGNAL` hierarchical net slashes.
  - `test_stale_source_findings_propagate_state`: Stale findings propagate `MaturityState.STALE` and status `warn`.
  - `test_ldo_3v3_parts_fixture_reconciles_cleanly`: Reference fixture `parts.json` (6 components: U1, C1, C2, J1, J2, J3) reconciles cleanly with 0 errors.
  - `test_adversarial_conflicting_pin_nets`: Conflicting nets on the same pin across units flag `conflicting_pin_nets`.
  - `test_adversarial_multi_unit_split_across_two_footprints`: Multi-unit symbol split across two footprints fails with `duplicate_reference`.
  - `test_fixture_hashes_remain_unchanged`: SHA-256 hash verification across all fixture files.
- **Phase 3 Outline & Topology Validator (`tests/test_geometry.py`)**: 21 passed
  - `test_outline_only_board_fixture_is_closed`: KiCad PCB `outline-only-board.kicad_pcb` verified as `closed` (degree=2, 4 edges, 4 vertices).
  - `test_synthetic_valid_rectangle_is_closed`: Synthetic 4-edge rectangle verified `closed`.
  - `test_synthetic_rectangle_missing_edge_is_open`: Rectangle with missing edge classified as `open`.
  - `test_synthetic_self_intersecting_figure_eight`: X-crossing figure-eight contour classified as `self_intersecting`.
  - `test_synthetic_three_way_branch_is_branched`: Junction with 3 incident edges classified as `branched`.
  - `test_synthetic_single_circle_is_closed`: Non-zero circular contour classified as `closed`.
  - `test_synthetic_mixed_circle_and_rectangle_is_unknown`: Mixed circle and rectangle contours classified as `unknown`.
  - `test_synthetic_zero_length_edge_is_invalid`: Zero-length line edge classified as `invalid`.
  - `test_synthetic_zero_radius_circle_is_invalid`: Zero-radius circle classified as `invalid`.
  - `test_synthetic_unsupported_primitive_is_unknown`: Arc / curve primitives classified as `unknown`.
  - `test_synthetic_outline_incomplete_flag_is_unknown`: Board with `outline_complete=False` classified as `unknown`.
  - `test_synthetic_duplicate_edge_is_self_intersecting`: Duplicate overlapping edges classified as `self_intersecting`.
  - `test_synthetic_t_junction_interior_touch_is_self_intersecting`: Segment touching edge interior classified as `self_intersecting`.
  - `test_absent_board_or_outline`: Absent board or empty outline classified as `absent`.
  - `test_segments_intersect_proper_cross`: Math helper properly detects interior X cross.
  - `test_segments_intersect_shared_endpoint_no_overlap`: Math helper confirms shared vertices do not count as intersections.
  - `test_segments_intersect_parallel_no_cross`: Math helper confirms parallel disjoint lines return False.
  - `test_segments_intersect_collinear_overlap`: Math helper detects collinear overlapping segments.
  - `test_circle_segments_intersect`: Math helper accurately distinguishes secants, tangents, disjoint segments, and interior chords.
  - `test_build_adjacency_graph`: Math helper verifies vertex degree counting.
  - `test_fixture_hashes_remain_unchanged`: Fixture SHA-256 hash preservation verified.

---

## 3. Fixture File Immutability Verification

All fixture files in `tests/fixtures/` were hashed with SHA-256 before and after the test executions:
- 100% of fixture hashes remained identical.
- `git status --porcelain` confirms 0 modified or untracked fixture files.

---

## 4. Deviations from Legacy Implementation

1. **Board-Only Components Behavior**:
   - In legacy Node.js code, footprints with `attributes: ["board_only"]` were completely skipped during footprint-to-symbol reconciliation (generating zero findings).
   - In `Logic2Board-v2`, adhering to the specification ("board-only component with no schematic counterpart (should warn, not fail)"), we emit an actionable warning finding (`board_only_footprint`, severity: `"warning"`, state: `MaturityState.VERIFIED`), producing an overall verdict of `status="warn"`. This provides clear visibility into mechanical/board-only items without causing validation failures.
2. **Pydantic v2 Type Safety & Schema Normalization**:
   - The legacy codebase returned untyped JavaScript object literals (`{state, status, matches, findings}`).
   - `Logic2Board-v2` introduces typed Pydantic models `ReconcileResult`, `ReconcileMatch`, `OutlineValidationResult`, `Point2D`, `Vertex`, and `Edge`, with full support for field aliases and serialized export. A `legacy_status` property is provided on `ReconcileResult` for exact compatibility with legacy expectations (`pass`, `fail`, `insufficient_evidence`).
3. **Hierarchical Net Slash Normalization**:
   - KiCad hierarchical schematic exports often prepend a forward slash to local/global nets (e.g. `/SIGNAL`), whereas board layout files frequently omit the leading slash (`SIGNAL`).
   - `reconcile.py` normalizes leading slashes when comparing nets across domains (`_nets_equivalent`), preventing false net mismatch errors while preserving exact string names in findings.
4. **Canonical Vertex Clustering for Adjacency Graphs**:
   - The legacy JS implementation formatted float coordinates as raw strings (`p.x + "," + p.y`). Under floating-point arithmetic, tiny IEEE 754 precision discrepancies (e.g. `10.000000000000002` vs `10.0`) can cause spurious vertex degree mismatches.
   - `geometry.py` employs canonical vertex clustering with an explicit epsilon (`1e-9`), guaranteeing deterministic topology classification regardless of minor floating-point drift.
5. **Circle-Segment Intersection Condition**:
   - In `circle_segments_intersect`, a segment that lies entirely inside the interior of a circle does not intersect the circle's boundary circumference. The legacy implementation did not have a dedicated circle-segment intersection helper; our pure-Python implementation accurately distinguishes boundary crossings (secants and tangents) from interior chords.

---

## 5. Edge Cases Discovered & Handled

1. **Multi-Unit Symbol Split Across Multiple Footprints**:
   - If a multi-unit symbol (e.g. `U1` with units 1 and 2) is erroneously assigned to two separate physical footprints on the PCB with reference `U1`, the PCB grouping flags a `duplicate_reference` conflict.
2. **Conflicting Logical Nets on Stacked Pins**:
   - When multiple units of a multi-unit symbol assign differing logical nets to the same pin number (e.g. unit 1 assigns `SIGNAL` to pin 1, while unit 2 assigns `RETURN` to pin 1), `check_pin_pad_parity` flags `conflicting_pin_nets`.
3. **Repeated Physical Pad Numbers**:
   - In physical EDA layouts, components often have multiple copper pads sharing the same number (e.g. multiple thermal ground pads numbered `1`). `reconcile.py` verifies all copies against the intended schematic net, permitting valid multi-pad assignments while catching any pads with mismatched nets.

---

## 6. Open Questions for Phase 4

1. **High-Speed Net Routing & Trace Inspection**:
   - `Circuit.board.tracks` and `Circuit.board.vias` now capture physical routing geometry. Should Phase 4 introduce track length calculations and differential pair skew verification within the geometric inspection engine?
2. **Complex Cutouts and Non-Linear Outlines**:
   - Board cutouts (Edge.Cuts holes or slots) and curved board corners (arcs, splines) are currently classified as `unknown` when native circles/rectangles are not used. Should future phases include an arc-linearization polygon engine to validate arbitrary contour shapes without external dependencies?
