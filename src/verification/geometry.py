"""Board Outline & Geometric Topology Verification Engine.

Performs closed-loop topological validation on PCB edge cutouts (Edge.Cuts layer).
Builds an adjacency graph of line, rect, and circle primitives, calculates 2D
cross-products to detect intersecting or overlapping edges, and proves that
contours form closed, non-branching polygons (every vertex has degree = 2)
without relying on KiCad's DRC.

Pure Python implementation with no external geometry dependencies.
"""

from __future__ import annotations

import math
from typing import Any, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field

from src.models.ir import Board, Circuit, Finding, Observation, Point, Provenance
from src.models.maturity import MaturityState


class Point2D(BaseModel):
    """2D coordinate point for geometric calculations."""

    model_config = ConfigDict(populate_by_name=True)

    x: float = Field(description="X coordinate in mm")
    y: float = Field(description="Y coordinate in mm")


class Vertex(BaseModel):
    """Adjacency graph vertex representing a polygon corner or junction."""

    model_config = ConfigDict(populate_by_name=True)

    x: float = Field(description="Vertex X coordinate in mm")
    y: float = Field(description="Vertex Y coordinate in mm")
    degree: int = Field(default=0, description="Number of edges incident on this vertex")


class Edge(BaseModel):
    """Directed or undirected outline boundary edge segment."""

    model_config = ConfigDict(populate_by_name=True)

    start: Point2D = Field(description="Edge start coordinate")
    end: Point2D = Field(description="Edge end coordinate")
    kind: str = Field(default="line", description="Primitive kind (line, segment, rect)")
    layer: str = Field(default="Edge.Cuts", description="EDA layer name")


class OutlineValidationResult(BaseModel):
    """Topological validation verdict and geometric breakdown of PCB outline."""

    model_config = ConfigDict(populate_by_name=True)

    status: Literal[
        "closed",
        "open",
        "branched",
        "self_intersecting",
        "invalid",
        "absent",
        "unknown",
    ] = Field(
        description="Topological contour state",
    )
    valid: bool = Field(
        default=False,
        description="Whether outline is closed, non-intersecting, and fully valid",
    )
    reason: str = Field(
        default="",
        description="Descriptive explanation of the outline topology verdict",
    )
    edges: list[Edge] = Field(
        default_factory=list,
        description="Extracted linear edge segments",
    )
    vertices: list[Vertex] = Field(
        default_factory=list,
        description="Topological vertices and their connection degrees",
    )
    findings: list[Finding] = Field(
        default_factory=list,
        description="Audit findings generated from outline defects",
    )
    presence: Optional[Observation[Optional[bool]]] = Field(
        default=None,
        description="Observation of outline geometry existence",
    )
    closure: Optional[Observation[Optional[str]]] = Field(
        default=None,
        description="Observation of contour closure (closed, open, absent, invalid)",
    )
    validity: Optional[Observation[Optional[bool]]] = Field(
        default=None,
        description="Observation of geometric validity",
    )


# ==============================================================================
# Pure Math & Geometry Helpers
# ==============================================================================

DEFAULT_EPSILON = 1e-9


def points_equal(a: Point2D, b: Point2D, eps: float = DEFAULT_EPSILON) -> bool:
    """Check if two points are identical within epsilon tolerance."""
    return abs(a.x - b.x) <= eps and abs(a.y - b.y) <= eps


def cross_product(a: Point2D, b: Point2D, c: Point2D) -> float:
    """Calculate 2D cross product of vectors AB and AC.
    
    Positive: C is to the left of directed segment AB.
    Negative: C is to the right of directed segment AB.
    Zero (within eps): A, B, and C are collinear.
    """
    return (b.x - a.x) * (c.y - a.y) - (b.y - a.y) * (c.x - a.x)


def point_within_segment(a: Point2D, b: Point2D, p: Point2D, eps: float = DEFAULT_EPSILON) -> bool:
    """Check if point p lies collinear and within the bounding box of segment AB."""
    cp = cross_product(a, b, p)
    if abs(cp) > eps:
        return False
    in_x = min(a.x, b.x) - eps <= p.x <= max(a.x, b.x) + eps
    in_y = min(a.y, b.y) - eps <= p.y <= max(a.y, b.y) + eps
    return in_x and in_y


def segments_intersect(
    a: Point2D,
    b: Point2D,
    c: Point2D,
    d: Point2D,
    eps: float = DEFAULT_EPSILON,
) -> bool:
    """Check if segment AB and segment CD intersect, overlap, or touch improperly.
    
    Returns True for:
    - Proper interior crossings (X pattern)
    - Collinear overlapping segments or duplicate edges
    - T-junctions where an endpoint of one segment touches the interior of another
    
    Returns False when segments only cleanly meet at a shared endpoint vertex.
    """
    # Count shared endpoints
    shared_a = points_equal(a, c, eps) or points_equal(a, d, eps)
    shared_b = points_equal(b, c, eps) or points_equal(b, d, eps)
    shared_count = (1 if shared_a else 0) + (1 if shared_b else 0)

    if shared_count == 2:
        # Identical or reversed duplicate edge
        return True

    if shared_count == 1:
        # Segments share a single vertex. Check if they overlap collinear in the same direction.
        # If so, one segment's non-shared endpoint lies inside the other segment.
        non_shared_cd = d if (points_equal(a, c, eps) or points_equal(b, c, eps)) else c
        non_shared_ab = b if (points_equal(a, c, eps) or points_equal(a, d, eps)) else a

        if point_within_segment(a, b, non_shared_cd, eps) and not points_equal(non_shared_cd, a, eps) and not points_equal(non_shared_cd, b, eps):
            return True
        if point_within_segment(c, d, non_shared_ab, eps) and not points_equal(non_shared_ab, c, eps) and not points_equal(non_shared_ab, d, eps):
            return True
        return False

    # shared_count == 0: no shared endpoints
    cp_ab_c = cross_product(a, b, c)
    cp_ab_d = cross_product(a, b, d)
    cp_cd_a = cross_product(c, d, a)
    cp_cd_b = cross_product(c, d, b)

    proper = (cp_ab_c * cp_ab_d < -eps) and (cp_cd_a * cp_cd_b < -eps)
    if proper:
        return True

    touching = (
        point_within_segment(a, b, c, eps)
        or point_within_segment(a, b, d, eps)
        or point_within_segment(c, d, a, eps)
        or point_within_segment(c, d, b, eps)
    )
    return touching


def circle_segments_intersect(
    center: Point2D,
    radius: float,
    a: Point2D,
    b: Point2D,
    eps: float = DEFAULT_EPSILON,
) -> bool:
    """Check if a line segment AB intersects or penetrates a circle circumference."""
    dx = b.x - a.x
    dy = b.y - a.y
    fx = a.x - center.x
    fy = a.y - center.y

    A = dx * dx + dy * dy
    if A < eps:
        # Point segment
        return abs(math.hypot(fx, fy) - radius) <= eps

    B = 2.0 * (fx * dx + fy * dy)
    C = fx * fx + fy * fy - radius * radius

    disc = B * B - 4.0 * A * C
    if disc < -eps:
        return False
    if abs(disc) <= eps:
        t = -B / (2.0 * A)
        return -eps <= t <= 1.0 + eps

    sqrt_disc = math.sqrt(max(0.0, disc))
    t1 = (-B - sqrt_disc) / (2.0 * A)
    t2 = (-B + sqrt_disc) / (2.0 * A)

    if (-eps <= t1 <= 1.0 + eps) or (-eps <= t2 <= 1.0 + eps):
        return True
    return False


def _canonicalize_point(
    p: Point2D,
    canonical_list: list[Point2D],
    eps: float = DEFAULT_EPSILON,
) -> Point2D:
    """Return an existing canonical point if within eps, or register p."""
    for c in canonical_list:
        if points_equal(p, c, eps):
            return c
    canonical_list.append(p)
    return p


def build_adjacency_graph(
    edges: list[Edge],
    eps: float = DEFAULT_EPSILON,
) -> dict[str, list[int]]:
    """Build a vertex-to-edge index adjacency graph from a list of edges."""
    canonical_vertices: list[Point2D] = []
    adjacency: dict[str, list[int]] = {}

    for idx, edge in enumerate(edges):
        c_start = _canonicalize_point(edge.start, canonical_vertices, eps)
        c_end = _canonicalize_point(edge.end, canonical_vertices, eps)

        for pt in (c_start, c_end):
            key = f"{pt.x:.8f},{pt.y:.8f}"
            adjacency.setdefault(key, []).append(idx)

    return adjacency


# ==============================================================================
# Public Verification Engine
# ==============================================================================


def validate_outline(
    target: Circuit | Board | None,
    eps: float = DEFAULT_EPSILON,
) -> OutlineValidationResult:
    """Perform topological validation on PCB edge cutouts (Edge.Cuts layer).
    
    Proves that contours form closed, non-branching polygons (every vertex degree = 2)
    without relying on KiCad DRC.
    """
    if target is None:
        return _make_absent_result("No readable PCB supplied")

    board: Optional[Board] = target.board if isinstance(target, Circuit) else target
    if board is None:
        return _make_absent_result("No readable PCB supplied")

    prov = board.provenance
    items = board.outline or []

    if not board.outline_complete:
        return _make_result(
            status="unknown",
            valid=False,
            reason="Footprint-local outline geometry is unsupported",
            presence=True if items else None,
            closure=None,
            validity=None,
            state="unknown",
            prov=prov,
            board_id=board.id,
        )

    if not items:
        return _make_result(
            status="absent",
            valid=False,
            reason="No outline geometry",
            presence=False,
            closure="absent",
            validity=False,
            state="verified",
            prov=prov,
            board_id=board.id,
        )

    # Check for unsupported primitives
    if any(
        getattr(i, "geometry_supported", None) is False
        or i.kind not in ("line", "segment", "rect", "circle")
        for i in items
    ):
        return _make_result(
            status="unknown",
            valid=False,
            reason="Unsupported outline primitive",
            presence=True,
            closure=None,
            validity=None,
            state="unknown",
            prov=prov,
            board_id=board.id,
        )

    # Circular contours
    if any(i.kind == "circle" for i in items):
        if len(items) != 1:
            return _make_result(
                status="unknown",
                valid=False,
                reason="Mixed or multiple circular contours need native validation",
                presence=True,
                closure=None,
                validity=None,
                state="unknown",
                prov=prov,
                board_id=board.id,
            )

        c_item = items[0]
        center = c_item.center.value if c_item.center else None
        end = c_item.end.value if c_item.end else None
        if not center or not end:
            return _make_result(
                status="unknown",
                valid=False,
                reason="Missing circle geometry",
                presence=True,
                closure=None,
                validity=None,
                state="unknown",
                prov=prov,
                board_id=board.id,
            )

        p_center = Point2D(x=center.x, y=center.y)
        p_end = Point2D(x=end.x, y=end.y)
        if points_equal(p_center, p_end, eps):
            return _make_result(
                status="invalid",
                valid=False,
                reason="Zero-radius circle",
                presence=True,
                closure="invalid",
                validity=False,
                state="verified",
                prov=prov,
                board_id=board.id,
            )

        # Single valid circular contour
        radius = math.hypot(p_end.x - p_center.x, p_end.y - p_end.y)
        # Model circle vertices/edges symbolically
        circle_edge = Edge(start=p_center, end=p_end, kind="circle", layer="Edge.Cuts")
        circle_vertex = Vertex(x=p_center.x, y=p_center.y, degree=2)
        return _make_result(
            status="closed",
            valid=True,
            reason="One nonzero circular contour",
            presence=True,
            closure="closed",
            validity=True,
            state="verified",
            prov=prov,
            edges=[circle_edge],
            vertices=[circle_vertex],
            board_id=board.id,
        )

    # Convert linear primitives (line, segment, rect) to Edges
    edges: list[Edge] = []
    for item in items:
        a = item.start.value if item.start else None
        b = item.end.value if item.end else None
        if not a or not b:
            return _make_result(
                status="unknown",
                valid=False,
                reason="Missing outline coordinates",
                presence=True,
                closure=None,
                validity=None,
                state="unknown",
                prov=prov,
                board_id=board.id,
            )

        p1 = Point2D(x=a.x, y=a.y)
        p2 = Point2D(x=b.x, y=b.y)
        if item.kind == "rect":
            c1 = Point2D(x=p2.x, y=p1.y)
            c2 = Point2D(x=p1.x, y=p2.y)
            edges.extend([
                Edge(start=p1, end=c1, kind="rect", layer="Edge.Cuts"),
                Edge(start=c1, end=p2, kind="rect", layer="Edge.Cuts"),
                Edge(start=p2, end=c2, kind="rect", layer="Edge.Cuts"),
                Edge(start=c2, end=p1, kind="rect", layer="Edge.Cuts"),
            ])
        else:
            edges.append(Edge(start=p1, end=p2, kind="line", layer="Edge.Cuts"))

    if len(edges) > 2000:
        return _make_result(
            status="unknown",
            valid=False,
            reason="Outline exceeds intersection-check limit",
            presence=True,
            closure=None,
            validity=None,
            state="unknown",
            prov=prov,
            board_id=board.id,
        )

    # Zero-length edge check
    if any(points_equal(e.start, e.end, eps) for e in edges):
        return _make_result(
            status="invalid",
            valid=False,
            reason="Zero-length outline edge",
            presence=True,
            closure="invalid",
            validity=False,
            state="verified",
            prov=prov,
            edges=edges,
            board_id=board.id,
        )

    # Adjacency graph construction
    canonical_pts: list[Point2D] = []
    for e in edges:
        _canonicalize_point(e.start, canonical_pts, eps)
        _canonicalize_point(e.end, canonical_pts, eps)

    adjacency = build_adjacency_graph(edges, eps)

    # Check for branches or degree > 2 junctions
    if any(len(lst) > 2 for lst in adjacency.values()):
        vertices = [
            Vertex(x=pt.x, y=pt.y, degree=len(adjacency.get(f"{pt.x:.8f},{pt.y:.8f}", [])))
            for pt in canonical_pts
        ]
        return _make_result(
            status="branched",
            valid=False,
            reason="Branch or overlapping endpoint",
            presence=True,
            closure="invalid",
            validity=False,
            state="verified",
            prov=prov,
            edges=edges,
            vertices=vertices,
            board_id=board.id,
        )

    # Pairwise segment intersection check
    for i in range(len(edges)):
        for j in range(i + 1, len(edges)):
            if segments_intersect(edges[i].start, edges[i].end, edges[j].start, edges[j].end, eps):
                vertices = [
                    Vertex(x=pt.x, y=pt.y, degree=len(adjacency.get(f"{pt.x:.8f},{pt.y:.8f}", [])))
                    for pt in canonical_pts
                ]
                return _make_result(
                    status="self_intersecting",
                    valid=False,
                    reason="Intersecting or overlapping outline edges",
                    presence=True,
                    closure="invalid",
                    validity=False,
                    state="verified",
                    prov=prov,
                    edges=edges,
                    vertices=vertices,
                    board_id=board.id,
                )

    # Check closure (every vertex must have degree exactly 2)
    vertices = [
        Vertex(x=pt.x, y=pt.y, degree=len(adjacency.get(f"{pt.x:.8f},{pt.y:.8f}", [])))
        for pt in canonical_pts
    ]

    if any(len(lst) != 2 for lst in adjacency.values()):
        return _make_result(
            status="open",
            valid=False,
            reason="Endpoints do not join exactly; no tolerance is guessed",
            presence=True,
            closure="open",
            validity=False,
            state="verified",
            prov=prov,
            edges=edges,
            vertices=vertices,
            board_id=board.id,
        )

    # All checks passed: closed, non-intersecting, degree-2 polygon
    return _make_result(
        status="closed",
        valid=True,
        reason="Nonintersecting closed straight-edge contours; no native DRC claim",
        presence=True,
        closure="closed",
        validity=True,
        state="verified",
        prov=prov,
        edges=edges,
        vertices=vertices,
        board_id=board.id,
    )


def _make_absent_result(reason: str) -> OutlineValidationResult:
    """Helper to return an absent result."""
    return OutlineValidationResult(
        status="absent",
        valid=False,
        reason=reason,
        presence=Observation[Optional[bool]](value=False, state=MaturityState.VERIFIED),
        closure=Observation[Optional[str]](value="absent", state=MaturityState.VERIFIED),
        validity=Observation[Optional[bool]](value=False, state=MaturityState.VERIFIED),
        findings=[
            Finding(
                code="missing_board",
                state=MaturityState.UNKNOWN,
                severity="warning",
                message=reason,
                action="Supply a supported PCB file.",
            )
        ],
    )


def _make_result(
    status: Literal["closed", "open", "branched", "self_intersecting", "invalid", "absent", "unknown"],
    valid: bool,
    reason: str,
    presence: Optional[bool],
    closure: Optional[str],
    validity: Optional[bool],
    state: str,
    prov: list[Provenance],
    edges: Optional[list[Edge]] = None,
    vertices: Optional[list[Vertex]] = None,
    board_id: str = "board",
) -> OutlineValidationResult:
    """Helper to construct OutlineValidationResult with proper observations and findings."""
    mat_state = MaturityState(state)
    obs_presence = Observation[Optional[bool]](value=presence, state=mat_state, provenance=prov)
    obs_closure = Observation[Optional[str]](value=closure, state=mat_state, provenance=prov)
    obs_validity = Observation[Optional[bool]](value=validity, state=mat_state, provenance=prov)

    findings: list[Finding] = []
    if validity is False:
        findings.append(
            Finding(
                code="invalid_outline",
                state=MaturityState.BLOCKED,
                severity="error",
                message=reason,
                action="Create or repair the outline in KiCad.",
                entities=[board_id],
                provenance=prov,
            )
        )
    elif validity is None:
        findings.append(
            Finding(
                code="unknown_outline",
                state=MaturityState.UNKNOWN,
                severity="warning",
                message=reason,
                action="Validate the outline in KiCad or add supported geometry evidence.",
                entities=[board_id],
                provenance=prov,
            )
        )

    return OutlineValidationResult(
        status=status,
        valid=valid,
        reason=reason,
        edges=edges or [],
        vertices=vertices or [],
        findings=findings,
        presence=obs_presence,
        closure=obs_closure,
        validity=obs_validity,
    )


# Legacy inspection adapter
inspect_outline = validate_outline
