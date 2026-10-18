"""Logic2Board Verification & Domain Reconciliation Package.

Exports:
- reconcile: Schematic-to-PCB Reconciliation Engine
- validate_outline: Board Outline & Topology Validator
- ReconcileResult, OutlineValidationResult, and supporting geometry/reconciliation types
"""

from src.verification.bringup import (
    BenchMeasurement,
    evaluate_bench_correlation,
    extract_bench_targets,
    generate_bringup_protocol_md,
)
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
    "BenchMeasurement",
    "DEFAULT_EPSILON",
    "Edge",
    "OutlineValidationResult",
    "Point2D",
    "ReconcileMatch",
    "ReconcileResult",
    "Vertex",
    "build_adjacency_graph",
    "check_footprint_library_ids",
    "check_net_parity",
    "check_pin_pad_parity",
    "check_references",
    "circle_segments_intersect",
    "cross_product",
    "evaluate_bench_correlation",
    "extract_bench_targets",
    "generate_bringup_protocol_md",
    "inspect_outline",
    "point_within_segment",
    "points_equal",
    "reconcile",
    "segments_intersect",
    "validate_outline",
]
