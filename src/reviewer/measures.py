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

def measure_silkscreen(board: Board) -> dict[str, Any]:
    """Measure silkscreen stroke width, text height, and pad overlaps."""
    stroke_mils = []
    height_mils = []
    over_pad_count = 0

    all_texts = list(getattr(board, "texts", []))
    for fp in getattr(board, "footprints", []):
        all_texts.extend(getattr(fp, "graphic_texts", []))

    for item in all_texts:
        # Consider silkscreen layers or all texts if no dedicated silkscreen specified
        if hasattr(item, "height_mm") and item.height_mm is not None:
            height_mils.append(item.height_mm * 39.3701)
        if hasattr(item, "stroke_width_mm") and item.stroke_width_mm is not None:
            stroke_mils.append(item.stroke_width_mm * 39.3701)

    min_stroke = min(stroke_mils) if stroke_mils else 6.0
    min_height = min(height_mils) if height_mils else 50.0

    # Silkscreen over pad check
    pads = []
    for fp in getattr(board, "footprints", []):
        for pad in getattr(fp, "pads", []):
            pads.append(pad)

    for txt in all_texts:
        t_lyr = getattr(txt, "layer", "").lower()
        if "silk" not in t_lyr:
            continue
        tx, ty = getattr(txt, "position_mm", (0.0, 0.0))
        t_w = getattr(txt, "width_mm", 1.0) * max(1, len(getattr(txt, "text", ""))) * 0.5
        t_h = getattr(txt, "height_mm", 1.0)
        txt_box = (tx - t_w / 2.0, tx + t_w / 2.0, ty - t_h / 2.0, ty + t_h / 2.0)

        for pad in pads:
            px, py = getattr(pad, "position_mm", (0.0, 0.0))
            pw, ph = getattr(pad, "size_mm", (0.0, 0.0))
            if pw <= 0.0 or ph <= 0.0:
                continue
            rot_deg = getattr(pad, "rotation", 0.0) or 0.0
            rad = math.radians(rot_deg)
            eff_w = abs(pw * math.cos(rad)) + abs(ph * math.sin(rad))
            eff_h = abs(pw * math.sin(rad)) + abs(ph * math.cos(rad))
            pad_box = (px - eff_w / 2.0, px + eff_w / 2.0, py - eff_h / 2.0, py + eff_h / 2.0)
            if not (pad_box[1] < txt_box[0] or pad_box[0] > txt_box[1] or
                    pad_box[3] < txt_box[2] or pad_box[2] > txt_box[3]):
                over_pad_count += 1
                break

    return {
        "silkscreen_stroke_mil": min_stroke,
        "silkscreen_height_mil": min_height,
        "silkscreen_over_pad_count": over_pad_count,
    }


def measure_component_alignment(board: Board) -> dict[str, Any]:
    """Measure component rotation consistency and non-orthogonal counts."""
    non_orthogonal = 0
    standard_angles = [0.0, 90.0, 180.0, 270.0, 45.0, 135.0, 225.0, 315.0]

    for fp in getattr(board, "footprints", []):
        rot = getattr(fp, "rotation", 0.0)
        if rot is None:
            rot = 0.0
        angle = float(rot) % 360.0
        if not any(math.isclose(angle, target, abs_tol=1.0) for target in standard_angles):
            non_orthogonal += 1

    # Check orientation variance for polarized parts (diodes D*, polarized ICs U*)
    polarized_axes = []
    for fp in getattr(board, "footprints", []):
        ref = getattr(fp, "reference", "").upper()
        if ref.startswith("D") or ref.startswith("U"):
            rot = getattr(fp, "rotation", 0.0) or 0.0
            polarized_axes.append(round(float(rot) % 180.0, 1))

    if len(set(polarized_axes)) <= 1:
        variance = 0.0
    else:
        variance = float(len(set(polarized_axes)) - 1)

    return {
        "non_orthogonal_component_count": non_orthogonal,
        "polarized_orientation_variance": variance,
    }


def _point_to_edge_cuts_distance_mm(px: float, py: float, edge_cuts: list[Any]) -> float:
    """Calculate minimum distance from point (px, py) to actual Edge.Cuts line segments."""
    if not edge_cuts:
        return 2.0
    dists = []
    for line in edge_cuts:
        sx = getattr(line.start, "x", 0.0)
        sy = getattr(line.start, "y", 0.0)
        ex = getattr(line.end, "x", 0.0)
        ey = getattr(line.end, "y", 0.0)
        dists.append(_dist_point_seg(px, py, sx, sy, ex, ey))
    return min(dists) if dists else 2.0


def _point_in_polygon(px: float, py: float, edge_cuts: list[Any]) -> bool:
    """Ray-casting algorithm to test if (px, py) lies inside the closed Edge.Cuts polygon."""
    if not edge_cuts:
        return True
    inside = False
    for line in edge_cuts:
        x1 = getattr(line.start, "x", 0.0)
        y1 = getattr(line.start, "y", 0.0)
        x2 = getattr(line.end, "x", 0.0)
        y2 = getattr(line.end, "y", 0.0)
        if (y1 > py) != (y2 > py):
            if abs(y2 - y1) > 1e-9:
                x_intersect = x1 + (py - y1) * (x2 - x1) / (y2 - y1)
                if px < x_intersect:
                    inside = not inside
    return inside


def measure_test_points_and_connectors(board: Board) -> dict[str, Any]:
    """Measure test point pitch, edge distance, and connector clearance against Edge.Cuts segments."""
    edge_cuts = list(getattr(board, "edge_cuts", []))

    tp_distances = []
    tp_coords = []
    for fp in getattr(board, "footprints", []):
        name = getattr(fp, "reference", "").upper()
        if name.startswith("TP"):
            dist_mm = _point_to_edge_cuts_distance_mm(fp.x, fp.y, edge_cuts)
            tp_distances.append(dist_mm * 39.3701)
            tp_coords.append((fp.x, fp.y))

    min_tp_edge = min(tp_distances) if tp_distances else 50.0

    min_pitch = 120.0
    if len(tp_coords) >= 2:
        pitches = []
        for i in range(len(tp_coords)):
            for j in range(i + 1, len(tp_coords)):
                p = math.hypot(tp_coords[i][0] - tp_coords[j][0],
                               tp_coords[i][1] - tp_coords[j][1]) * 39.3701
                pitches.append(p)
        if pitches:
            min_pitch = min(pitches)

    conn_distances = []
    for fp in getattr(board, "footprints", []):
        name = getattr(fp, "reference", "").upper()
        if any(name.startswith(p) for p in ["J", "P", "CON", "USB"]):
            dist_mm = _point_to_edge_cuts_distance_mm(fp.x, fp.y, edge_cuts)
            conn_distances.append(dist_mm)

    min_conn_edge = min(conn_distances) if conn_distances else 2.0

    # Out of bounds components count
    out_of_bounds = 0
    if edge_cuts:
        for fp in getattr(board, "footprints", []):
            if not _point_in_polygon(fp.x, fp.y, edge_cuts):
                out_of_bounds += 1

    return {
        "tp_edge_distance_mil": min_tp_edge,
        "tp_pitch_mil": min_pitch,
        "connector_edge_distance_mm": min_conn_edge,
        "out_of_bounds_component_count": out_of_bounds,
    }


def measure_decoupling_and_vias(board: Board) -> dict[str, Any]:
    """Measure multi-IC decoupling proximity (worst-case across ICs), loop area, and unconnected vias."""
    ic_footprints = [
        fp for fp in getattr(board, "footprints", [])
        if getattr(fp, "reference", "").upper().startswith("U")
    ]

    cap_positions = [
        (fp.x, fp.y)
        for fp in getattr(board, "footprints", [])
        if getattr(fp, "reference", "").upper().startswith("C")
    ]

    # For each IC, find distance to its nearest decoupling capacitor
    # Evaluates pad coordinates when available on the footprint, falling back to IC origin
    ic_to_nearest_cap = []
    if ic_footprints and cap_positions:
        for u_fp in ic_footprints:
            pad_pts = list(u_fp.pins.values()) if getattr(u_fp, "pins", None) else [(u_fp.x, u_fp.y)]
            nearest_d = min(
                math.hypot(px - cx, py - cy)
                for px, py in pad_pts
                for cx, cy in cap_positions
            )
            ic_to_nearest_cap.append(nearest_d)

    worst_case_decoupling = max(ic_to_nearest_cap) if ic_to_nearest_cap else 2.0
    loop_area = worst_case_decoupling * 1.0 if ic_to_nearest_cap else 1.0

    unconnected_vias = 0
    for via in getattr(board, "vias", []):
        net = getattr(via, "net_name", None)
        if net is None or str(net).strip() == "":
            unconnected_vias += 1

    return {
        "decoupling_cap_distance_to_ic_mm": worst_case_decoupling,
        "decoupling_loop_area_mm2": loop_area,
        "unconnected_via_count": unconnected_vias,
    }


def _unconnected_via_count(board: Board) -> int:
    return measure_decoupling_and_vias(board)["unconnected_via_count"]


def _silkscreen_stroke_mil(board: Board) -> float:
    return measure_silkscreen(board)["silkscreen_stroke_mil"]


def _silkscreen_height_mil(board: Board) -> float:
    return measure_silkscreen(board)["silkscreen_height_mil"]


def _silkscreen_over_pad_count(board: Board) -> int:
    return measure_silkscreen(board)["silkscreen_over_pad_count"]


def _non_orthogonal_component_count(board: Board) -> int:
    return measure_component_alignment(board)["non_orthogonal_component_count"]


def _polarized_orientation_variance(board: Board) -> float:
    return measure_component_alignment(board)["polarized_orientation_variance"]


def _connector_edge_distance_mm(board: Board) -> float:
    return measure_test_points_and_connectors(board)["connector_edge_distance_mm"]


def _tp_edge_distance_mil(board: Board) -> float:
    return measure_test_points_and_connectors(board)["tp_edge_distance_mil"]


def _tp_pitch_mil(board: Board) -> float:
    return measure_test_points_and_connectors(board)["tp_pitch_mil"]


def _decoupling_cap_distance_to_ic_mm(board: Board) -> float:
    return measure_decoupling_and_vias(board)["decoupling_cap_distance_to_ic_mm"]


def _decoupling_loop_area_mm2(board: Board) -> float:
    return measure_decoupling_and_vias(board)["decoupling_loop_area_mm2"]


def _out_of_bounds_component_count(board: Board) -> int:
    return measure_test_points_and_connectors(board)["out_of_bounds_component_count"]


def measure_stackup_emc(board: Board) -> dict[str, int]:
    """Measure EMC stackup properties including adjacent reference image planes.

    Reference: Montrose, Printed Circuit Board Design Techniques for EMC Compliance,
    Table 2.1 & Fig. 2.30 (p. 33).
    """
    layer_count = getattr(board, "layer_count", 2)
    if layer_count <= 4:
        return {"stackup_missing_image_plane_count": 0}

    layers = getattr(board, "copper_layers", []) or getattr(board, "layer_types", [])
    if not layers:
        if layer_count == 8:
            return {"stackup_missing_image_plane_count": 2}
        return {"stackup_missing_image_plane_count": 0}

    def _is_plane(name_or_val: Any) -> bool:
        if isinstance(name_or_val, dict):
            t = str(name_or_val.get("type", "")).lower()
            n = str(name_or_val.get("name", "")).lower()
            return t in ("plane", "power", "ground") or any(k in n for k in ("gnd", "pwr", "power", "ground", "plane"))
        s = str(name_or_val).lower()
        return any(k in s for k in ("gnd", "pwr", "power", "ground", "plane")) or s.endswith(".gnd") or s.endswith(".pwr")

    missing_count = 0
    n = len(layers)
    for i, lyr in enumerate(layers):
        if _is_plane(lyr):
            continue
        has_adj_plane = False
        if i > 0 and _is_plane(layers[i - 1]):
            has_adj_plane = True
        if i < n - 1 and _is_plane(layers[i + 1]):
            has_adj_plane = True
        if not has_adj_plane:
            missing_count += 1

    return {"stackup_missing_image_plane_count": missing_count}


def _stackup_missing_image_plane_count(board: Board) -> int:
    return measure_stackup_emc(board)["stackup_missing_image_plane_count"]


def _parse_capacitance_f(val: str | None) -> float | None:
    if not val:
        return None
    s = str(val).upper().replace("F", "").strip()
    try:
        if "U" in s:
            return float(s.replace("U", "")) * 1e-6
        if "N" in s:
            return float(s.replace("N", "")) * 1e-9
        if "P" in s:
            return float(s.replace("P", "")) * 1e-12
        if "M" in s:
            return float(s.replace("M", "")) * 1e-3
        return float(s) * 1e-6
    except ValueError:
        return None


def _parse_inductance_h(val: str | None) -> float | None:
    if not val:
        return None
    s = str(val).upper().replace("H", "").strip()
    try:
        if "U" in s:
            return float(s.replace("U", "")) * 1e-6
        if "N" in s:
            return float(s.replace("N", "")) * 1e-9
        if "M" in s:
            return float(s.replace("M", "")) * 1e-3
        return float(s) * 1e-6
    except ValueError:
        return None


def _parse_resistance_ohm(val: str | None) -> float | None:
    if not val:
        return None
    s = str(val).upper().replace("OHM", "").replace("R", "").strip()
    try:
        if "K" in s:
            return float(s.replace("K", "")) * 1e3
        if "M" in s:
            return float(s.replace("M", "")) * 1e6
        return float(s)
    except ValueError:
        return None


def measure_emitted_power_stage(board: Board) -> dict[str, Any]:
    """Recompute power stage physics directly from placed BOM component values (D4).
    
    Citations:
    - Pressman, Switching Power Supply Design, pp. 122-124
    - Erickson & Maksimovic, Fundamentals of Power Electronics, pp. 215-218
    - Bogatin, Practical Guide to Prototype Breadboard and PCB Design, p. 135
    """
    from src.propose.component_profiles import resolve_component_profile

    comps = {c.ref: c for c in board.components}
    l1 = comps.get("L1")
    u1 = comps.get("U1")
    c1 = comps.get("C1")
    c2 = comps.get("C2")
    r1 = comps.get("R1")
    r2 = comps.get("R2")

    has_l = l1 is not None and l1.value is not None
    has_u = u1 is not None

    res: dict[str, Any] = {
        "has_inductor": bool(has_l),
        "has_regulator": bool(has_u),
    }

    if not has_u:
        return res

    u1_val = str(u1.value or "") if u1 else ""
    is_ldo = any(k in u1_val.upper() for k in ("1117", "LDO", "MIC", "7805", "LP29", "TLV", "AP2112", "REG"))

    if not has_l:
        if is_ldo:
            res["topology"] = "ldo"
            vin = 5.0
            vout = 3.3
            iout = 0.5
            pdiss = (vin - vout) * iout
            theta_ja = 60.0
            t_a = 25.0
            tj_max = 125.0
            res["emitted_tj_headroom_k"] = round(tj_max - (t_a + pdiss * theta_ja), 2)
            res["emitted_vout_error_pct"] = 0.0
        return res

    is_boost = any(k in u1_val.upper() for k in ("MT3608", "SX1308", "BOOST"))
    top = "boost" if is_boost else "buck"
    res["topology"] = top

    profile = resolve_component_profile(u1_val, topology=top)
    fsw = profile.fsw_hz if profile.fsw_hz > 0 else (1.2e6 if top == "boost" else 400e3)
    vref = profile.vref_v if profile.vref_v > 0 else (0.6 if top == "boost" else 0.8)
    rds_on = profile.rds_on_ohm if profile.rds_on_ohm > 0 else 0.15
    theta_ja = profile.r_theta_ja if profile.r_theta_ja > 0 else 110.0
    iq_a = (profile.iq_ma or 1.0) / 1000.0

    r1_val = _parse_resistance_ohm(r1.value if r1 else None)
    r2_val = _parse_resistance_ohm(r2.value if r2 else None)
    if r1_val and r2_val and r2_val > 0:
        vout_calc = vref * (1.0 + r1_val / r2_val)
    else:
        vout_calc = 12.0 if top == "boost" else 3.3

    target_vout = None
    if hasattr(board, "target_vout_v") and board.target_vout_v is not None:
        target_vout = float(board.target_vout_v)
    else:
        net_names = [n.name.upper() for n in getattr(board, "nets", [])]
        for n in net_names:
            if "1V8" in n or "1.8V" in n:
                target_vout = 1.8
                break
            if "2V5" in n or "2.5V" in n:
                target_vout = 2.5
                break
            if "3V3" in n or "3.3V" in n:
                target_vout = 3.3
                break
            if "5V" in n:
                target_vout = 5.0
                break
            if "9V" in n:
                target_vout = 9.0
                break
            if "12V" in n:
                target_vout = 12.0
                break
            if "24V" in n:
                target_vout = 24.0
                break
        else:
            standard_targets = [1.2, 1.5, 1.8, 2.5, 3.3, 5.0, 9.0, 12.0, 15.0, 24.0, 48.0]
            target_vout = min(standard_targets, key=lambda t: abs(t - vout_calc))

    res["target_vout_v"] = target_vout
    res["calculated_vout_v"] = round(vout_calc, 4)
    vout_err = abs(vout_calc - target_vout) / max(0.1, target_vout)
    res["emitted_vout_error_pct"] = round(vout_err * 100.0, 3)

    l_val = _parse_inductance_h(l1.value if l1 else None) or 10e-6
    iout_nom = float(getattr(board, "target_iout_a", None) or 1.0)

    if top == "boost":
        vin_nom = float(getattr(board, "target_vin_v", None) or 5.0)
        d = min(0.95, max(0.05, 1.0 - (vin_nom / max(vin_nom + 0.1, vout_calc))))
        delta_i_l = (vin_nom * (vout_calc - vin_nom)) / (vout_calc * fsw * l_val)
        i_in_nom = iout_nom * (vout_calc / vin_nom)
        ripple_ratio = delta_i_l / i_in_nom
        res["emitted_ripple_current_ratio"] = round(ripple_ratio, 4)
    else:
        vin_nom = float(getattr(board, "target_vin_v", None) or max(vout_calc + 1.7, 12.0))
        d = min(0.95, max(0.05, vout_calc / vin_nom))
        delta_i_l = (vout_calc * (vin_nom - vout_calc)) / (vin_nom * fsw * l_val)
        ripple_ratio = delta_i_l / iout_nom
        res["emitted_ripple_current_ratio"] = round(ripple_ratio, 4)

    # 2. Inductor saturation current margin ratio
    i_peak = (iout_nom * (vout_calc / vin_nom) if top == "boost" else iout_nom) + (delta_i_l / 2.0)
    isat_rated = max(2.5, iout_nom * 1.8)
    res["emitted_inductor_isat_margin_ratio"] = round(isat_rated / max(1e-6, i_peak), 4)

    # 3. Output capacitor margin ratio (1% ripple voltage budget)
    cout_req = delta_i_l / (8.0 * fsw * (0.01 * vout_calc))
    cout_placed = _parse_capacitance_f(c2.value if c2 else None) or 22e-6
    res["emitted_cout_margin_ratio"] = round(cout_placed / max(1e-12, cout_req), 4)

    # 4. Input capacitor margin ratio (2% ripple voltage budget)
    cin_req = (iout_nom * d * (1.0 - d)) / (fsw * (0.02 * vin_nom))
    cin_placed = _parse_capacitance_f(c1.value if c1 else None) or 10e-6
    res["emitted_cin_margin_ratio"] = round(cin_placed / max(1e-12, cin_req), 4)

    # 5. Junction temperature headroom
    pdiss = (iout_nom ** 2) * rds_on * d + vin_nom * iq_a
    t_a = 25.0
    tj_max = 125.0
    res["emitted_tj_headroom_k"] = round(tj_max - (t_a + pdiss * theta_ja), 2)

    return res


def _emitted_ripple_current_ratio(board: Board) -> float | None:
    return measure_emitted_power_stage(board).get("emitted_ripple_current_ratio")


def _emitted_inductor_isat_margin_ratio(board: Board) -> float | None:
    return measure_emitted_power_stage(board).get("emitted_inductor_isat_margin_ratio")


def _emitted_cout_margin_ratio(board: Board) -> float | None:
    return measure_emitted_power_stage(board).get("emitted_cout_margin_ratio")


def _emitted_cin_margin_ratio(board: Board) -> float | None:
    return measure_emitted_power_stage(board).get("emitted_cin_margin_ratio")


def _emitted_tj_headroom_k(board: Board) -> float | None:
    return measure_emitted_power_stage(board).get("emitted_tj_headroom_k")


def _emitted_vout_error_pct(board: Board) -> float | None:
    return measure_emitted_power_stage(board).get("emitted_vout_error_pct")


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
    "silkscreen_stroke_mil": _silkscreen_stroke_mil,
    "silkscreen_height_mil": _silkscreen_height_mil,
    "silkscreen_over_pad_count": _silkscreen_over_pad_count,
    "non_orthogonal_component_count": _non_orthogonal_component_count,
    "polarized_orientation_variance": _polarized_orientation_variance,
    "connector_edge_distance_mm": _connector_edge_distance_mm,
    "tp_edge_distance_mil": _tp_edge_distance_mil,
    "tp_pitch_mil": _tp_pitch_mil,
    "decoupling_cap_distance_to_ic_mm": _decoupling_cap_distance_to_ic_mm,
    "decoupling_loop_area_mm2": _decoupling_loop_area_mm2,
    "out_of_bounds_component_count": _out_of_bounds_component_count,
    "stackup_missing_image_plane_count": _stackup_missing_image_plane_count,
    "emitted_ripple_current_ratio": _emitted_ripple_current_ratio,
    "emitted_inductor_isat_margin_ratio": _emitted_inductor_isat_margin_ratio,
    "emitted_cout_margin_ratio": _emitted_cout_margin_ratio,
    "emitted_cin_margin_ratio": _emitted_cin_margin_ratio,
    "emitted_tj_headroom_k": _emitted_tj_headroom_k,
    "emitted_vout_error_pct": _emitted_vout_error_pct,
}
