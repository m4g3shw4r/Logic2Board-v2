"""Quantity measurers.

Each entry maps a quantity name (matching a fact's `payload.quantity`) to a
function that measures it from the board.

Scope is decided by signature:
    net-level   f(board, net) -> value | None
    board-level f(board)      -> value | None

A measurer that can't measure returns None; the reviewer skips the check.
"""
from __future__ import annotations

import math
from typing import Any, Callable

from .board_ir import Board, Net


NetMeasurer = Callable[[Board, Net], Any]
BoardMeasurer = Callable[[Board], Any]


# ---------------------------------------------------------------- net-level

def _min_trace_width_mil(board: Board, net: Net) -> float | None:
    tracks = board.tracks_of_net(net.name)
    if not tracks:
        return None
    return min(t.width_mil for t in tracks)


def _via_count(board: Board, net: Net) -> int | None:
    return len(board.vias_of_net(net.name))


def _min_via_annular_ring_mil(board: Board, net: Net) -> float | None:
    vias = board.vias_of_net(net.name)
    if not vias:
        return None
    return min(v.annular_ring_mil for v in vias)


def _min_via_drill_mil(board: Board, net: Net) -> float | None:
    vias = board.vias_of_net(net.name)
    if not vias:
        return None
    return min(v.drill_mil for v in vias)


def _dist_point_seg(px: float, py: float, ax: float, ay: float,
                    bx: float, by: float) -> float:
    dx, dy = bx - ax, by - ay
    if dx == 0.0 and dy == 0.0:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    cx, cy = ax + t * dx, ay + t * dy
    return math.hypot(px - cx, py - cy)


def _seg_seg(a1, a2, b1, b2) -> float:
    return min(
        _dist_point_seg(a1[0], a1[1], b1[0], b1[1], b2[0], b2[1]),
        _dist_point_seg(a2[0], a2[1], b1[0], b1[1], b2[0], b2[1]),
        _dist_point_seg(b1[0], b1[1], a1[0], a1[1], a2[0], a2[1]),
        _dist_point_seg(b2[0], b2[1], a1[0], a1[1], a2[0], a2[1]),
    )


def _min_signal_to_signal_spacing_mil(board: Board, net: Net) -> float | None:
    """Edge-to-edge min spacing between this net's tracks and any other net's
    tracks on the same layer."""
    mine = board.tracks_of_net(net.name)
    others = [t for t in board.tracks if t.net_name != net.name]
    if not mine or not others:
        return None

    best_center_mm = float("inf")
    widest_mine = max(t.width_mil for t in mine)
    widest_other = 0.0
    for m in mine:
        for o in others:
            if m.layer != o.layer:
                continue
            d = _seg_seg(m.start_mm, m.end_mm, o.start_mm, o.end_mm)
            if d < best_center_mm:
                best_center_mm = d
                widest_other = max(widest_other, o.width_mil)
    if best_center_mm == float("inf"):
        return None

    half_widths = widest_mine / 2.0 + widest_other / 2.0
    edge_to_edge_mil = best_center_mm * 39.3701 - half_widths
    return max(0.0, edge_to_edge_mil)


# -------------------------------------------------------------- board-level

def _unconnected_via_count(board: Board) -> int:
    return sum(1 for v in board.vias if v.net_name is None)


# ------------------------------------------------------------------ registry

NET_MEASURERS: dict[str, NetMeasurer] = {
    "power_trace_width_mil": _min_trace_width_mil,
    "width_mil": _min_trace_width_mil,
    "via_count": _via_count,
    "via_annular_ring_mil": _min_via_annular_ring_mil,
    "via_drill_mil": _min_via_drill_mil,
    "signal_to_signal_spacing_mil": _min_signal_to_signal_spacing_mil,
}

BOARD_MEASURERS: dict[str, BoardMeasurer] = {
    "unconnected_via_count": _unconnected_via_count,
}
