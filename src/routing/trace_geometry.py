"""Trace Geometry & High-Speed Differential Pair Analysis Engine.

Analyzes PCB routing primitives (Track and Via) from the circuit IR to compute:
- Per-net routing lengths, segment counts, via counts, and layer distributions
- Total board trace lengths and per-layer routing utilization
- Layer transitions through physical vias
- High-speed differential pair skew calculations (absolute and percentage)
- Heuristic candidate detection for impedance-controlled transmission lines
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Literal, Optional, Union
from pydantic import BaseModel, ConfigDict, Field

from src.kicad.reader import read_file
from src.models.ir import Board, Circuit, Point, Track, Via


class NetLength(BaseModel):
    """Routing metrics for an individual circuit net."""

    model_config = ConfigDict(populate_by_name=True)

    net_name: str = Field(alias="netName", description="Net identifier")
    total_length_mm: float = Field(alias="totalLengthMm", description="Total routed length in millimeters")
    segments: int = Field(default=0, description="Total number of track segments")
    vias: int = Field(default=0, description="Number of through-hole or micro vias on this net")
    layer_transitions: int = Field(
        default=0,
        alias="layerTransitions",
        description="Number of layer switches across vias or junctions",
    )
    per_layer: dict[str, float] = Field(
        default_factory=dict,
        alias="perLayer",
        description="Routed length breakdown per copper layer in millimeters",
    )


class NetLengthReport(BaseModel):
    """Aggregate routing length and layer distribution report across all board nets."""

    model_config = ConfigDict(populate_by_name=True)

    nets: dict[str, NetLength] = Field(description="Dictionary mapping net names to NetLength metrics")
    total_length_mm: float = Field(alias="totalLengthMm", description="Total routed copper trace length in millimeters")
    per_layer: dict[str, float] = Field(
        default_factory=dict,
        alias="perLayer",
        description="Total routed length across each copper layer in millimeters",
    )


class DifferentialPairReport(BaseModel):
    """Skew analysis and length matching report for a differential net pair."""

    model_config = ConfigDict(populate_by_name=True)

    positive_net: str = Field(alias="positiveNet", description="Positive net identifier (e.g. D+, TX_P)")
    negative_net: str = Field(alias="negativeNet", description="Negative net identifier (e.g. D-, TX_N)")
    pos_length_mm: float = Field(alias="posLengthMm", description="Routed length of positive net in millimeters")
    neg_length_mm: float = Field(alias="negLengthMm", description="Routed length of negative net in millimeters")
    skew_mm: float = Field(alias="skewMm", description="Absolute length difference between pair nets in millimeters")
    skew_percent: float = Field(
        alias="skewPercent",
        description="Length mismatch expressed as percentage of average pair length",
    )
    status: Literal["matched", "warning", "fail"] = Field(
        description="Pair matching status based on configurable tolerance",
    )
    tolerance_mm: float = Field(
        default=0.1,
        alias="toleranceMm",
        description="Length matching tolerance threshold in millimeters",
    )


def calculate_segment_length(start: Point, end: Point) -> float:
    """Calculate Euclidean distance in millimeters between two points."""
    dx = end.x - start.x
    dy = end.y - start.y
    return math.hypot(dx, dy)


def calculate_arc_length(start: Point, mid: Point, end: Point) -> float:
    """Calculate circular arc length in millimeters through three points (start, mid, end)."""
    ax, ay = start.x, start.y
    bx, by = mid.x, mid.y
    cx, cy = end.x, end.y

    # Check for coincident endpoints
    chord = math.hypot(cx - ax, cy - ay)
    if chord < 1e-9:
        return 0.0

    # Determinant to test collinearity and compute circumcenter
    d = 2.0 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(d) < 1e-9:
        # Collinear: sum of distances A->B and B->C
        return math.hypot(bx - ax, by - ay) + math.hypot(cx - bx, cy - by)

    # Circumcenter (ux, uy)
    ux = ((ax * ax + ay * ay) * (by - cy) + (bx * bx + by * by) * (cy - ay) + (cx * cx + cy * cy) * (ay - by)) / d
    uy = ((ax * ax + ay * ay) * (cx - bx) + (bx * bx + by * by) * (ax - cx) + (cx * cx + cy * cy) * (bx - ax)) / d

    radius = math.hypot(ax - ux, ay - uy)

    # Angles from center
    theta_a = math.atan2(ay - uy, ax - ux)
    theta_b = math.atan2(by - uy, bx - ux)
    theta_c = math.atan2(cy - uy, cx - ux)

    # Directed angle sweep from A to C via B
    alpha = (theta_b - theta_a) % (2.0 * math.pi)
    beta = (theta_c - theta_a) % (2.0 * math.pi)

    if alpha < beta:
        sweep = beta
    else:
        sweep = 2.0 * math.pi - beta

    return radius * sweep


def _extract_board(source: Union[Circuit, Board, Path, str]) -> Optional[Board]:
    """Helper to extract or read a Board model from various input formats."""
    if isinstance(source, Circuit):
        return source.board
    if isinstance(source, Board):
        return source
    if isinstance(source, (Path, str)):
        parsed = read_file(source)
        return parsed.board
    return None


def analyze_net_lengths(circuit: Union[Circuit, Board, Path, str]) -> NetLengthReport:
    """Analyze all tracks and vias on the board to compute comprehensive routing metrics.

    Args:
        circuit: Circuit, Board, or file path to KiCad PCB.

    Returns:
        NetLengthReport containing per-net metrics and overall board layer distribution.
    """
    board = _extract_board(circuit)
    if not board:
        return NetLengthReport(nets={}, total_length_mm=0.0, per_layer={})

    net_lengths: dict[str, NetLength] = {}
    total_board_length = 0.0
    total_per_layer: dict[str, float] = {}

    def get_or_create_net(name: str) -> NetLength:
        if name not in net_lengths:
            net_lengths[name] = NetLength(
                net_name=name,
                total_length_mm=0.0,
                segments=0,
                vias=0,
                layer_transitions=0,
                per_layer={},
            )
        return net_lengths[name]

    # Process all track segments and arcs
    for track in board.tracks:
        net_val = track.net.value if track.net and track.net.value else ""
        if not net_val:
            continue

        layer_val = track.layer.value if track.layer and track.layer.value else "unknown"
        start_pt = track.start.value if track.start else None
        end_pt = track.end.value if track.end else None

        if not start_pt or not end_pt:
            continue

        if track.kind == "arc" and track.mid and track.mid.value:
            length = calculate_arc_length(start_pt, track.mid.value, end_pt)
        else:
            length = calculate_segment_length(start_pt, end_pt)

        length = round(length, 6)

        entry = get_or_create_net(net_val)
        entry.total_length_mm = round(entry.total_length_mm + length, 6)
        entry.segments += 1
        entry.per_layer[layer_val] = round(entry.per_layer.get(layer_val, 0.0) + length, 6)

        total_board_length = round(total_board_length + length, 6)
        total_per_layer[layer_val] = round(total_per_layer.get(layer_val, 0.0) + length, 6)

    # Process all vias
    for via in board.vias:
        net_val = via.net.value if via.net and via.net.value else ""
        if not net_val:
            continue

        entry = get_or_create_net(net_val)
        entry.vias += 1

        # Count layer transitions through via
        layers = via.layers.value if via.layers and via.layers.value else []
        trans = max(1, len(layers) - 1) if layers else 1
        entry.layer_transitions += trans

    # Clean up floating point representation to 4 decimal places
    for entry in net_lengths.values():
        entry.total_length_mm = round(entry.total_length_mm, 4)
        entry.per_layer = {k: round(v, 4) for k, v in entry.per_layer.items()}
        # If net has tracks on multiple layers but 0 vias recorded, count layer count - 1
        if entry.layer_transitions == 0 and len(entry.per_layer) > 1:
            entry.layer_transitions = len(entry.per_layer) - 1

    total_per_layer = {k: round(v, 4) for k, v in total_per_layer.items()}
    total_board_length = round(total_board_length, 4)

    return NetLengthReport(
        nets=net_lengths,
        total_length_mm=total_board_length,
        per_layer=total_per_layer,
    )


def analyze_differential_pairs(
    circuit: Union[Circuit, Board, Path, str],
    pairs: list[tuple[str, str]],
    tolerance_mm: float = 0.1,
) -> list[DifferentialPairReport]:
    """Analyze skew and length parity between differential pair nets.

    Args:
        circuit: Circuit, Board, or file path.
        pairs: List of (positive_net, negative_net) tuples to evaluate.
        tolerance_mm: Allowed length mismatch tolerance in millimeters (default: 0.1mm).

    Returns:
        List of DifferentialPairReport containing lengths, skew, skew percentage, and status.
    """
    report = analyze_net_lengths(circuit)
    results: list[DifferentialPairReport] = []

    for pos_net, neg_net in pairs:
        pos_entry = report.nets.get(pos_net)
        neg_entry = report.nets.get(neg_net)

        pos_len = pos_entry.total_length_mm if pos_entry else 0.0
        neg_len = neg_entry.total_length_mm if neg_entry else 0.0

        skew = round(abs(pos_len - neg_len), 4)
        avg_len = (pos_len + neg_len) / 2.0
        skew_pct = round((skew / avg_len * 100.0), 3) if avg_len > 0.0 else 0.0

        if skew <= tolerance_mm:
            status = "matched"
        elif skew <= tolerance_mm * 1.5:
            status = "warning"
        else:
            status = "fail"

        results.append(
            DifferentialPairReport(
                positive_net=pos_net,
                negative_net=neg_net,
                pos_length_mm=pos_len,
                neg_length_mm=neg_len,
                skew_mm=skew,
                skew_percent=skew_pct,
                status=status,
                tolerance_mm=tolerance_mm,
            )
        )

    return results


def find_impedance_controlled_nets(
    circuit: Union[Circuit, Board, Path, str],
    min_length_mm: float = 10.0,
) -> list[str]:
    """Heuristic identification of nets requiring controlled impedance routing.

    Identifies signal nets whose total routed length exceeds the critical electrical
    threshold where transmission line effects (reflections, ringing, rise-time degradation)
    become significant.

    Args:
        circuit: Circuit, Board, or PCB file path.
        min_length_mm: Minimum routed length threshold in millimeters (default: 10.0mm).

    Returns:
        List of candidate net names sorted in descending order of routed length.
    """
    report = analyze_net_lengths(circuit)
    candidates: list[tuple[str, float]] = []

    # Ignore obvious power/ground nets
    power_rail_patterns = {"gnd", "ground", "vcc", "vdd", "vss", "+3v3", "+5v", "+12v", "p3v3", "p5v"}

    for name, net_metric in report.nets.items():
        lower_name = name.lower()
        if any(p in lower_name for p in power_rail_patterns):
            continue
        if net_metric.total_length_mm >= min_length_mm:
            candidates.append((name, net_metric.total_length_mm))

    # Sort descending by length
    candidates.sort(key=lambda x: x[1], reverse=True)
    return [name for name, _ in candidates]
