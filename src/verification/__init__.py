"""Logic2Board Verification & Domain Reconciliation Package.

Exports:
- reconcile: Schematic-to-PCB Reconciliation Engine
- validate_outline: Board Outline & Topology Validator
- ReconcileResult, OutlineValidationResult, and supporting geometry/reconciliation types
"""

from src.verification.geometry import (
    DEFAULT_EPSILON,
    Edge,
    OutlineValidationResult,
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
from src.verification.reconcile import (
    ReconcileMatch,
    ReconcileResult,
    check_footprint_library_ids,
    check_net_parity,
    check_pin_pad_parity,
    check_references,
    reconcile,
)

__all__ = [
    "reconcile",
    "check_references",
    "check_footprint_library_ids",
    "check_pin_pad_parity",
    "check_net_parity",
    "ReconcileResult",
    "ReconcileMatch",
    "validate_outline",
    "inspect_outline",
    "OutlineValidationResult",
    "Point2D",
    "Vertex",
    "Edge",
    "segments_intersect",
    "circle_segments_intersect",
    "build_adjacency_graph",
    "cross_product",
    "point_within_segment",
    "points_equal",
    "DEFAULT_EPSILON",
]
