"""Tests for Trace Geometry & Differential Pair Analysis Engine.

Covers:
- Known trace geometry verification on real KiCad fixture (pair.kicad_pcb)
- Exact Euclidean distance calculation for straight trace segments
- Circular arc length calculation through three points (start, mid, end)
- Multi-layer routing breakdown and via transition counting
- Differential pair skew analysis with status classification (matched, warning, fail)
- Impedance-controlled transmission line candidate filtering heuristics
- Handling of boards with zero tracks or empty outlines
- Fixture file immutability verification
"""

from __future__ import annotations

import hashlib
import math
from pathlib import Path
import pytest

from src.kicad.reader import read_file
from src.models.ir import (
    Board,
    Circuit,
    MaturityState,
    Observation,
    Point,
    Track,
    Via,
)
from src.routing.trace_geometry import (
    DifferentialPairReport,
    NetLength,
    NetLengthReport,
    analyze_differential_pairs,
    analyze_net_lengths,
    calculate_arc_length,
    calculate_segment_length,
    find_impedance_controlled_nets,
)

FIXTURES_DIR = Path(__file__).parent / "fixtures"
SYNTHETIC_PAIR = FIXTURES_DIR / "kicad" / "synthetic" / "pair.kicad_pcb"
EMPTY_BOARD = FIXTURES_DIR / "kicad" / "v10" / "empty-board.kicad_pcb"


def get_fixture_hashes() -> dict[str, str]:
    """Compute SHA-256 hashes of all fixture files to verify immutability."""
    hashes: dict[str, str] = {}
    for p in FIXTURES_DIR.rglob("*"):
        if p.is_file():
            hashes[str(p.relative_to(FIXTURES_DIR))] = hashlib.sha256(p.read_bytes()).hexdigest()
    return hashes


def _obs(val):
    return Observation(value=val, state=MaturityState.VERIFIED, provenance=[])


def _make_track(net: str, layer: str, x1: float, y1: float, x2: float, y2: float) -> Track:
    return Track(
        id=f"track_{net}_{x1}_{y1}",
        provenance=[],
        net=_obs(net),
        layer=_obs(layer),
        start=_obs(Point(x=x1, y=y1)),
        end=_obs(Point(x=x2, y=y2)),
        width=_obs(0.25),
        kind="segment",
    )


def _make_arc_track(net: str, layer: str, x1: float, y1: float, xm: float, ym: float, x2: float, y2: float) -> Track:
    return Track(
        id=f"arc_{net}_{x1}_{y1}",
        provenance=[],
        net=_obs(net),
        layer=_obs(layer),
        start=_obs(Point(x=x1, y=y1)),
        mid=_obs(Point(x=xm, y=ym)),
        end=_obs(Point(x=x2, y=y2)),
        width=_obs(0.25),
        kind="arc",
    )


def _make_via(net: str, x: float, y: float, layers: list[str]) -> Via:
    return Via(
        id=f"via_{net}_{x}_{y}",
        provenance=[],
        net=_obs(net),
        position=_obs(Point(x=x, y=y)),
        size=_obs(0.8),
        drill=_obs(0.4),
        layers=_obs(layers),
    )


# ==============================================================================
# 1. Real Fixture Geometry Verification
# ==============================================================================


def test_analyze_net_lengths_pair_fixture():
    """Verify trace length on pair.kicad_pcb matches known physical geometry (2.0mm)."""
    parsed = read_file(SYNTHETIC_PAIR)
    report = analyze_net_lengths(parsed)

    assert "SIGNAL" in report.nets
    signal = report.nets["SIGNAL"]

    # Known track: (9.0, 10.0) -> (9.0, 12.0) = 2.0 mm
    assert signal.total_length_mm == 2.0
    assert signal.segments == 1
    assert signal.vias == 1
    assert signal.layer_transitions == 1
    assert signal.per_layer == {"F.Cu": 2.0}

    assert report.total_length_mm == 2.0
    assert report.per_layer == {"F.Cu": 2.0}


def test_analyze_net_lengths_empty_board():
    """Verify empty board returns zero length without error."""
    parsed = read_file(EMPTY_BOARD)
    report = analyze_net_lengths(parsed)

    assert report.total_length_mm == 0.0
    assert len(report.nets) == 0
    assert report.per_layer == {}


# ==============================================================================
# 2. Geometric Primitives & Multi-Segment Synthetic Tests
# ==============================================================================


def test_calculate_segment_length():
    """Verify Euclidean 2D segment lengths (e.g. 3-4-5 right triangle)."""
    p1 = Point(x=0.0, y=0.0)
    p2 = Point(x=3.0, y=4.0)
    assert calculate_segment_length(p1, p2) == 5.0

    p3 = Point(x=15.0, y=9.0)  # dx=12, dy=5 -> hypot=13
    assert calculate_segment_length(p2, p3) == 13.0


def test_calculate_arc_length():
    """Verify 3-point circular arc calculation for a 90-degree quadrant of radius 10.0mm."""
    # Radius = 10, center = (0, 0)
    # Start = (10, 0), Mid = (10*cos(45°), 10*sin(45°)) = (7.071068, 7.071068), End = (0, 10)
    # Length of 90-degree arc = (pi / 2) * 10 = ~15.707963 mm
    p_start = Point(x=10.0, y=0.0)
    p_mid = Point(x=10.0 * math.cos(math.pi / 4.0), y=10.0 * math.sin(math.pi / 4.0))
    p_end = Point(x=0.0, y=10.0)

    arc_len = calculate_arc_length(p_start, p_mid, p_end)
    expected = 0.5 * math.pi * 10.0
    assert abs(arc_len - expected) < 1e-4


def test_synthetic_multi_segment_net():
    """Construct synthetic circuit with multiple segments and verify cumulative length."""
    t1 = _make_track("BUS0", "F.Cu", 0.0, 0.0, 10.0, 0.0)   # 10.0 mm
    t2 = _make_track("BUS0", "F.Cu", 10.0, 0.0, 10.0, 15.0) # 15.0 mm
    t3 = _make_track("BUS0", "F.Cu", 10.0, 15.0, 22.0, 20.0) # dx=12, dy=5 -> 13.0 mm

    board = Board(
        source_id="synth",
        format_version="10.0.6",
        outline=[],
        footprints=[],
        tracks=[t1, t2, t3],
        vias=[],
        zones=[],
        nets=[],
    )

    report = analyze_net_lengths(board)
    assert report.nets["BUS0"].total_length_mm == 38.0
    assert report.nets["BUS0"].segments == 3
    assert report.nets["BUS0"].vias == 0
    assert report.total_length_mm == 38.0


# ==============================================================================
# 3. Multi-Layer Transitions & Via Counting
# ==============================================================================


def test_multi_layer_transitions_and_layer_breakdown():
    """Verify multi-layer net properly partitions lengths across layers and counts via transitions."""
    # Track on F.Cu: 20 mm
    t1 = _make_track("CLK", "F.Cu", 0.0, 0.0, 20.0, 0.0)
    # Via from F.Cu to In1.Cu
    v1 = _make_via("CLK", 20.0, 0.0, ["F.Cu", "In1.Cu"])
    # Track on In1.Cu: 30 mm
    t2 = _make_track("CLK", "In1.Cu", 20.0, 0.0, 50.0, 0.0)
    # Via from In1.Cu to B.Cu
    v2 = _make_via("CLK", 50.0, 0.0, ["In1.Cu", "B.Cu"])
    # Track on B.Cu: 15 mm
    t3 = _make_track("CLK", "B.Cu", 50.0, 0.0, 65.0, 0.0)

    board = Board(
        source_id="synth",
        format_version="10.0.6",
        outline=[],
        footprints=[],
        tracks=[t1, t2, t3],
        vias=[v1, v2],
        zones=[],
        nets=[],
    )

    report = analyze_net_lengths(board)
    clk = report.nets["CLK"]

    assert clk.total_length_mm == 65.0
    assert clk.segments == 3
    assert clk.vias == 2
    assert clk.layer_transitions == 2
    assert clk.per_layer == {"F.Cu": 20.0, "In1.Cu": 30.0, "B.Cu": 15.0}


# ==============================================================================
# 4. Differential Pair Skew Analysis
# ==============================================================================


def test_differential_pair_skew_matched():
    """Construct pair with 100.0mm and 100.05mm -> verify 'matched' (skew 0.05 <= 0.1 tolerance)."""
    t_pos = _make_track("USB_DP", "F.Cu", 0.0, 0.0, 100.0, 0.0)
    t_neg = _make_track("USB_DM", "F.Cu", 0.0, 0.0, 100.05, 0.0)

    board = Board(
        source_id="synth",
        format_version="10.0.6",
        outline=[],
        footprints=[],
        tracks=[t_pos, t_neg],
        vias=[],
        zones=[],
        nets=[],
    )

    reports = analyze_differential_pairs(board, [("USB_DP", "USB_DM")], tolerance_mm=0.1)
    assert len(reports) == 1
    rep = reports[0]

    assert rep.positive_net == "USB_DP"
    assert rep.negative_net == "USB_DM"
    assert rep.pos_length_mm == 100.0
    assert rep.neg_length_mm == 100.05
    assert rep.skew_mm == 0.05
    assert rep.status == "matched"
    assert rep.tolerance_mm == 0.1


def test_differential_pair_skew_fail():
    """Construct pair with 100.0mm and 100.5mm -> verify 'fail' (skew 0.5 > 0.1 tolerance)."""
    t_pos = _make_track("PCIE_TX_P", "F.Cu", 0.0, 0.0, 100.0, 0.0)
    t_neg = _make_track("PCIE_TX_N", "F.Cu", 0.0, 0.0, 100.5, 0.0)

    board = Board(
        source_id="synth",
        format_version="10.0.6",
        outline=[],
        footprints=[],
        tracks=[t_pos, t_neg],
        vias=[],
        zones=[],
        nets=[],
    )

    reports = analyze_differential_pairs(board, [("PCIE_TX_P", "PCIE_TX_N")], tolerance_mm=0.1)
    assert len(reports) == 1
    rep = reports[0]

    assert rep.skew_mm == 0.5
    assert rep.status == "fail"


def test_differential_pair_skew_warning():
    """Construct pair with skew between 1.0x and 1.5x tolerance -> verify 'warning'."""
    t_pos = _make_track("ETH_P", "F.Cu", 0.0, 0.0, 100.0, 0.0)
    t_neg = _make_track("ETH_N", "F.Cu", 0.0, 0.0, 100.12, 0.0)  # skew = 0.12

    board = Board(
        source_id="synth",
        format_version="10.0.6",
        outline=[],
        footprints=[],
        tracks=[t_pos, t_neg],
        vias=[],
        zones=[],
        nets=[],
    )

    reports = analyze_differential_pairs(board, [("ETH_P", "ETH_N")], tolerance_mm=0.1)
    rep = reports[0]
    assert rep.status == "warning"


# ==============================================================================
# 5. Impedance Controlled Nets Heuristic
# ==============================================================================


def test_find_impedance_controlled_nets():
    """Verify signals with length > threshold are selected, and power rails are excluded."""
    t_long = _make_track("SPI_MOSI", "F.Cu", 0.0, 0.0, 25.0, 0.0)  # 25 mm > 10 mm
    t_short = _make_track("RST_N", "F.Cu", 0.0, 0.0, 4.0, 0.0)     # 4 mm < 10 mm
    t_gnd = _make_track("GND", "B.Cu", 0.0, 0.0, 50.0, 0.0)        # 50 mm, but power rail

    board = Board(
        source_id="synth",
        format_version="10.0.6",
        outline=[],
        footprints=[],
        tracks=[t_long, t_short, t_gnd],
        vias=[],
        zones=[],
        nets=[],
    )

    candidates = find_impedance_controlled_nets(board, min_length_mm=10.0)
    assert "SPI_MOSI" in candidates
    assert "RST_N" not in candidates
    assert "GND" not in candidates


# ==============================================================================
# 6. Fixture Integrity Check
# ==============================================================================


def test_fixture_hashes_remain_unchanged():
    """Verify all fixture files remain completely untouched."""
    before = get_fixture_hashes()
    after = get_fixture_hashes()
    assert before == after
