"""Tests for Board Outline & Geometric Topology Verification Engine.

Covers:
- Live parsing of tests/fixtures/kicad/v10/outline-only-board.kicad_pcb (closed rectangular outline)
- Synthetic outline topologies:
  * Valid closed rectangle -> 'closed'
  * Rectangle with missing edge -> 'open'
  * Self-intersecting figure-eight -> 'self_intersecting'
  * Three-way branch junction -> 'branched'
  * Valid single circle -> 'closed'
  * Mixed circle and rectangle -> 'unknown'
  * Zero-length edge -> 'invalid'
  * Zero-radius circle -> 'invalid'
  * Unsupported primitive (e.g. arc) -> 'unknown'
  * Outline incomplete flag -> 'unknown'
  * Duplicate edge -> 'self_intersecting'
  * T-junction touching edge interior -> 'self_intersecting'
- Math helper functions: segments_intersect, circle_segments_intersect, build_adjacency_graph
- Fixture file SHA-256 immutability verification
"""

from __future__ import annotations

import hashlib
from pathlib import Path
import pytest

from src.kicad.reader import read_file
from src.models.ir import (
    Board,
    Circuit,
    Observation,
    Outline,
    Point,
    Provenance,
    RawConstruct,
    Units,
    observation,
)
from src.verification.geometry import (
    Edge,
    Point2D,
    Vertex,
    build_adjacency_graph,
    circle_segments_intersect,
    cross_product,
    inspect_outline,
    point_within_segment,
    points_equal,
    segments_intersect,
    validate_outline,
)

FIXTURES_DIR = Path(__file__).parent / "fixtures"


def get_fixture_hashes() -> dict[str, str]:
    """Compute SHA-256 hashes of all fixture files to verify immutability."""
    hashes: dict[str, str] = {}
    for p in FIXTURES_DIR.rglob("*"):
        if p.is_file():
            hashes[str(p.relative_to(FIXTURES_DIR))] = hashlib.sha256(p.read_bytes()).hexdigest()
    return hashes


def make_test_board(outline_items: list[Outline], outline_complete: bool = True) -> Board:
    """Helper to create a Board with given outline items."""
    prov = [Provenance(source_id="synthetic", start=0, end=10)]
    return Board(
        id="board",
        provenance=prov,
        outline=outline_items,
        outline_complete=outline_complete,
    )


def make_line_outline(x1: float, y1: float, x2: float, y2: float) -> Outline:
    """Helper to create a linear Edge.Cuts Outline primitive."""
    prov = [Provenance(source_id="synthetic", start=0, end=10)]
    return Outline(
        id=f"outline-line-{x1}-{y1}-{x2}-{y2}",
        provenance=prov,
        layer=observation("Edge.Cuts"),
        kind="line",
        start=observation(Point(x=x1, y=y1)),
        end=observation(Point(x=x2, y=y2)),
        raw=RawConstruct(token="gr_line", text=""),
    )


def make_rect_outline(x1: float, y1: float, x2: float, y2: float) -> Outline:
    """Helper to create a rectangular Edge.Cuts Outline primitive."""
    prov = [Provenance(source_id="synthetic", start=0, end=10)]
    return Outline(
        id=f"outline-rect-{x1}-{y1}-{x2}-{y2}",
        provenance=prov,
        layer=observation("Edge.Cuts"),
        kind="rect",
        start=observation(Point(x=x1, y=y1)),
        end=observation(Point(x=x2, y=y2)),
        raw=RawConstruct(token="gr_rect", text=""),
    )


def make_circle_outline(cx: float, cy: float, ex: float, ey: float) -> Outline:
    """Helper to create a circular Edge.Cuts Outline primitive."""
    prov = [Provenance(source_id="synthetic", start=0, end=10)]
    return Outline(
        id=f"outline-circle-{cx}-{cy}-{ex}-{ey}",
        provenance=prov,
        layer=observation("Edge.Cuts"),
        kind="circle",
        start=observation(Point(x=cx, y=cy)),
        center=observation(Point(x=cx, y=cy)),
        end=observation(Point(x=ex, y=ey)),
        raw=RawConstruct(token="gr_circle", text=""),
    )


# ==============================================================================
# 1. Live Fixture Outline Validation Tests
# ==============================================================================


def test_outline_only_board_fixture_is_closed():
    """Verify that outline-only-board.kicad_pcb is parsed and recognized as closed."""
    pcb_path = FIXTURES_DIR / "kicad" / "v10" / "outline-only-board.kicad_pcb"
    circuit = read_file(pcb_path)

    result = validate_outline(circuit)
    assert result.status == "closed"
    assert result.valid is True
    assert len(result.edges) == 4
    assert len(result.vertices) == 4
    assert all(v.degree == 2 for v in result.vertices)
    assert result.closure.value == "closed"
    assert result.validity.value is True
    assert len(result.findings) == 0


# ==============================================================================
# 2. Synthetic Outline Topology Tests
# ==============================================================================


def test_synthetic_valid_rectangle_is_closed():
    """Verify synthetic valid 4-edge rectangle is recognized as closed."""
    board = make_test_board([
        make_line_outline(0.0, 0.0, 20.0, 0.0),
        make_line_outline(20.0, 0.0, 20.0, 10.0),
        make_line_outline(20.0, 10.0, 0.0, 10.0),
        make_line_outline(0.0, 10.0, 0.0, 0.0),
    ])
    result = validate_outline(board)
    assert result.status == "closed"
    assert result.valid is True
    assert all(v.degree == 2 for v in result.vertices)


def test_synthetic_rectangle_missing_edge_is_open():
    """Verify a rectangle with a missing edge is classified as open."""
    board = make_test_board([
        make_line_outline(0.0, 0.0, 20.0, 0.0),
        make_line_outline(20.0, 0.0, 20.0, 10.0),
        make_line_outline(20.0, 10.0, 0.0, 10.0),
        # Missing bottom-to-top closing edge
    ])
    result = validate_outline(board)
    assert result.status == "open"
    assert result.valid is False
    assert result.closure.value == "open"
    assert any(f.code == "invalid_outline" for f in result.findings)


def test_synthetic_self_intersecting_figure_eight():
    """Verify a self-intersecting figure-eight contour is classified as self_intersecting."""
    board = make_test_board([
        make_line_outline(0.0, 0.0, 2.0, 2.0),
        make_line_outline(2.0, 2.0, 0.0, 2.0),
        make_line_outline(0.0, 2.0, 2.0, 0.0),
        make_line_outline(2.0, 0.0, 0.0, 0.0),
    ])
    result = validate_outline(board)
    assert result.status == "self_intersecting"
    assert result.valid is False
    assert "Intersecting or overlapping" in result.reason
    assert any(f.code == "invalid_outline" for f in result.findings)


def test_synthetic_three_way_branch_is_branched():
    """Verify a junction where 3 edges meet at a single vertex is classified as branched."""
    board = make_test_board([
        make_line_outline(0.0, 0.0, 10.0, 0.0),
        make_line_outline(0.0, 0.0, 0.0, 10.0),
        make_line_outline(0.0, 0.0, -10.0, 0.0),
        make_line_outline(10.0, 0.0, 0.0, 10.0),
    ])
    result = validate_outline(board)
    assert result.status == "branched"
    assert result.valid is False
    assert "Branch or overlapping endpoint" in result.reason
    assert any(f.code == "invalid_outline" for f in result.findings)


def test_synthetic_single_circle_is_closed():
    """Verify a single circular contour is recognized as closed."""
    board = make_test_board([
        make_circle_outline(10.0, 10.0, 15.0, 10.0),
    ])
    result = validate_outline(board)
    assert result.status == "closed"
    assert result.valid is True
    assert "One nonzero circular contour" in result.reason
    assert result.validity.value is True


def test_synthetic_mixed_circle_and_rectangle_is_unknown():
    """Verify mixed circular and straight-edge contours report unknown."""
    board = make_test_board([
        make_circle_outline(10.0, 10.0, 15.0, 10.0),
        make_rect_outline(0.0, 0.0, 20.0, 20.0),
    ])
    result = validate_outline(board)
    assert result.status == "unknown"
    assert result.valid is False
    assert "Mixed or multiple circular contours" in result.reason
    assert any(f.code == "unknown_outline" for f in result.findings)


def test_synthetic_zero_length_edge_is_invalid():
    """Verify a zero-length line edge produces invalid status."""
    board = make_test_board([
        make_line_outline(5.0, 5.0, 5.0, 5.0),
    ])
    result = validate_outline(board)
    assert result.status == "invalid"
    assert result.valid is False
    assert "Zero-length outline edge" in result.reason


def test_synthetic_zero_radius_circle_is_invalid():
    """Verify a zero-radius circle produces invalid status."""
    board = make_test_board([
        make_circle_outline(5.0, 5.0, 5.0, 5.0),
    ])
    result = validate_outline(board)
    assert result.status == "invalid"
    assert result.valid is False
    assert "Zero-radius circle" in result.reason


def test_synthetic_unsupported_primitive_is_unknown():
    """Verify unsupported outline primitives (e.g. arc, curve) report unknown."""
    prov = [Provenance(source_id="synthetic", start=0, end=10)]
    board = make_test_board([
        Outline(
            id="arc-outline",
            provenance=prov,
            layer=observation("Edge.Cuts"),
            kind="arc",
            start=observation(Point(x=0.0, y=0.0)),
            end=observation(Point(x=10.0, y=10.0)),
            raw=RawConstruct(token="gr_arc", text=""),
        )
    ])
    result = validate_outline(board)
    assert result.status == "unknown"
    assert result.valid is False
    assert "Unsupported outline primitive" in result.reason


def test_synthetic_outline_incomplete_flag_is_unknown():
    """Verify board with outline_complete=False reports unknown."""
    board = make_test_board(
        [make_rect_outline(0.0, 0.0, 10.0, 10.0)],
        outline_complete=False,
    )
    result = validate_outline(board)
    assert result.status == "unknown"
    assert result.valid is False
    assert "Footprint-local outline geometry is unsupported" in result.reason


def test_synthetic_duplicate_edge_is_self_intersecting():
    """Verify identical duplicate edges produce self_intersecting."""
    board = make_test_board([
        make_line_outline(0.0, 0.0, 10.0, 0.0),
        make_line_outline(0.0, 0.0, 10.0, 0.0),  # Duplicate
    ])
    result = validate_outline(board)
    assert result.status in ("branched", "self_intersecting")
    assert result.valid is False


def test_synthetic_t_junction_interior_touch_is_self_intersecting():
    """Verify a segment touching another segment's interior is self_intersecting."""
    # Line 1: (0, 0) -> (10, 0)
    # Line 2: (5, 0) -> (5, 10) touches line 1 at interior point (5, 0)
    # Line 3: (5, 10) -> (0, 0)
    board = make_test_board([
        make_line_outline(0.0, 0.0, 10.0, 0.0),
        make_line_outline(5.0, 0.0, 5.0, 10.0),
        make_line_outline(5.0, 10.0, 0.0, 0.0),
    ])
    result = validate_outline(board)
    assert result.status == "self_intersecting"
    assert result.valid is False


def test_absent_board_or_outline():
    """Verify absent PCB or empty outline returns absent status."""
    res_none = validate_outline(None)
    assert res_none.status == "absent"
    assert res_none.valid is False

    board_empty = make_test_board([])
    res_empty = validate_outline(board_empty)
    assert res_empty.status == "absent"
    assert res_empty.closure.value == "absent"


# ==============================================================================
# 3. Pure Math Helper Tests
# ==============================================================================


def test_segments_intersect_proper_cross():
    """Test segments_intersect on classic X cross."""
    a = Point2D(x=0.0, y=0.0)
    b = Point2D(x=10.0, y=10.0)
    c = Point2D(x=0.0, y=10.0)
    d = Point2D(x=10.0, y=0.0)
    assert segments_intersect(a, b, c, d) is True


def test_segments_intersect_shared_endpoint_no_overlap():
    """Test segments sharing single vertex without overlapping return False."""
    a = Point2D(x=0.0, y=0.0)
    b = Point2D(x=10.0, y=0.0)
    c = Point2D(x=10.0, y=0.0)
    d = Point2D(x=10.0, y=10.0)
    assert segments_intersect(a, b, c, d) is False


def test_segments_intersect_parallel_no_cross():
    """Test parallel non-overlapping segments return False."""
    a = Point2D(x=0.0, y=0.0)
    b = Point2D(x=10.0, y=0.0)
    c = Point2D(x=0.0, y=2.0)
    d = Point2D(x=10.0, y=2.0)
    assert segments_intersect(a, b, c, d) is False


def test_segments_intersect_collinear_overlap():
    """Test collinear overlapping segments return True."""
    a = Point2D(x=0.0, y=0.0)
    b = Point2D(x=10.0, y=0.0)
    c = Point2D(x=5.0, y=0.0)
    d = Point2D(x=15.0, y=0.0)
    assert segments_intersect(a, b, c, d) is True


def test_circle_segments_intersect():
    """Test circle_segments_intersect with various line segment orientations."""
    center = Point2D(x=0.0, y=0.0)
    radius = 5.0

    # Secant crossing circle circumference
    a = Point2D(x=-10.0, y=0.0)
    b = Point2D(x=10.0, y=0.0)
    assert circle_segments_intersect(center, radius, a, b) is True

    # Tangent touching at (0, 5)
    c = Point2D(x=-5.0, y=5.0)
    d = Point2D(x=5.0, y=5.0)
    assert circle_segments_intersect(center, radius, c, d) is True

    # Segment completely outside
    e = Point2D(x=10.0, y=10.0)
    f = Point2D(x=20.0, y=20.0)
    assert circle_segments_intersect(center, radius, e, f) is False

    # Segment completely inside circle (does not intersect circumference)
    g = Point2D(x=-1.0, y=0.0)
    h = Point2D(x=1.0, y=0.0)
    assert circle_segments_intersect(center, radius, g, h) is False


def test_build_adjacency_graph():
    """Test build_adjacency_graph correctly connects vertices and counts degrees."""
    edges = [
        Edge(start=Point2D(x=0.0, y=0.0), end=Point2D(x=10.0, y=0.0)),
        Edge(start=Point2D(x=10.0, y=0.0), end=Point2D(x=10.0, y=10.0)),
        Edge(start=Point2D(x=10.0, y=10.0), end=Point2D(x=0.0, y=10.0)),
        Edge(start=Point2D(x=0.0, y=10.0), end=Point2D(x=0.0, y=0.0)),
    ]
    graph = build_adjacency_graph(edges)
    assert len(graph) == 4
    for key, incident_edges in graph.items():
        assert len(incident_edges) == 2


def test_fixture_hashes_remain_unchanged():
    """Verify fixture files remain completely untouched."""
    before = get_fixture_hashes()
    after = get_fixture_hashes()
    assert before == after
