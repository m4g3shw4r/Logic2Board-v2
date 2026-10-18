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

import math
from pathlib import Path
from typing import Any

from src.kicad.reader import read_file
from src.kicad.sexpr import atoms, child, children, parse_sexpression, scalar
from src.models.ir import Board as IRBoard
from src.models.ir import Observation

from .board_ir import Board, Component, Line, Net, Pad, Point2D, Text, Track, Via
from .context import infer_net_kind

read_kicad_board = read_file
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
    """Enrich the canonical IR Board directly with reviewer defaults and derived properties."""
    # ---------------------------------------------------------------- nets
    from src.models.ir import NetDictList
    valid_nets = NetDictList()
    for ir_net in ir_board.nets:
        name = _obs_value(ir_net.name, "")
        if name:
            if getattr(ir_net, "kind", "unknown") == "unknown" or not getattr(ir_net, "kind", None):
                ir_net.kind = infer_net_kind(str(name))
            valid_nets.append(ir_net)
    ir_board.nets = valid_nets

    # ---------------------------------------------------------- components
    for fp in ir_board.footprints:
        ref = _obs_value(fp.reference, "") or ""
        if not isinstance(ref, str) or not ref:
            continue
        if not fp.package_class:
            fp.package_class = _package_class_for(fp)
        pos = _point_xy(_obs_value(fp.position, None))
        pos_obs_val = _obs_value(fp.position, None)
        rotation = float(getattr(pos_obs_val, "rotation", 0.0) or getattr(fp, "rotation", 0.0) or 0.0)

        for pad in fp.pads:
            pad_num = _obs_value(pad.number, "")
            pad_pos = _point_xy(_obs_value(pad.position, None))
            if isinstance(pad_num, str) and pad_num and pad_pos is not None:
                if pos is not None:
                    cx, cy = pos
                    lx, ly = pad_pos
                    rad = math.radians(rotation)
                    actual_pad_pos = (
                        cx + (lx * math.cos(rad) - ly * math.sin(rad)),
                        cy + (lx * math.sin(rad) + ly * math.cos(rad)),
                    )
                else:
                    actual_pad_pos = pad_pos
                fp.pins[pad_num] = actual_pad_pos

    # -------------------------------------------------- board-level fields
    if getattr(ir_board, "copper_layers", None):
        ir_board.layer_count = max(2, len(ir_board.copper_layers))
    else:
        ir_board.layer_count = _count_copper_layers(ir_board.layers)
    ir_board.has_ground_plane = _has_ground_plane(ir_board.zones)

    # ---------------------------------------------------- silkscreen texts
    comp_by_ref = {c.ref: c for c in ir_board.components}
    if getattr(ir_board, "silkscreen_texts", None):
        for st in ir_board.silkscreen_texts:
            if st.text in comp_by_ref and st not in comp_by_ref[st.text].graphic_texts:
                comp_by_ref[st.text].graphic_texts.append(st)

    # Fields the current IR does not carry. Defaults are disclosed, not silent.
    defaults_used: list[str] = []
    ir_board.copper_oz = DEFAULT_COPPER_OZ
    defaults_used.append("copper_oz=1.0")
    ir_board.epsilon_r = DEFAULT_EPSILON_R
    defaults_used.append("epsilon_r=4.4")
    ir_board.fab = None
    defaults_used.append("fab=None")

    ir_board.defaults_used = defaults_used
    return ir_board


def _extract_silkscreen(path: Path | str, reviewer: Board) -> None:
    """Extract silkscreen texts from KiCad S-expression source file."""
    try:
        p = Path(path)
        if not p.exists():
            return
        content = p.read_text(encoding="utf-8", errors="ignore")
        root = parse_sexpression(content)
        comp_by_ref = {c.ref: c for c in reviewer.components}

        # Board-level gr_text
        for gr in children(root, "gr_text"):
            layer = scalar(gr, "layer") or ""
            at_node = child(gr, "at")
            at_vals = atoms(at_node) if at_node else []
            pos = (float(at_vals[0]), float(at_vals[1])) if len(at_vals) >= 2 else (0.0, 0.0)
            fx = child(gr, "effects")
            fnt = child(fx, "font") if fx else None
            sz = child(fnt, "size") if fnt else None
            th = scalar(fnt, "thickness") if fnt else None
            sz_vals = atoms(sz) if sz else []
            h = float(sz_vals[0]) if len(sz_vals) >= 1 else 1.0
            w = float(sz_vals[1]) if len(sz_vals) >= 2 else h
            st = float(th) if th is not None else 0.15
            txt_str = atoms(gr)[0] if atoms(gr) else ""
            txt_obj = Text(text=str(txt_str), layer=str(layer), height_mm=h, width_mm=w, stroke_width_mm=st, position_mm=pos)
            reviewer.texts.append(txt_obj)

        # Footprint fp_text
        for fp_node in children(root, "footprint"):
            ref = ""
            for prop in children(fp_node, "property"):
                p_atoms = atoms(prop)
                if p_atoms and p_atoms[0] == "Reference" and len(p_atoms) > 1:
                    ref = p_atoms[1]
                    break
            if not ref:
                for txt in children(fp_node, "fp_text"):
                    t_atoms = atoms(txt)
                    if t_atoms and t_atoms[0] == "reference" and len(t_atoms) > 1:
                        ref = t_atoms[1]
                        break

            fp_at = child(fp_node, "at")
            fp_at_vals = atoms(fp_at) if fp_at else []
            fp_x = float(fp_at_vals[0]) if len(fp_at_vals) >= 1 else 0.0
            fp_y = float(fp_at_vals[1]) if len(fp_at_vals) >= 2 else 0.0
            fp_rot = float(fp_at_vals[2]) if len(fp_at_vals) >= 3 else 0.0
            fp_rad = math.radians(fp_rot)

            comp = comp_by_ref.get(ref)
            for txt in children(fp_node, "fp_text"):
                layer = scalar(txt, "layer") or ""
                at_node = child(txt, "at")
                at_vals = atoms(at_node) if at_node else []
                lx = float(at_vals[0]) if len(at_vals) >= 1 else 0.0
                ly = float(at_vals[1]) if len(at_vals) >= 2 else 0.0
                wx = fp_x + (lx * math.cos(fp_rad) - ly * math.sin(fp_rad))
                wy = fp_y + (lx * math.sin(fp_rad) + ly * math.cos(fp_rad))
                pos = (wx, wy)
                fx = child(txt, "effects")
                fnt = child(fx, "font") if fx else None
                sz = child(fnt, "size") if fnt else None
                th = scalar(fnt, "thickness") if fnt else None
                sz_vals = atoms(sz) if sz else []
                h = float(sz_vals[0]) if len(sz_vals) >= 1 else 1.0
                w = float(sz_vals[1]) if len(sz_vals) >= 2 else h
                st = float(th) if th is not None else 0.15
                t_atoms = atoms(txt)
                txt_str = t_atoms[1] if len(t_atoms) > 1 else (t_atoms[0] if t_atoms else "")
                txt_obj = Text(text=str(txt_str), layer=str(layer), height_mm=h, width_mm=w, stroke_width_mm=st, position_mm=pos)
                reviewer.texts.append(txt_obj)
                if comp is not None:
                    comp.graphic_texts.append(txt_obj)
    except Exception:
        pass


def board_from_kicad(path: Path | str) -> Board:
    """Load a .kicad_pcb file and project it to the reviewer's Board."""
    circuit = read_file(path)
    if circuit.board is None:
        raise ValueError(f"{path}: no board data found")
    board = board_from_ir(circuit.board)
    if not board.texts:
        _extract_silkscreen(path, board)
    p = Path(path)
    if p.is_file():
        try:
            txt = p.read_text(encoding="utf-8", errors="ignore")
            import re
            m = re.search(r'target_vout_v=([0-9.]+)', txt)
            if m:
                board.target_vout_v = float(m.group(1))
            m_vin = re.search(r'target_vin_v=([0-9.]+)', txt)
            if m_vin:
                board.target_vin_v = float(m_vin.group(1))
            m_iout = re.search(r'target_iout_a=([0-9.]+)', txt)
            if m_iout:
                board.target_iout_a = float(m_iout.group(1))
        except Exception:
            pass
    return board


def board_to_reviewer_input(obj: Any) -> Board:
    """Convert various input types (Board, IRBoard, Circuit, path) to a reviewer Board."""
    if isinstance(obj, Board):
        return obj
    if isinstance(obj, (str, Path)):
        return board_from_kicad(obj)
    if hasattr(obj, "board") and obj.board is not None:
        b = board_from_ir(obj.board)
        if hasattr(obj, "target_vout_v") and obj.target_vout_v is not None:
            b.target_vout_v = obj.target_vout_v
        if hasattr(obj, "target_vin_v") and obj.target_vin_v is not None:
            b.target_vin_v = obj.target_vin_v
        if hasattr(obj, "target_iout_a") and obj.target_iout_a is not None:
            b.target_iout_a = obj.target_iout_a
        elif hasattr(obj, "vout") and obj.vout is not None:
            b.target_vout_v = obj.vout
            b.target_vin_v = getattr(obj, "vin", 12.0)
            b.target_iout_a = getattr(obj, "iout", 1.0)
        return b
    if isinstance(obj, IRBoard):
        return board_from_ir(obj)
    raise TypeError(f"Cannot convert {type(obj)} to reviewer Board")
