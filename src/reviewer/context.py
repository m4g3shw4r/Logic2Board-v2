"""Build a DesignContext from a Board for a specific net or for the board."""
from __future__ import annotations

from typing import Any

from .board_ir import Board, Net


_KIND_PREFIX = (
    ("+", "power"), ("vcc", "power"), ("vdd", "power"), ("vbat", "power"),
    ("vss", "ground"), ("gnd", "ground"), ("agnd", "ground"), ("dgnd", "ground"),
    ("clk", "clock"), ("xtal", "clock"), ("osc", "clock"),
    ("usb", "high_speed"), ("pcie", "high_speed"), ("hdmi", "high_speed"),
)


def infer_net_kind(name: str) -> str:
    low = name.lower()
    for prefix, kind in _KIND_PREFIX:
        if low.startswith(prefix):
            return kind
    return "signal"


def build_board_context(board: Board) -> dict[str, Any]:
    """Build DesignContext dictionary for board-level evaluation."""
    ctx: dict[str, Any] = {
        "copper_oz": board.copper_oz,
        "layer_count": board.layer_count,
        "epsilon_r": board.epsilon_r,
        "has_ground_plane": board.has_ground_plane,
    }
    if board.fab:
        ctx["fab"] = board.fab

    # Populate physical measurements into context
    try:
        from .measures import (
            measure_silkscreen,
            measure_component_alignment,
            measure_test_points_and_connectors,
            measure_decoupling_and_vias,
            measure_stackup_emc,
            measure_emitted_power_stage,
        )
        ctx.update(measure_silkscreen(board))
        ctx.update(measure_component_alignment(board))
        ctx.update(measure_test_points_and_connectors(board))
        ctx.update(measure_decoupling_and_vias(board))
        ctx.update(measure_stackup_emc(board))
        ctx.update(measure_emitted_power_stage(board))
    except Exception:
        pass

    return ctx


board_context = build_board_context


def context_for_net(board: Board, net: Net) -> dict[str, Any]:
    ctx = build_board_context(board)
    kind = net.kind if net.kind != "unknown" else infer_net_kind(net.name)
    ctx["net_kind"] = kind

    if net.voltage_v is not None:
        ctx["net_voltage_v"] = net.voltage_v
    if net.current_a is not None:
        ctx["net_current_a"] = net.current_a
    if net.edge_rate_s is not None:
        ctx["edge_rate_s"] = net.edge_rate_s
        ctx["f_knee_hz"] = 0.35 / net.edge_rate_s
    if net.pair_member:
        ctx["pair_member"] = net.pair_member
        ctx["is_differential"] = True
    if net.reference_net:
        ctx["reference_net"] = net.reference_net

    tracks = board.tracks_of_net(net.name)
    if tracks:
        ctx["width_mil"] = min(t.width_mil for t in tracks)
        ctx["layer"] = tracks[0].layer
        layers = {t.layer for t in tracks}
        ctx["has_layer_transition"] = len(layers) > 1
        ctx["layer_transitions"] = max(0, len(layers) - 1)

    vias = board.vias_of_net(net.name)
    ctx["via_count"] = len(vias)

    return ctx


def build_net_contexts(board: Board) -> dict[str, dict[str, Any]]:
    """Build DesignContext dictionary for every net on the board."""
    return {name: context_for_net(board, net) for name, net in board.nets.items()}
