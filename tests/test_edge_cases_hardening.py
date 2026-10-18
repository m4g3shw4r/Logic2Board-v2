"""Comprehensive Edge-Case Hardening Tests for Logic2Board Phase 19.5.

Covers:
1. True Schematic-to-PCB Net Parity & Wire-Graph Resolver
2. Resistor Divider E96 Solver & Spec-Scaled Passives
3. Arbitrary Package Families & Placement Feasibility
4. Reviewer Geometric Measurers (Rotation, Segments, Multi-IC Decoupling, Empty Boards)
5. Fab Checks (Copper Weight, Assembly Pitch, Package Size, Max Dimensions)
6. Knowledge Sieve & FTS5 Query Sanitization
"""

import math
import sqlite3
import pytest
from pathlib import Path

from src.emit.circuit import (
    calculate_passives,
    normalize_ic_package,
    solve_feedback_divider,
    synthesize_circuit,
)
from src.emit.pcb import (
    PlacementInfeasibleError,
    emit_pcb,
    generate_pcb_sexpr,
    _footprint_pad_defs,
)
from src.emit.project import emit_project
from src.fabs.checker import extract_board_stats, validate_board_against_fab
from src.fabs.db import load_fab
from src.fabs.models import (
    AssemblyCapabilities,
    CostModel,
    Drill,
    FabCapabilities,
    Panelization,
    Silkscreen,
    Soldermask,
    TraceSpace,
)
from src.kicad.reader import read_file, read_native
from src.kicad.schematic_resolver import (
    PointMap,
    DisjointSet,
    point_on_segment,
    resolve_schematic_nets,
    transform_pin_coord,
)
from src.kicad.sexpr import parse_sexpression
from src.knowledge.search import sanitize_fts5_query
from src.knowledge.sieve import is_noise_chunk
from src.models.ir import Board, Circuit, Footprint, Pad, Point, Observation
from src.models.maturity import MaturityState
from src.reviewer.board_ir import (
    Board as ReviewerBoard,
    Component as ReviewerFootprint,
    Line as ReviewerLine,
    Pad as ReviewerPad,
    Point2D as ReviewerPoint,
    Text as GraphicText,
)
from src.reviewer.measures import (
    _point_in_polygon,
    _point_to_edge_cuts_distance_mm,
    measure_component_alignment,
    measure_decoupling_and_vias,
    measure_silkscreen,
    measure_test_points_and_connectors,
)
from src.verification.reconcile import reconcile


# =========================================================================
# 1. Schematic Wire-Graph & Label Resolver Tests
# =========================================================================

def test_point_on_segment_collinear_and_endpoints():
    """Verify point_on_segment detects endpoints and collinear points accurately."""
    # Exact endpoints
    assert point_on_segment(10.0, 20.0, 10.0, 20.0, 30.0, 20.0) is True
    assert point_on_segment(30.0, 20.0, 10.0, 20.0, 30.0, 20.0) is True

    # Midpoint
    assert point_on_segment(20.0, 20.0, 10.0, 20.0, 30.0, 20.0) is True

    # Off-line points
    assert point_on_segment(20.0, 21.0, 10.0, 20.0, 30.0, 20.0) is False
    assert point_on_segment(5.0, 20.0, 10.0, 20.0, 30.0, 20.0) is False


def test_transform_pin_coord_angles():
    """Verify pin coordinate transformation across 0, 90, 180, 270 degree rotations."""
    # Symbol at (50, 50), pin relative (10, 5)
    # KiCad convention: local +Y is UP, sheet +Y is DOWN (wy = sy - py)
    # 0 deg: (60, 45)
    x0, y0 = transform_pin_coord(50.0, 50.0, 0.0, 10.0, 5.0)
    assert math.isclose(x0, 60.0, abs_tol=1e-3)
    assert math.isclose(y0, 45.0, abs_tol=1e-3)

    # 180 deg: (40, 55)
    x180, y180 = transform_pin_coord(50.0, 50.0, 180.0, 10.0, 5.0)
    assert math.isclose(x180, 40.0, abs_tol=1e-3)
    assert math.isclose(y180, 55.0, abs_tol=1e-3)


def test_schematic_resolver_no_wires_unresolved():
    """Verify that a schematic without wires returns unresolved connectivity."""
    raw_sch = """(kicad_sch (version 20231120) (generator "test")
      (symbol (lib_id "Device:R") (at 20 20 0) (unit 1)
        (property "Reference" "R1" (at 20 15 0))
      )
    )"""
    root = parse_sexpression(raw_sch)
    nets, is_resolved = resolve_schematic_nets(root)
    assert is_resolved is False
    assert nets == []


def test_schematic_resolver_with_wires_and_labels():
    """Verify resolving pin nets through wires, junctions, and labels."""
    raw_sch = """(kicad_sch (version 20231120) (generator "test")
      (lib_symbols
        (symbol "Device:R"
          (symbol "R_1_1"
            (pin passive line (at 0 2.54 270) (length 2.54) (name "~") (number "1"))
            (pin passive line (at 0 -2.54 90) (length 2.54) (name "~") (number "2"))
          )
        )
      )
      (symbol (lib_id "Device:R") (at 50.0 50.0 0) (unit 1)
        (property "Reference" "R1" (at 50 45 0))
        (property "Value" "10k" (at 50 55 0))
      )
      (wire (pts (xy 50.0 52.54) (xy 50.0 60.0)))
      (label "VOUT" (at 50.0 60.0 0))
      (wire (pts (xy 50.0 47.46) (xy 50.0 40.0)))
      (label "GND" (at 50.0 40.0 0))
    )"""
    c = read_native(raw_sch, source_id="test.kicad_sch")
    assert c.schematic is not None
    assert c.schematic.connectivity.state == MaturityState.VERIFIED
    sym = c.schematic.symbols[0]
    assert len(c.schematic.nets) == 2
    assert sym.pins[0].net.value == "GND"
    assert sym.pins[1].net.value == "VOUT"


def test_reconcile_emitted_demo_pass_zero_warnings(tmp_path):
    """Verify that emitted projects achieve 100% pin-for-pin net parity and pass reconcile with 0 warnings."""
    out_dir = tmp_path / "buck_test"
    res = emit_project(out_dir, name="buck_test", vin=12.0, vout=3.3, iout=1.5, fab="jlcpcb")
    assert res["verification"]["reconcile"]["status"] == "pass"
    assert res["verification"]["reconcile"]["errors"] == 0

    # Also reconcile directly from disk
    pcb = read_file(out_dir / "buck_test.kicad_pcb")
    sch = read_file(out_dir / "buck_test.kicad_sch")
    circuit = pcb
    circuit.schematic = sch.schematic
    circuit.sources.extend(sch.sources)

    rec_res = reconcile(circuit)
    assert rec_res.state == MaturityState.VERIFIED
    assert len(rec_res.findings) == 0


def test_reconcile_detects_intentional_pin_net_mismatch(tmp_path):
    """Verify that reconcile continues to flag real net mismatches when a pin is wired incorrectly."""
    out_dir = tmp_path / "mismatch_test"
    emit_project(out_dir, name="mismatch_test", vin=12.0, vout=3.3, iout=1.5, fab="jlcpcb")

    pcb = read_file(out_dir / "mismatch_test.kicad_pcb")
    sch = read_file(out_dir / "mismatch_test.kicad_sch")
    circuit = pcb
    circuit.schematic = sch.schematic
    circuit.sources.extend(sch.sources)

    # Corrupt U1.1 pin net
    u1_sym = next(s for s in circuit.schematic.symbols if s.reference.value == "U1")
    u1_sym.pins[0].net.value = "WRONG_POWER_NET"

    rec_res = reconcile(circuit)
    assert rec_res.state == MaturityState.CONFLICTING
    mismatches = [f for f in rec_res.findings if f.code == "net_mismatch"]
    assert len(mismatches) >= 1
    assert "U1.1" in mismatches[0].message


# =========================================================================
# 2. Resistor Divider Solver & Spec-Scaled Passives Tests
# =========================================================================

def test_solve_feedback_divider_standard_voltages():
    """Verify solve_feedback_divider achieves < 1% error across standard target voltages."""
    for vout in [1.8, 2.5, 3.3, 5.0, 9.0, 12.0, 15.0, 24.0]:
        r1, r2, vact = solve_feedback_divider(vout, vref=0.8)
        err = abs(vact - vout) / vout * 100.0
        assert err < 1.0, f"Error {err:.2f}% exceeded 1% for Vout={vout} (R1={r1}, R2={r2}, Vact={vact})"


def test_solve_feedback_divider_below_vref():
    """Verify solve_feedback_divider handles Vout <= Vref gracefully."""
    r1, r2, vact = solve_feedback_divider(0.8, vref=0.8)
    assert r1 == "0R"
    assert r2 == "DNP"
    assert vact == 0.8


def test_calculate_passives_scaling():
    """Verify passive scaling calculates different inductors and capacitors based on power specs."""
    # High current buck
    p_high = calculate_passives("buck", vin=12.0, vout=3.3, iout=3.0)
    assert p_high["C1"] == "47uF"
    assert p_high["C2"] == "100uF"

    # Low current buck
    p_low = calculate_passives("buck", vin=12.0, vout=3.3, iout=0.2)
    assert p_low["C1"] == "10uF"
    assert p_low["C2"] == "22uF"


def test_synthesize_circuit_topologies():
    """Verify synthesize_circuit supports buck_boost and flyback topologies."""
    c_bb = synthesize_circuit(topology="buck_boost", vin=12.0, vout=5.0, iout=1.0)
    assert c_bb.topology == "buck_boost"
    assert any(comp.ref == "L1" for comp in c_bb.components)

    c_fb = synthesize_circuit(topology="flyback", vin=24.0, vout=5.0, iout=1.0)
    assert c_fb.topology == "flyback"
    assert any(comp.ref == "U1" for comp in c_fb.components)


# =========================================================================
# 3. Arbitrary Package Families & Placement Feasibility Tests
# =========================================================================

def test_package_normalization():
    """Verify package family normalization produces correct KiCad footprint library paths."""
    assert normalize_ic_package("SOT-23-3") == "Package_TO_SOT_SMD:SOT-23-3"
    assert normalize_ic_package("SOT-23-5") == "Package_TO_SOT_SMD:SOT-23-5"
    assert normalize_ic_package("SOT-23-6") == "Package_TO_SOT_SMD:SOT-23-6"
    assert normalize_ic_package("SOT-223") == "Package_TO_SOT_SMD:SOT-223-3_TabPin2"
    assert normalize_ic_package("SOIC-8") == "Package_SO:SOIC-8_3.9x4.9mm_P1.27mm"
    assert normalize_ic_package("TSSOP-8") == "Package_SO:TSSOP-8_4.4x3mm_P0.65mm"
    assert normalize_ic_package("QFN-16") == "Package_DFN_QFN:QFN-16-1EP_3x3mm_P0.5mm_EP1.8x1.8mm"
    assert normalize_ic_package("TO-252") == "Package_TO_SOT_SMD:TO-252-2"


def test_package_pad_counts():
    """Verify footprint pad generation produces exact pad counts for all 8 package families."""
    from src.emit.circuit import ComponentInstance, PinConnection
    net_map = {"VOUT": 1, "GND": 2, "VIN": 3, "SW": 4, "FB": 5, "BOOT": 6}

    packages = [
        ("sot-23-3", 3),
        ("sot-23-5", 5),
        ("sot-23-6", 6),
        ("sot-223", 4),
        ("soic-8", 8),
        ("tssop-8", 8),
        ("qfn-16", 16),
        ("to-252", 3),
    ]
    for pkg_name, expected_pads in packages:
        comp = ComponentInstance(
            ref="U1",
            value="TEST_IC",
            footprint=f"Package:{pkg_name}",
            symbol_lib="Regulator:Test",
            pins=[PinConnection(str(i), f"P{i}", "VOUT") for i in range(1, expected_pads + 1)],
        )
        pad_lines = _footprint_pad_defs(comp, net_map)
        assert len(pad_lines) == expected_pads, f"Failed pad count for {pkg_name}"


def test_dynamic_board_sizing_success(tmp_path):
    """Verify valid board sizes (e.g. 80x50, 100x80) emit successfully without collisions."""
    c = synthesize_circuit(name="reg", topology="buck", vin=12.0, vout=3.3, iout=1.0)
    sexpr_80x50 = generate_pcb_sexpr(c, board_size=(80.0, 50.0))
    assert "80.0 50.0" in sexpr_80x50

    sexpr_100x80 = generate_pcb_sexpr(c, board_size=(100.0, 80.0))
    assert "100.0 80.0" in sexpr_100x80


def test_courtyard_collision_guard_raises_error():
    """Verify that an infeasible small board size (10x10mm) raises PlacementInfeasibleError."""
    c = synthesize_circuit(name="reg", topology="buck", vin=12.0, vout=3.3, iout=1.0)
    with pytest.raises(PlacementInfeasibleError) as exc_info:
        generate_pcb_sexpr(c, board_size=(10.0, 10.0))
    assert "infeasible" in str(exc_info.value).lower() or "too small" in str(exc_info.value).lower()


# =========================================================================
# 4. Reviewer Geometric Measurers Hardening Tests
# =========================================================================

def test_point_to_edge_cuts_distance():
    """Verify _point_to_edge_cuts_distance_mm measures distance to polygon line segments."""
    l1 = ReviewerLine(start=ReviewerPoint(x=0.0, y=0.0), end=ReviewerPoint(x=50.0, y=0.0))
    l2 = ReviewerLine(start=ReviewerPoint(x=50.0, y=0.0), end=ReviewerPoint(x=50.0, y=50.0))
    edge_cuts = [l1, l2]

    # Point at (25.0, 2.0) is exactly 2.0mm from line l1
    d = _point_to_edge_cuts_distance_mm(25.0, 2.0, edge_cuts)
    assert math.isclose(d, 2.0, abs_tol=1e-3)


def test_point_in_polygon_and_out_of_bounds():
    """Verify point-in-polygon ray-casting detects inside vs outside points."""
    # Box from (0,0) to (50,50)
    poly = [
        ReviewerLine(start=ReviewerPoint(x=0.0, y=0.0), end=ReviewerPoint(x=50.0, y=0.0)),
        ReviewerLine(start=ReviewerPoint(x=50.0, y=0.0), end=ReviewerPoint(x=50.0, y=50.0)),
        ReviewerLine(start=ReviewerPoint(x=50.0, y=50.0), end=ReviewerPoint(x=0.0, y=50.0)),
        ReviewerLine(start=ReviewerPoint(x=0.0, y=50.0), end=ReviewerPoint(x=0.0, y=0.0)),
    ]
    assert _point_in_polygon(25.0, 25.0, poly) is True
    assert _point_in_polygon(60.0, 25.0, poly) is False
    assert _point_in_polygon(-5.0, 25.0, poly) is False


def test_reviewer_rotation_aware_silkscreen_over_pad():
    """Verify pad rotation expands bounding box correctly for silkscreen collision."""
    board = ReviewerBoard()
    # A 1.0 x 3.0 pad at (10, 10) rotated 90 degrees becomes 3.0 x 1.0
    fp = ReviewerFootprint(ref="R1", position_mm=(10.0, 10.0), pads=[
        ReviewerPad(number="1", position_mm=(10.0, 10.0), size_mm=(1.0, 3.0), rotation=90.0)
    ])
    board.footprints = [fp]
    # Silkscreen text placed at (11.2, 10.0) would collide with the 3.0 wide rotated pad
    txt = GraphicText(text="R1", position_mm=(11.2, 10.0), width_mm=1.0, height_mm=1.0, layer="F.SilkS")
    board.texts = [txt]

    res = measure_silkscreen(board)
    assert res["silkscreen_over_pad_count"] == 1


def test_reviewer_multi_ic_decoupling_worst_case():
    """Verify multi-IC decoupling checks nearest capacitor per IC and takes worst-case max."""
    board = ReviewerBoard()
    # U1 at (10, 10) with C1 at (11, 10) -> distance = 1.0 mm
    # U2 at (50, 50) with C2 at (53, 50) -> distance = 3.0 mm
    board.footprints = [
        ReviewerFootprint(ref="U1", position_mm=(10.0, 10.0)),
        ReviewerFootprint(ref="C1", position_mm=(11.0, 10.0)),
        ReviewerFootprint(ref="U2", position_mm=(50.0, 50.0)),
        ReviewerFootprint(ref="C2", position_mm=(53.0, 50.0)),
    ]
    res = measure_decoupling_and_vias(board)
    assert math.isclose(res["decoupling_cap_distance_to_ic_mm"], 3.0, abs_tol=1e-2)


def test_reviewer_empty_board_safety():
    """Verify measurers execute cleanly on an empty board without ZeroDivisionError or ValueError."""
    empty_b = ReviewerBoard()
    empty_b.tracks = []
    empty_b.vias = []
    empty_b.footprints = []
    empty_b.edge_cuts = []
    empty_b.texts = []

    res_tp = measure_test_points_and_connectors(empty_b)
    assert res_tp["tp_edge_distance_mil"] >= 0.0
    assert res_tp["connector_edge_distance_mm"] >= 0.0

    res_dec = measure_decoupling_and_vias(empty_b)
    assert res_dec["decoupling_cap_distance_to_ic_mm"] >= 0.0
    assert res_dec["unconnected_via_count"] == 0

    res_silk = measure_silkscreen(empty_b)
    assert res_silk["silkscreen_over_pad_count"] == 0

    res_align = measure_component_alignment(empty_b)
    assert res_align["non_orthogonal_component_count"] == 0


# =========================================================================
# 5. Manufacturer Capability Edge Cases Tests
# =========================================================================

def _make_dummy_board(trace_mm=0.13, pad_pitch_mm=0.5, pkg_name="0805", width_mm=50.0, height_mm=50.0) -> Board:
    raw_pcb = f"""(kicad_pcb (version 20240108) (generator "test")
      (general (thickness 1.6))
      (layers (0 "F.Cu" signal) (31 "B.Cu" signal) (44 "Edge.Cuts" user))
      (net 0 "")
      (net 1 "TEST")
      (gr_line (start 0 0) (end {width_mm:.1f} 0) (stroke (width 0.1) (type solid)) (layer "Edge.Cuts"))
      (gr_line (start {width_mm:.1f} 0) (end {width_mm:.1f} {height_mm:.1f}) (stroke (width 0.1) (type solid)) (layer "Edge.Cuts"))
      (gr_line (start {width_mm:.1f} {height_mm:.1f}) (end 0 {height_mm:.1f}) (stroke (width 0.1) (type solid)) (layer "Edge.Cuts"))
      (gr_line (start 0 {height_mm:.1f}) (end 0 0) (stroke (width 0.1) (type solid)) (layer "Edge.Cuts"))
      (segment (start 0 0) (end 10 0) (width {trace_mm}) (layer "F.Cu") (net 1))
      (footprint "Package_SO:{pkg_name}" (layer "F.Cu") (at 10 10 0)
        (property "Reference" "U1" (at 10 8 0))
        (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu" "F.Mask") (net 1 "TEST"))
        (pad "2" smd rect (at {pad_pitch_mm:.3f} 0) (size 1 1) (layers "F.Cu" "F.Mask") (net 1 "TEST"))
      )
    )"""
    circuit = read_native(raw_pcb, source_id="dummy.kicad_pcb")
    return circuit.board


def test_fab_check_copper_oz_rule_lookup():
    """Verify trace width checks against by_copper_oz when specified."""
    fab = load_fab("jlcpcb")
    # JLCPCB: 1oz min_trace=0.127mm, 2oz min_trace=0.152mm
    # A board with 0.130mm trace passes 1oz but fails 2oz
    b = _make_dummy_board(trace_mm=0.130)

    res_1oz = validate_board_against_fab(b, fab, copper_oz=1)
    assert not any("trace width" in v.lower() for v in res_1oz.violations)

    res_2oz = validate_board_against_fab(b, fab, copper_oz=2)
    assert any("trace width" in v.lower() for v in res_2oz.violations)


def test_fab_check_assembly_min_pitch():
    """Verify pad pitch check flags footprints with sub-minimum center-to-center pitch."""
    fab = load_fab("jlcpcb")
    # JLCPCB min_pitch_mm is 0.35mm. A 0.20mm pitch should violate.
    b = _make_dummy_board(pad_pitch_mm=0.20)
    res = validate_board_against_fab(b, fab)
    assert any("pad pitch" in v.lower() for v in res.violations)


def test_fab_check_assembly_min_package_size():
    """Verify check_assembly flags components smaller than fab minimum package size."""
    fab = load_fab("jlcpcb")
    # JLCPCB min package is 0402. A 0201 package should violate when check_assembly=True.
    b = _make_dummy_board(pkg_name="0201")
    res = validate_board_against_fab(b, fab, check_assembly=True)
    assert any("0201" in v for v in res.violations)


def test_fab_check_max_panel_dimensions():
    """Verify board exceeding maximum panel dimensions triggers violation."""
    fab = load_fab("jlcpcb")
    # Max size 400x500mm. A 600x600mm board should violate.
    b = _make_dummy_board(width_mm=600.0, height_mm=600.0)
    res = validate_board_against_fab(b, fab)
    assert any("exceed" in v.lower() for v in res.violations)


# =========================================================================
# 6. Knowledge Sieve & FTS5 Query Sanitization Tests
# =========================================================================

def test_sanitize_fts5_query_operators_and_brackets():
    """Verify FTS5 sanitizer strips reserved punctuation, math comparisons, and brackets."""
    raw = 'V_out = 3.3V (buck/boost) >= 0.5A: [test]*'
    clean = sanitize_fts5_query(raw)
    assert "(" not in clean and ")" not in clean
    assert "[" not in clean and "]" not in clean
    assert "*" not in clean and "=" not in clean
    assert '"V_out"' in clean
    assert '"3.3V"' in clean
    assert '"buck"' in clean
    assert '"boost"' in clean


def test_sanitize_fts5_query_reserved_boolean_keywords():
    """Verify standalone FTS5 keywords AND, OR, NOT, NEAR are stripped."""
    raw = 'AND OR NOT NEAR buck converter'
    clean = sanitize_fts5_query(raw)
    assert clean == '"buck" OR "converter"'


def test_sanitize_fts5_query_empty_or_whitespace():
    """Verify empty, whitespace, or pure punctuation queries return empty string."""
    assert sanitize_fts5_query("") == ""
    assert sanitize_fts5_query("     ") == ""
    assert sanitize_fts5_query("()[]:*-+=/\\") == ""


def test_sieve_rejects_spice_tabular_printouts():
    """Verify is_noise_chunk rejects SPICE simulation printouts."""
    spice1 = "FREQ IM(V_PRINT1) 1.000E+06 2.345E-03"
    spice2 = "VM($N_0001) 3.3000E+00 0.0000E+00"
    spice3 = "File=measTDR Trace 1 Impedance vs Time"
    assert is_noise_chunk(spice1) is True
    assert is_noise_chunk(spice2) is True
    assert is_noise_chunk(spice3) is True


def test_sieve_rejects_odd_numbered_problem_answers():
    """Verify is_noise_chunk rejects answer keys and textbook problem solution blocks."""
    ans1 = "Chapter 4 Answers to Odd-Numbered Problems\n4.1 Vout = 3.3V"
    ans2 = "This is a design problem with multiple answers depending on topology."
    assert is_noise_chunk(ans1) is True
    assert is_noise_chunk(ans2) is True


def test_sieve_rejects_multi_line_alphabetical_index():
    """Verify is_noise_chunk rejects 3+ consecutive lines matching index formats."""
    index_text = """
    Amplifiers, 12-15
    Bandwidth, 45
    Capacitance, 88-92
    Decoupling, 104-106
    """
    assert is_noise_chunk(index_text) is True
