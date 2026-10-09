"""Adapter: src.models.ir.Circuit -> src.reviewer.board_ir.Board.

Projects the full IR down to the reviewer's minimal IR. Fields the
reviewer needs but the IR does not carry (copper_oz, epsilon_r, fab)
get explicit defaults with a note; those defaults propagate to
`DesignContext` and may fire `UNDETERMINED` checks — that is the
correct behavior, not a silent fabrication.

A field that cannot be measured (e.g. Track.width missing) leaves the
corresponding net context field unset. The reviewer emits UNDETERMINED
for any check that needs it.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from src.kicad.reader import read_file
from src.models.ir import Board as IRBoard
from src.models.ir import Observation

from .board_ir import Board, Component, Net, Track, Via
from .context import infer_net_kind

MM_TO_MIL = 39.3701

# Industry-standard defaults for fields the current IR does not carry.
# Every use is disclosed via board.defaults_used.
DEFAULT_COPPER_OZ = 1.0
DEFAULT_EPSILON_R = 4.4


def _obs_value(obs: Observation | None, default: Any = None) -> Any:
    """Pull the value out of an Observation, or return default."""
    if obs is None:
        return default
    return obs.value if obs.value is not None else default


def _mm_to_mil(mm: float | None) -> float | None:
    if mm is None:
        return None
    return mm * MM_TO_MIL


def _point_xy(point: Any) -> tuple[float, float] | None:
    if point is None:
        return None
    x = getattr(point, "x", None)
    y = getattr(point, "y", None)
    if x is None or y is None:
        return None
    return (float(x), float(y))


def _count_copper_layers(layers: list) -> int:
    count = 0
    for layer in layers:
        name = _obs_value(layer.name, "")
        if isinstance(name, str) and name.endswith(".Cu"):
            count += 1
    return count if count >= 2 else 2


_GROUND_NAMES = {"GND", "GNDA", "GNDD", "0", "VSS", "AGND", "DGND"}


def _has_ground_plane(zones: list) -> bool:
    for zone in zones:
        net = _obs_value(zone.net, "")
        if isinstance(net, str) and net.upper() in _GROUND_NAMES:
            keepout = _obs_value(zone.keepout, False)
            if not keepout:
                return True
    return False


_PACKAGE_TOKENS = (
    ("0402", "mlcc_smt"), ("0603", "mlcc_smt"), ("0805", "mlcc_smt"),
    ("1206", "mlcc_smt"), ("1210", "mlcc_smt"), ("1812", "mlcc_smt"),
    ("sot-223", "sot223"), ("sot223", "sot223"),
    ("sot-23", "sot23"), ("sot23", "sot23"),
    ("qfn", "qfn"), ("dfn", "dfn"),
    ("qfp", "qfp"), ("tqfp", "qfp"), ("lqfp", "qfp"),
    ("bga", "bga"), ("wlcsp", "bga"),
    ("dip", "through_hole"), ("to-220", "through_hole"), ("to-92", "through_hole"),
)


def _package_class_for(footprint) -> str | None:
    """Best-effort inference from footprint attributes and library id."""
    attrs = _obs_value(footprint.attributes, []) or []
    for a in attrs:
        a_low = str(a).lower()
        if "smd" in a_low:
            return "smd"
        if "through_hole" in a_low or "thru_hole" in a_low:
            return "through_hole"
    lib = _obs_value(footprint.library_id, "") or ""
    lib_low = str(lib).lower()
    for token, cls in _PACKAGE_TOKENS:
        if token in lib_low:
            return cls
    return None


def board_from_ir(ir_board: IRBoard) -> Board:
    """Project a full IR Board into the reviewer's minimal Board."""
    reviewer = Board()
    defaults_used: list[str] = []

    # ---------------------------------------------------------------- nets
    for ir_net in ir_board.nets:
        name = _obs_value(ir_net.name, "")
        if not isinstance(name, str) or not name:
            continue
        reviewer.nets[name] = Net(name=name, kind=infer_net_kind(name))

    # -------------------------------------------------------------- tracks
    for ir_track in ir_board.tracks:
        net_name = _obs_value(ir_track.net, "")
        if not isinstance(net_name, str) or not net_name:
            continue
        width_mm = _obs_value(ir_track.width, None)
        if width_mm is None:
            continue
        start = _point_xy(_obs_value(ir_track.start, None))
        end = _point_xy(_obs_value(ir_track.end, None))
        if start is None or end is None:
            continue
        layer = _obs_value(ir_track.layer, "") or ""
        reviewer.tracks.append(Track(
            net_name=net_name,
            start_mm=start,
            end_mm=end,
            width_mil=float(width_mm) * MM_TO_MIL,
            layer=str(layer),
        ))

    # ---------------------------------------------------------------- vias
    for ir_via in ir_board.vias:
        net_name = _obs_value(ir_via.net, None)
        pos = _point_xy(_obs_value(ir_via.position, None))
        if pos is None:
            continue
        size_mm = _obs_value(ir_via.size, None)
        drill_mm = _obs_value(ir_via.drill, None)
        if size_mm is None or drill_mm is None:
            continue
        layer_list = _obs_value(ir_via.layers, []) or []
        if len(layer_list) >= 2:
            layer_tuple = (str(layer_list[0]), str(layer_list[-1]))
        elif len(layer_list) == 1:
            layer_tuple = (str(layer_list[0]), "")
        else:
            layer_tuple = ("", "")
        reviewer.vias.append(Via(
            net_name=net_name if isinstance(net_name, str) and net_name else None,
            position_mm=pos,
            drill_mil=float(drill_mm) * MM_TO_MIL,
            outer_diameter_mil=float(size_mm) * MM_TO_MIL,
            layers=layer_tuple,
        ))

    # ---------------------------------------------------------- components
    for fp in ir_board.footprints:
        ref = _obs_value(fp.reference, "") or ""
        if not isinstance(ref, str) or not ref:
            continue
        pos = _point_xy(_obs_value(fp.position, None))
        pins: dict[str, tuple[float, float]] = {}
        for pad in fp.pads:
            pad_num = _obs_value(pad.number, "")
            pad_pos = _point_xy(_obs_value(pad.position, None))
            if isinstance(pad_num, str) and pad_num and pad_pos is not None:
                pins[pad_num] = pad_pos
        reviewer.components.append(Component(
            ref=ref,
            value=_obs_value(fp.value, None),
            package_class=_package_class_for(fp),
            family=_obs_value(fp.library_id, None),
            position_mm=pos,
            pins=pins,
        ))

    # -------------------------------------------------- board-level fields
    reviewer.layer_count = _count_copper_layers(ir_board.layers)
    reviewer.has_ground_plane = _has_ground_plane(ir_board.zones)

    # Fields the current IR does not carry. Defaults are disclosed, not
    # silent. Facts that depend on these may still resolve, but the
    # report can surface "defaulted" provenance.
    reviewer.copper_oz = DEFAULT_COPPER_OZ
    defaults_used.append("copper_oz=1.0")
    reviewer.epsilon_r = DEFAULT_EPSILON_R
    defaults_used.append("epsilon_r=4.4")
    reviewer.fab = None
    defaults_used.append("fab=None")

    reviewer.defaults_used = defaults_used
    return reviewer


def board_from_kicad(path: Path | str) -> Board:
    """Load a .kicad_pcb file and project it to the reviewer's Board."""
    circuit = read_file(path)
    if circuit.board is None:
        raise ValueError(f"{path}: no board data found")
    return board_from_ir(circuit.board)
