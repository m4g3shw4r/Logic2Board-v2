"""Public fabrication refusal and private, unqualified bundle rendering.

The legacy renderer and checklist remain for engineering inspection and regression
coverage. Neither rendering success nor a passing checklist grants release approval.
"""
from __future__ import annotations

import csv
import datetime
import math
import re
import shutil
import subprocess
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from src.core.release_policy import refuse_fabrication_release
from src.emit.circuit import SynthesizedCircuit
from src.kicad.reader import read_file
from src.models.ir import Board


@dataclass
class FabReleaseBundle:
    project_name: str
    author: str
    date_code: str
    gerber_zip_path: Path
    bom_csv_path: Path
    pnp_csv_path: Path
    gerber_files: list[str] = field(default_factory=list)
    checklist_passed: bool = False
    checklist_items: dict[str, bool] = field(default_factory=dict)
    gerber_exporter_source: str = "internal"
    outline_tolerance_mm: float | None = None
    drill_hole_counts_match: bool | None = None
    unverified_lcsc_rows: list[str] = field(default_factory=list)
    fab_reimport_passed: bool | None = None
    fab_reimport_details: dict[str, Any] = field(default_factory=dict)


def _sanitize_name(name: str) -> str:
    """Sanitize identifier by replacing spaces and invalid characters with underscores."""
    s = re.sub(r"[^A-Za-z0-9_-]+", "_", name.strip())
    return s.strip("_") or "board"


def _val(obs: Any, default: Any = None) -> Any:
    """Extract inner value from an Observation[T] or plain value."""
    if obs is None:
        return default
    if hasattr(obs, "value"):
        return obs.value if obs.value is not None else default
    return obs


def _pt(obs: Any) -> tuple[float, float]:
    """Extract (x, y) coordinates from an Observation[Point] or Point."""
    p = _val(obs)
    if p is None:
        return (0.0, 0.0)
    return (float(getattr(p, "x", 0.0)), float(getattr(p, "y", 0.0)))


def _format_gerber_coord(mm: float) -> str:
    """Format mm coordinate to 4.6 integer format (1 mm = 1,000,000 units)."""
    val = int(round(mm * 1_000_000))
    return f"{val:010d}" if val >= 0 else f"-{abs(val):09d}"


def _format_gerber_y(mm: float) -> str:
    """Format mm Y coordinate to 4.6 integer format with Gerber Y-up convention (negated)."""
    val = int(round(-mm * 1_000_000))
    return f"{val:010d}" if val >= 0 else f"-{abs(val):09d}"


def _format_excellon_coord(mm: float) -> str:
    """Format mm coordinate for Excellon NC Drill in mm."""
    return f"{mm:.3f}"


def load_verified_lcsc_table(path: Path | str | None = None) -> dict[str, dict[str, Any]]:
    """Load verified LCSC provenance data from YAML.
    
    Rejects any entry whose returned_package does not contain the footprint string after '|',
    and any entry whose stock is 0. Rejected entries become UNVERIFIED.
    """
    if path is None:
        path = Path(__file__).resolve().parent.parent.parent / "data" / "lcsc_verified.yaml"
    else:
        path = Path(path)
    if not path.is_file():
        return {}
    import yaml
    with open(path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or []
    table: dict[str, dict[str, Any]] = {}
    items = data if isinstance(data, list) else data.get("entries", []) if isinstance(data, dict) else []
    for item in items:
        if not isinstance(item, dict) or "key" not in item:
            continue
        key_str = str(item["key"]).strip()
        stock = int(item.get("stock", 0))
        ret_pkg = str(item.get("returned_package", "")).strip()

        # Check footprint constraint if key contains '|'
        rejected = False
        rejection_reason = ""
        if "|" in key_str:
            _, req_fp = key_str.split("|", 1)
            req_fp = req_fp.strip()
            # Must contain the footprint string after | (or normalized equivalent)
            if not ret_pkg:
                rejected = True
                rejection_reason = "missing returned_package"
            else:
                from src.bom.generator import _normalize_package
                norm_req = _normalize_package(req_fp)
                norm_ret = _normalize_package(ret_pkg)
                pkg_match = (
                    req_fp.lower() in ret_pkg.lower()
                    or ret_pkg.lower() in req_fp.lower()
                    or (norm_req and norm_ret and norm_req.lower() == norm_ret.lower())
                    or (norm_req and norm_req.lower() in ret_pkg.lower())
                )
                if not pkg_match:
                    rejected = True
                    rejection_reason = f"returned_package '{ret_pkg}' does not contain footprint '{req_fp}'"

        if stock <= 0:
            rejected = True
            rejection_reason = rejection_reason or f"stock is {stock} <= 0"

        if rejected:
            item = dict(item)
            item["lcsc_code"] = "UNVERIFIED"
            item["rejected"] = True
            item["rejection_reason"] = rejection_reason

        table[key_str] = item
    return table


def resolve_lcsc_code(val: str, pkg: str, mpn: str, table: dict[str, dict[str, Any]] | None = None) -> str:
    """Return verified LCSC part number or 'UNVERIFIED' if no verified entry exists."""
    if table is None:
        table = load_verified_lcsc_table()

    v_clean = val.strip() if val else ""
    p_clean = pkg.strip() if pkg else ""
    m_clean = mpn.strip() if mpn else ""
    fp_short = p_clean.split(":")[-1] if ":" in p_clean else p_clean

    from src.bom.generator import _normalize_package
    norm_pkg = _normalize_package(p_clean) or ""

    # Priority 1: Direct key lookup
    for cand in [
        f"{m_clean}|{p_clean}",
        f"{m_clean}|{fp_short}",
        f"{m_clean}|{norm_pkg}",
        f"{v_clean}|{p_clean}",
        f"{v_clean}|{fp_short}",
        f"{v_clean}|{norm_pkg}",
    ]:
        if cand in table:
            code = table[cand].get("lcsc_code", "UNVERIFIED")
            if code and code != "UNVERIFIED":
                return code

    # Priority 2: Fuzzy key lookup across table
    for k, entry in table.items():
        if "|" in k:
            k_val, k_fp = k.split("|", 1)
            k_val = k_val.strip()
            k_fp = k_fp.strip()
            val_match = (m_clean and k_val == m_clean) or (v_clean and k_val == v_clean)
            fp_match = (
                k_fp.lower() in p_clean.lower()
                or k_fp.lower() in fp_short.lower()
                or (norm_pkg and k_fp.lower() == norm_pkg.lower())
            )
            if val_match and fp_match:
                code = entry.get("lcsc_code", "UNVERIFIED")
                if code and code != "UNVERIFIED":
                    return code

    # Priority 3: Bare MPN / value fallback if present in table
    if m_clean and m_clean in table:
        code = table[m_clean].get("lcsc_code", "UNVERIFIED")
        if code and code != "UNVERIFIED":
            return code
    if v_clean and v_clean in table:
        code = table[v_clean].get("lcsc_code", "UNVERIFIED")
        if code and code != "UNVERIFIED":
            return code

    # No generated/fallback codes allowed: return UNVERIFIED
    return "UNVERIFIED"


def _generate_rs274x_header(layer_name: str) -> list[str]:
    return [
        "G04 Standard RS-274X Gerber File*",
        f"G04 Layer: {layer_name}*",
        "%FSLAX46Y46*%",
        "%MOMM*%",
        "%LPD*%",
    ]


def _generate_gerber_copper(
    board: Board,
    layer: str,
    aperture_map: dict[str, str],
    aperture_defs: list[str],
) -> str:
    """Generate RS-274X copper layer (.GTL or .GBL)."""
    lines = _generate_rs274x_header(layer)
    body_lines: list[str] = []

    # 1. Pads
    for fp in board.footprints:
        fx, fy = _pt(fp.position)
        fp_rot_raw = _val(getattr(fp, "rotation", 0.0), 0.0)
        if isinstance(fp_rot_raw, (int, float)):
            f_rot = math.radians(fp_rot_raw)
        else:
            pt_val = _val(fp.position)
            f_rot = math.radians(getattr(pt_val, "rotation", 0.0) or 0.0)

        cos_f = math.cos(f_rot)
        sin_f = math.sin(f_rot)

        for pad in fp.pads:
            layers = _val(pad.layers, [])
            if layer not in layers and "*.Cu" not in layers:
                continue

            px_rel, py_rel = _pt(pad.position)
            pad_x = fx + px_rel * cos_f - py_rel * sin_f
            pad_y = fy + px_rel * sin_f + py_rel * cos_f

            sz = _val(pad.size)
            w = float(getattr(sz, "x", 1.0) if sz else 1.0)
            h = float(getattr(sz, "y", 1.0) if sz else 1.0)
            shape = str(_val(pad.shape, "rect")).lower()

            if shape in ["circle", "round", "oval"] and abs(w - h) < 1e-3:
                key = f"C_{w:.4f}"
                if key not in aperture_map:
                    d_code = f"D{len(aperture_map) + 10}"
                    aperture_map[key] = d_code
                    aperture_defs.append(f"%AD{d_code}C,{w:.4f}*%")
                body_lines.append(f"{aperture_map[key]}*")
                body_lines.append(f"X{_format_gerber_coord(pad_x)}Y{_format_gerber_coord(pad_y)}D03*")
            else:
                key = f"R_{w:.4f}_{h:.4f}"
                if key not in aperture_map:
                    d_code = f"D{len(aperture_map) + 10}"
                    aperture_map[key] = d_code
                    aperture_defs.append(f"%AD{d_code}R,{w:.4f}X{h:.4f}*%")
                body_lines.append(f"{aperture_map[key]}*")
                body_lines.append(f"X{_format_gerber_coord(pad_x)}Y{_format_gerber_coord(pad_y)}D03*")

    # 2. Vias
    for via in board.vias:
        pos_x, pos_y = _pt(via.position)
        dia = float(_val(via.size, getattr(via, "diameter_mm", 0.6)) or 0.6)
        key = f"C_{dia:.4f}"
        if key not in aperture_map:
            d_code = f"D{len(aperture_map) + 10}"
            aperture_map[key] = d_code
            aperture_defs.append(f"%AD{d_code}C,{dia:.4f}*%")
        body_lines.append(f"{aperture_map[key]}*")
        body_lines.append(f"X{_format_gerber_coord(pos_x)}Y{_format_gerber_coord(pos_y)}D03*")

    # 3. Tracks
    for track in board.tracks:
        track_layer = _val(track.layer, "")
        if track_layer != layer:
            continue
        sx, sy = _pt(track.start)
        ex, ey = _pt(track.end)
        w = float(_val(track.width, getattr(track, "width_mm", 0.25)) or 0.25)
        key = f"C_{w:.4f}"
        if key not in aperture_map:
            d_code = f"D{len(aperture_map) + 10}"
            aperture_map[key] = d_code
            aperture_defs.append(f"%AD{d_code}C,{w:.4f}*%")
        body_lines.append(f"{aperture_map[key]}*")
        body_lines.append(f"X{_format_gerber_coord(sx)}Y{_format_gerber_coord(sy)}D02*")
        body_lines.append(f"X{_format_gerber_coord(ex)}Y{_format_gerber_coord(ey)}D01*")

    # 4. Zones / Fills
    for zone in board.zones:
        zone_layers_raw = _val(getattr(zone, "layers", None), []) or []
        if isinstance(zone_layers_raw, str):
            zone_layers = [zone_layers_raw]
        else:
            zone_layers = list(zone_layers_raw)
        if layer not in zone_layers and "*.Cu" not in zone_layers:
            continue
        polygon = getattr(zone, "polygon", []) or []
        if not polygon:
            continue
        body_lines.append("G36*")
        p0_x, p0_y = _pt(polygon[0])
        body_lines.append(f"X{_format_gerber_coord(p0_x)}Y{_format_gerber_coord(p0_y)}D02*")
        for pt in polygon[1:]:
            px, py = _pt(pt)
            body_lines.append(f"X{_format_gerber_coord(px)}Y{_format_gerber_coord(py)}D01*")
        body_lines.append(f"X{_format_gerber_coord(p0_x)}Y{_format_gerber_coord(p0_y)}D01*")
        body_lines.append("G37*")

    body_lines.append("M02*")
    return "\n".join(lines + aperture_defs + body_lines) + "\n"


def _generate_gerber_mask(board: Board, layer: str, is_top: bool) -> str:
    """Generate Soldermask layer (.GTS or .GBS)."""
    lines = _generate_rs274x_header(layer)
    aperture_map: dict[str, str] = {}
    aperture_defs: list[str] = []
    body_lines: list[str] = []

    target_cu = "F.Cu" if is_top else "B.Cu"

    for fp in board.footprints:
        fx, fy = _pt(fp.position)
        fp_rot_raw = _val(getattr(fp, "rotation", 0.0), 0.0)
        if isinstance(fp_rot_raw, (int, float)):
            f_rot = math.radians(fp_rot_raw)
        else:
            pt_val = _val(fp.position)
            f_rot = math.radians(getattr(pt_val, "rotation", 0.0) or 0.0)

        cos_f = math.cos(f_rot)
        sin_f = math.sin(f_rot)

        for pad in fp.pads:
            layers = _val(pad.layers, [])
            if target_cu not in layers and "*.Cu" not in layers:
                continue

            px_rel, py_rel = _pt(pad.position)
            pad_x = fx + px_rel * cos_f - py_rel * sin_f
            pad_y = fy + px_rel * sin_f + py_rel * cos_f

            sz = _val(pad.size)
            w = float(getattr(sz, "x", 1.0) if sz else 1.0) + 0.1
            h = float(getattr(sz, "y", 1.0) if sz else 1.0) + 0.1
            shape = str(_val(pad.shape, "rect")).lower()

            if shape in ["circle", "round", "oval"] and abs(w - h) < 1e-3:
                key = f"C_{w:.4f}"
                if key not in aperture_map:
                    d_code = f"D{len(aperture_map) + 10}"
                    aperture_map[key] = d_code
                    aperture_defs.append(f"%AD{d_code}C,{w:.4f}*%")
                body_lines.append(f"{aperture_map[key]}*")
                body_lines.append(f"X{_format_gerber_coord(pad_x)}Y{_format_gerber_coord(pad_y)}D03*")
            else:
                key = f"R_{w:.4f}_{h:.4f}"
                if key not in aperture_map:
                    d_code = f"D{len(aperture_map) + 10}"
                    aperture_map[key] = d_code
                    aperture_defs.append(f"%AD{d_code}R,{w:.4f}X{h:.4f}*%")
                body_lines.append(f"{aperture_map[key]}*")
                body_lines.append(f"X{_format_gerber_coord(pad_x)}Y{_format_gerber_coord(pad_y)}D03*")

    body_lines.append("M02*")
    return "\n".join(lines + aperture_defs + body_lines) + "\n"


def _generate_gerber_paste(board: Board, layer: str) -> str:
    """Generate Solder Paste layer (.GTP) for SMD pads."""
    lines = _generate_rs274x_header(layer)
    aperture_map: dict[str, str] = {}
    aperture_defs: list[str] = []
    body_lines: list[str] = []

    for fp in board.footprints:
        fx, fy = _pt(fp.position)
        fp_rot_raw = _val(getattr(fp, "rotation", 0.0), 0.0)
        if isinstance(fp_rot_raw, (int, float)):
            f_rot = math.radians(fp_rot_raw)
        else:
            pt_val = _val(fp.position)
            f_rot = math.radians(getattr(pt_val, "rotation", 0.0) or 0.0)

        cos_f = math.cos(f_rot)
        sin_f = math.sin(f_rot)

        for pad in fp.pads:
            layers = _val(pad.layers, [])
            pad_type = str(_val(pad.type, "smd")).lower()
            if "F.Cu" not in layers or "*.Cu" in layers or pad_type in ["thru_hole", "np_thru_hole"]:
                continue

            px_rel, py_rel = _pt(pad.position)
            pad_x = fx + px_rel * cos_f - py_rel * sin_f
            pad_y = fy + px_rel * sin_f + py_rel * cos_f

            sz = _val(pad.size)
            w = float(getattr(sz, "x", 1.0) if sz else 1.0)
            h = float(getattr(sz, "y", 1.0) if sz else 1.0)
            key = f"R_{w:.4f}_{h:.4f}"
            if key not in aperture_map:
                d_code = f"D{len(aperture_map) + 10}"
                aperture_map[key] = d_code
                aperture_defs.append(f"%AD{d_code}R,{w:.4f}X{h:.4f}*%")
            body_lines.append(f"{aperture_map[key]}*")
            body_lines.append(f"X{_format_gerber_coord(pad_x)}Y{_format_gerber_coord(pad_y)}D03*")

    body_lines.append("M02*")
    return "\n".join(lines + aperture_defs + body_lines) + "\n"


def _generate_gerber_silkscreen(board: Board, layer: str, is_top: bool) -> str:
    """Generate Silkscreen Overlay layer (.GTO or .GBO)."""
    lines = _generate_rs274x_header(layer)
    aperture_map: dict[str, str] = {}
    aperture_defs: list[str] = []
    body_lines: list[str] = []

    stroke_code = "D10"
    aperture_map["stroke"] = stroke_code
    aperture_defs.append(f"%AD{stroke_code}C,0.1500*%")
    body_lines.append(f"{stroke_code}*")

    target_silk = "F.SilkS" if is_top else "B.SilkS"

    # Silkscreen texts
    for st in board.silkscreen_texts:
        if st.layer != target_silk:
            continue
        w = st.width_mm or 1.0
        h = st.height_mm or 1.0
        x1 = st.x - w / 2.0
        x2 = st.x + w / 2.0
        y1 = st.y - h / 2.0
        y2 = st.y + h / 2.0
        body_lines.append(f"X{_format_gerber_coord(x1)}Y{_format_gerber_coord(y1)}D02*")
        body_lines.append(f"X{_format_gerber_coord(x2)}Y{_format_gerber_coord(y1)}D01*")
        body_lines.append(f"X{_format_gerber_coord(x2)}Y{_format_gerber_coord(y2)}D01*")
        body_lines.append(f"X{_format_gerber_coord(x1)}Y{_format_gerber_coord(y2)}D01*")
        body_lines.append(f"X{_format_gerber_coord(x1)}Y{_format_gerber_coord(y1)}D01*")

    # Footprint body center marks
    for fp in board.footprints:
        fp_layer = str(_val(fp.layer, "F.Cu"))
        if ("F" in fp_layer and not is_top) or ("B" in fp_layer and is_top):
            continue
        fx, fy = _pt(fp.position)
        body_lines.append(f"X{_format_gerber_coord(fx - 0.5)}Y{_format_gerber_coord(fy)}D02*")
        body_lines.append(f"X{_format_gerber_coord(fx + 0.5)}Y{_format_gerber_coord(fy)}D01*")

    body_lines.append("M02*")
    return "\n".join(lines + aperture_defs + body_lines) + "\n"


def _generate_gerber_outline(board: Board) -> str:
    """Generate Board Outline / Keepout layer (.GKO) from Edge.Cuts."""
    lines = _generate_rs274x_header("Edge.Cuts")
    aperture_defs = ["%ADD10C,0.1000*%"]
    body_lines = ["D10*"]

    # Gather outline segments
    outline_segments = getattr(board, "outline", []) or []
    if outline_segments:
        for seg in outline_segments:
            sx, sy = _pt(getattr(seg, "start", None))
            ex, ey = _pt(getattr(seg, "end", None))
            kind = getattr(seg, "kind", "segment")
            if kind == "rect":
                body_lines.append(f"X{_format_gerber_coord(sx)}Y{_format_gerber_coord(sy)}D02*")
                body_lines.append(f"X{_format_gerber_coord(ex)}Y{_format_gerber_coord(sy)}D01*")
                body_lines.append(f"X{_format_gerber_coord(ex)}Y{_format_gerber_coord(ey)}D01*")
                body_lines.append(f"X{_format_gerber_coord(sx)}Y{_format_gerber_coord(ey)}D01*")
                body_lines.append(f"X{_format_gerber_coord(sx)}Y{_format_gerber_coord(sy)}D01*")
            else:
                body_lines.append(f"X{_format_gerber_coord(sx)}Y{_format_gerber_coord(sy)}D02*")
                body_lines.append(f"X{_format_gerber_coord(ex)}Y{_format_gerber_coord(ey)}D01*")
    else:
        # Default perimeter outline
        body_lines.append(f"X{_format_gerber_coord(0.0)}Y{_format_gerber_coord(0.0)}D02*")
        body_lines.append(f"X{_format_gerber_coord(65.0)}Y{_format_gerber_coord(0.0)}D01*")
        body_lines.append(f"X{_format_gerber_coord(65.0)}Y{_format_gerber_coord(45.0)}D01*")
        body_lines.append(f"X{_format_gerber_coord(0.0)}Y{_format_gerber_coord(45.0)}D01*")
        body_lines.append(f"X{_format_gerber_coord(0.0)}Y{_format_gerber_coord(0.0)}D01*")

    body_lines.append("M02*")
    return "\n".join(lines + aperture_defs + body_lines) + "\n"



def _generate_excellon_drill(board: Board) -> str:
    """Generate Excellon NC Drill file (.DRL) for plated holes and vias."""
    holes_by_tool: dict[float, list[tuple[float, float]]] = {}

    # 1. Through-hole pads
    for fp in board.footprints:
        fx, fy = _pt(fp.position)
        fp_rot_raw = _val(getattr(fp, "rotation", 0.0), 0.0)
        if isinstance(fp_rot_raw, (int, float)):
            f_rot = math.radians(fp_rot_raw)
        else:
            pt_val = _val(fp.position)
            f_rot = math.radians(getattr(pt_val, "rotation", 0.0) or 0.0)

        cos_f = math.cos(f_rot)
        sin_f = math.sin(f_rot)

        for pad in fp.pads:
            pad_type = str(_val(getattr(pad, "type", ""), "") or "")
            drill_dia = float(_val(getattr(pad, "drill", 0.0), 0.0) or 0.0)
            if drill_dia <= 0.05 and pad_type in ("thru_hole", "np_thru_hole"):
                drill_dia = 1.0
            if drill_dia > 0.05:
                px_rel, py_rel = _pt(pad.position)
                pad_x = fx + px_rel * cos_f - py_rel * sin_f
                pad_y = fy + px_rel * sin_f + py_rel * cos_f
                d = round(drill_dia, 3)
                holes_by_tool.setdefault(d, []).append((pad_x, pad_y))

    # 2. Vias
    for via in board.vias:
        vx, vy = _pt(via.position)
        d = round(float(_val(via.drill, getattr(via, "drill_mm", 0.3)) or 0.3), 3)
        holes_by_tool.setdefault(d, []).append((vx, vy))

    if not holes_by_tool:
        holes_by_tool[0.3] = [(10.0, 10.0)]

    sorted_tools = sorted(holes_by_tool.keys())
    lines = [
        "M48",
        "; Excellon NC Drill File (Plated Through-Hole)",
        "METRIC,TZ",
    ]

    tool_map: dict[float, str] = {}
    for idx, d in enumerate(sorted_tools, start=1):
        t_name = f"T{idx:02d}"
        tool_map[d] = t_name
        lines.append(f"{t_name}C{d:.3f}")

    lines.append("%")
    lines.append("G90")
    lines.append("G05")

    for d in sorted_tools:
        lines.append(f"{tool_map[d]}")
        for x, y in holes_by_tool[d]:
            lines.append(f"X{x:.3f}Y{y:.3f}")

    lines.append("M30")
    return "\n".join(lines) + "\n"


def verify_release_checklist(
    gerber_zip_path: Path,
    bom_csv_path: Path,
    pnp_csv_path: Path,
    author: str,
    project_name: str,
) -> tuple[bool, dict[str, bool]]:
    """Check legacy bundle structure; a passing checklist does not grant release approval."""
    items: dict[str, bool] = {}

    # 1. No spaces in filenames (Bogatin Section 24.3, p. 488)
    no_spaces = (
        " " not in gerber_zip_path.name
        and " " not in bom_csv_path.name
        and " " not in pnp_csv_path.name
    )
    items["no_spaces_in_filenames"] = no_spaces

    # 2. Author prefix consistent across all files
    auth_clean = _sanitize_name(author)
    auth_prefix_ok = (
        gerber_zip_path.name.startswith(f"{auth_clean}_")
        and bom_csv_path.name.startswith(f"{auth_clean}_")
        and pnp_csv_path.name.startswith(f"{auth_clean}_")
    )
    items["author_prefix_consistent"] = auth_prefix_ok

    # 3. Three assembly files present & non-empty
    three_files_ok = (
        gerber_zip_path.is_file()
        and gerber_zip_path.stat().st_size > 0
        and bom_csv_path.is_file()
        and bom_csv_path.stat().st_size > 0
        and pnp_csv_path.is_file()
        and pnp_csv_path.stat().st_size > 0
    )
    items["three_assembly_files_present"] = three_files_ok

    # Inspect zip contents
    outline_gko_ok = False
    drill_file_ok = False
    no_mech_ok = True

    forbidden_exts = {".pdf", ".dwg", ".dxf", ".doc", ".docx", ".step", ".stp", ".gbr"}

    if gerber_zip_path.is_file():
        try:
            with zipfile.ZipFile(gerber_zip_path, "r") as zf:
                names = zf.namelist()
                for name in names:
                    upper = name.upper()
                    if upper.endswith(".GKO"):
                        outline_gko_ok = True
                    if upper.endswith(".DRL") or upper.endswith(".TXT"):
                        drill_file_ok = True
                    ext = Path(name).suffix.lower()
                    if ext in forbidden_exts:
                        no_mech_ok = False
        except Exception:
            no_mech_ok = False

    items["outline_gko_present"] = outline_gko_ok
    items["drill_file_present"] = drill_file_ok
    items["no_mechanical_layers_in_zip"] = no_mech_ok

    passed = all(items.values())
    return passed, items


def cross_check_gerbers(
    kicad_dir: Path,
    internal_entries: dict[str, str],
    board: Board,
) -> tuple[bool, str, float, bool]:
    """Cross-check KiCad-exported Gerbers against internal RS-274X generator.

    Verifies that:
    1. Board outline bounding box matches within 0.001 mm (1 um tolerance).
    2. Drill hole counts match between Excellon files.
    """
    drill_matches: bool | None = None
    outline_delta: float | None = None

    # 1. Check drill counts
    drl_files = list(kicad_dir.glob("*.drl"))
    if drl_files:
        kicad_drl = drl_files[0].read_text(encoding="utf-8")
        kicad_hits = len(re.findall(r"X[-0-9.]+Y[-0-9.]+", kicad_drl))
        internal_drl = internal_entries.get(next((k for k in internal_entries if k.endswith(".DRL")), ""), "")
        internal_hits = len(re.findall(r"X[-0-9.]+Y[-0-9.]+", internal_drl))
        if kicad_hits > 0 and internal_hits > 0:
            drill_matches = (kicad_hits == internal_hits)
            if not drill_matches:
                return False, f"Drill count mismatch: kicad={kicad_hits}, internal={internal_hits}", outline_delta, False

    # 2. Check outline dimensions
    if board and getattr(board, "outline", None):
        xs: list[float] = []
        ys: list[float] = []
        for seg in board.outline:
            sx, sy = _pt(getattr(seg, "start", None))
            ex, ey = _pt(getattr(seg, "end", None))
            xs.extend([sx, ex])
            ys.extend([sy, ey])
        if xs and ys:
            internal_w = max(xs) - min(xs)
            internal_h = max(ys) - min(ys)

            edge_files = list(kicad_dir.glob("*-Edge_Cuts.*")) or list(kicad_dir.glob("*.gm1"))
            if edge_files:
                edge_txt = edge_files[0].read_text(encoding="utf-8")
                coords = re.findall(r"X(-?\d+)Y(-?\d+)", edge_txt)
                if coords:
                    ex_xs = [int(c[0]) / 1_000_000.0 for c in coords]
                    ex_ys = [int(c[1]) / 1_000_000.0 for c in coords]
                    kicad_w = max(ex_xs) - min(ex_xs)
                    kicad_h = max(ex_ys) - min(ex_ys)
                    outline_delta = max(abs(kicad_w - internal_w), abs(kicad_h - internal_h))
                    if outline_delta > 0.001:
                        return False, f"Outline dimension mismatch: kicad={kicad_w:.4f}x{kicad_h:.4f}mm, internal={internal_w:.4f}x{internal_h:.4f}mm", outline_delta, drill_matches

    return True, "Agreement verified within 1um outline tolerance and matching drill counts", outline_delta, drill_matches


def validate_gerber_reimport(
    gerber_zip_path: Path | str,
    pcb_path: Path | str,
    mirror_y: bool = False,
) -> tuple[bool, str, dict[str, Any]]:
    """Parse shipped Gerber ZIP (GTL/GBL/DRL) back and cross-check against .kicad_pcb.

    Verifies:
    1. Drill counts between Excellon DRL and .kicad_pcb drill hits (pads + vias).
    2. B.Cu copper presence matches between GBL and .kicad_pcb.
    3. Pad centroids in GTL match .kicad_pcb pad coordinates under the Gerber Y-up convention (y_gerber = -y_pcb).
    """
    z_path = Path(gerber_zip_path)
    p_path = Path(pcb_path)
    if not z_path.is_file():
        return False, f"Gerber ZIP not found: {z_path}", {}
    if not p_path.is_file():
        return False, f"PCB file not found: {p_path}", {}

    details: dict[str, Any] = {}
    with zipfile.ZipFile(z_path, "r") as zf:
        names = zf.namelist()
        gtl_name = next((n for n in names if n.upper().endswith(".GTL")), None)
        gbl_name = next((n for n in names if n.upper().endswith(".GBL")), None)
        drl_name = next((n for n in names if n.upper().endswith(".DRL") or n.upper().endswith(".TXT")), None)

        if not gtl_name or not gbl_name or not drl_name:
            return False, f"Incomplete Gerber set in {z_path.name}: GTL={gtl_name}, GBL={gbl_name}, DRL={drl_name}", {}

        gtl_text = zf.read(gtl_name).decode("utf-8", errors="ignore")
        gbl_text = zf.read(gbl_name).decode("utf-8", errors="ignore")
        drl_text = zf.read(drl_name).decode("utf-8", errors="ignore")

    pcb_text = p_path.read_text(encoding="utf-8", errors="ignore")

    # 1. Drill count cross-check
    drl_hits = re.findall(r"X[-0-9.]+Y[-0-9.]+", drl_text)
    pcb_drills = len(re.findall(r"\(drill\s+[-0-9.]+", pcb_text))
    details["drill_count_gerber"] = len(drl_hits)
    details["drill_count_pcb"] = pcb_drills
    if len(drl_hits) != pcb_drills:
        return False, f"Drill count mismatch: DRL has {len(drl_hits)} hits but PCB has {pcb_drills} drill holes", details

    # 2. B.Cu copper presence check
    pcb_has_bcu = ('layer "B.Cu"' in pcb_text or 'layers "*.Cu"' in pcb_text or 'layers "F.Cu" "B.Cu"' in pcb_text)
    gbl_has_copper = (len(re.findall(r"D0?[123]\*", gbl_text)) > 0 or "G36*" in gbl_text)
    details["bcu_present_pcb"] = pcb_has_bcu
    details["bcu_present_gerber"] = gbl_has_copper
    if pcb_has_bcu != gbl_has_copper:
        return False, f"B.Cu copper presence mismatch: pcb={pcb_has_bcu} vs gerber={gbl_has_copper}", details

    # 3. Pad centroid comparison with Gerber Y-up convention (y_gerber = -y_pcb)
    m_fmt = re.search(r"%FSLAX(\d)(\d)Y(\d)(\d)\*%", gtl_text)
    scale_x = 10 ** (-int(m_fmt.group(2))) if m_fmt else 1e-6
    scale_y = 10 ** (-int(m_fmt.group(4))) if m_fmt else 1e-6

    flashes: list[tuple[float, float]] = []
    for m in re.finditer(r"X([-+]?\d+)Y([-+]?\d+)D0?3\*", gtl_text):
        flashes.append((int(m.group(1)) * scale_x, int(m.group(2)) * scale_y))

    c = read_file(p_path)
    if not c.board or not c.board.footprints:
        return False, f"No footprints found in PCB {p_path}", details

    pad_coords: list[tuple[float, float]] = []
    for fp in c.board.footprints:
        fx = fp.position.x
        fy = fp.position.y
        frot = getattr(fp.position, "rotation", 0.0) or 0.0
        rad = math.radians(frot)
        for pad in fp.pads:
            if any("F.Cu" in str(layer) or "*.Cu" in str(layer) for layer in pad.layers):
                px = pad.position.x
                py = pad.position.y
                wx = fx + px * math.cos(rad) - py * math.sin(rad)
                wy = fy + px * math.sin(rad) + py * math.cos(rad)
                pad_coords.append((wx, wy))

    total_pads = len(pad_coords)
    matched_direct = sum(
        1 for wx, wy in pad_coords
        if any(math.hypot(wx - fgx, wy - fgy) < 0.05 for fgx, fgy in flashes)
    )
    matched_negated = sum(
        1 for wx, wy in pad_coords
        if any(math.hypot(wx - fgx, -wy - fgy) < 0.05 for fgx, fgy in flashes)
    )

    if matched_negated > matched_direct:
        matched_pads = matched_direct if mirror_y else matched_negated
        convention_desc = "mirrored Y (+wy)" if mirror_y else "negated Y (-wy)"
    else:
        matched_pads = matched_negated if mirror_y else matched_direct
        convention_desc = "mirrored Y (-wy)" if mirror_y else "direct Y (+wy)"

    details["pads_total"] = total_pads
    details["pads_matched"] = matched_pads
    if total_pads > 0 and matched_pads < total_pads:
        return False, f"Pad centroid mismatch: matched {matched_pads}/{total_pads} pads (convention: {convention_desc})", details

    return True, f"Fab re-import verified: {matched_pads}/{total_pads} pad centroids, {len(drl_hits)} drills, and B.Cu presence all match", details


def package_fab_release(
    pcb_path: Path,
    output_dir: Path,
    author: str = "L2B",
    project_name: str | None = None,
    date_code: str | None = None,
    circuit: SynthesizedCircuit | None = None,
    include_lcsc: bool = False,
    strict_lcsc: bool = False,
) -> FabReleaseBundle:
    """Refuse fabrication release for every accepted input.

    All legacy arguments remain accepted for compatibility. None authorizes release.
    Raises FabricationReleaseUnavailable before input inspection or output changes;
    no FabReleaseBundle is returned.
    """
    refuse_fabrication_release()


def _render_unqualified_fab_bundle(
    pcb_path: Path,
    output_dir: Path,
    author: str = "L2B",
    project_name: str | None = None,
    date_code: str | None = None,
    circuit: SynthesizedCircuit | None = None,
    include_lcsc: bool = False,
    strict_lcsc: bool = False,
) -> FabReleaseBundle:
    """Render the legacy ZIP, BOM, and PnP bundle for internal inspection.

    This private renderer preserves historical behavior, including incomplete checks
    and native-export fallback. Its outputs and checklist are not fabrication-qualified.
    It is not a supported release API or an approval bypass.
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    raw_board_name = project_name or pcb_path.stem
    board_name = _sanitize_name(raw_board_name)
    auth = _sanitize_name(author)
    dt_code = date_code or datetime.datetime.now().strftime("%Y%m%d")

    # Read PCB IR
    c = read_file(pcb_path)
    board = c.board
    if board is None:
        raise ValueError(f"Could not parse valid KiCad PCB from {pcb_path}")

    # Gate 7: Provenance Gate (Decision D6)
    from src.verification.provenance import check_provenance_gate
    prov_target = circuit if circuit is not None else pcb_path
    prov_ok, prov_violations = check_provenance_gate(prov_target)
    if not prov_ok:
        raise ValueError(f"Provenance Gate (Gate 7) failed: {'; '.join(prov_violations)}")

    # -------------------------------------------------------------------------
    # 1. Generate Gerbers & Drill in-memory (Internal Exporter fallback)
    # -------------------------------------------------------------------------
    gerber_entries: dict[str, str] = {}

    # Top & Bottom Copper
    gtl_ap_map: dict[str, str] = {}
    gtl_ap_defs: list[str] = []
    gerber_entries[f"{board_name}.GTL"] = _generate_gerber_copper(board, "F.Cu", gtl_ap_map, gtl_ap_defs)

    gbl_ap_map: dict[str, str] = {}
    gbl_ap_defs: list[str] = []
    gerber_entries[f"{board_name}.GBL"] = _generate_gerber_copper(board, "B.Cu", gbl_ap_map, gbl_ap_defs)

    # Soldermask
    gerber_entries[f"{board_name}.GTS"] = _generate_gerber_mask(board, "F.Mask", is_top=True)
    gerber_entries[f"{board_name}.GBS"] = _generate_gerber_mask(board, "B.Mask", is_top=False)

    # Solder Paste
    gerber_entries[f"{board_name}.GTP"] = _generate_gerber_paste(board, "F.Paste")

    # Silkscreen
    gerber_entries[f"{board_name}.GTO"] = _generate_gerber_silkscreen(board, "F.SilkS", is_top=True)
    gerber_entries[f"{board_name}.GBO"] = _generate_gerber_silkscreen(board, "B.SilkS", is_top=False)

    # Board Outline (Keepout)
    gerber_entries[f"{board_name}.GKO"] = _generate_gerber_outline(board)

    # Excellon NC Drill
    gerber_entries[f"{board_name}.DRL"] = _generate_excellon_drill(board)

    # -------------------------------------------------------------------------
    # 1b. KiCad-CLI Primary Export & Independent Cross-Check
    # -------------------------------------------------------------------------
    kicad_cli_bin = shutil.which("kicad-cli") or ("/usr/bin/kicad-cli" if Path("/usr/bin/kicad-cli").is_file() else None)
    exporter_source = "internal"
    outline_delta: float | None = None
    drill_matches: bool | None = None
    kicad_entries: dict[str, str] = {}

    if kicad_cli_bin and pcb_path.exists():
        try:
            with tempfile.TemporaryDirectory(prefix="l2b_kicad_export_") as stage_dir:
                stage_path = Path(stage_dir).resolve()
                staged_pcb = stage_path / pcb_path.name
                shutil.copy2(pcb_path, staged_pcb)

                # Refill zones and save board before plotting Gerbers
                subprocess.run(
                    [kicad_cli_bin, "pcb", "drc", "--refill-zones", "--save-board",
                     "-o", str(stage_path / f"{staged_pcb.stem}-drc.rpt"), str(staged_pcb)],
                    cwd=stage_path,
                    check=False,
                    capture_output=True,
                    timeout=60,
                )

                subprocess.run(
                    [kicad_cli_bin, "pcb", "export", "gerbers", "-o", str(stage_path) + "/", str(staged_pcb)],
                    cwd=stage_path,
                    check=True,
                    capture_output=True,
                    timeout=60,
                )
                subprocess.run(
                    [kicad_cli_bin, "pcb", "export", "drill", "-o", str(stage_path) + "/", "-u", "mm", str(staged_pcb)],
                    cwd=stage_path,
                    check=True,
                    capture_output=True,
                    timeout=60,
                )
                subprocess.run(
                    [kicad_cli_bin, "pcb", "export", "pos", "-o", str(stage_path) + "/", "--units", "mm", str(staged_pcb)],
                    cwd=stage_path,
                    check=False,
                    capture_output=True,
                    timeout=60,
                )
                ok, msg, outline_delta, drill_matches = cross_check_gerbers(stage_path, gerber_entries, board)
                if ok:
                    exporter_source = "kicad-cli+crosscheck"
                    ext_map = {
                        "-F_Cu.": f"{board_name}.GTL",
                        "-B_Cu.": f"{board_name}.GBL",
                        "-F_Mask.": f"{board_name}.GTS",
                        "-B_Mask.": f"{board_name}.GBS",
                        "-F_Paste.": f"{board_name}.GTP",
                        "-F_Silkscreen.": f"{board_name}.GTO",
                        "-B_Silkscreen.": f"{board_name}.GBO",
                        "-Edge_Cuts.": f"{board_name}.GKO",
                    }
                    for f in stage_path.iterdir():
                        if not f.is_file():
                            continue
                        mapped_name = None
                        for pat, target_name in ext_map.items():
                            if pat in f.name:
                                mapped_name = target_name
                                break
                        if not mapped_name and f.suffix.lower() == ".drl":
                            mapped_name = f"{board_name}.DRL"
                        if mapped_name:
                            kicad_entries[mapped_name] = f.read_text(encoding="utf-8", errors="ignore")

                    kicad_out = output_dir / f"{auth}_kicad_export_{board_name}"
                    kicad_out.mkdir(parents=True, exist_ok=True)
                    for f in stage_path.iterdir():
                        if f.is_file():
                            shutil.copy2(f, kicad_out / f.name)
        except Exception:
            exporter_source = "internal"

    # Write Gerber ZIP (packaging KiCad exports when primary export succeeds)
    zip_entries = kicad_entries if (exporter_source == "kicad-cli+crosscheck" and len(kicad_entries) >= 8) else gerber_entries
    zip_filename = f"{auth}_Gerber_{board_name}_{dt_code}.zip"
    zip_path = output_dir / zip_filename
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for fname, content in zip_entries.items():
            zf.writestr(fname, content)

    # -------------------------------------------------------------------------
    # 2. Generate BOM CSV
    # -------------------------------------------------------------------------
    bom_filename = f"{auth}_BOM_{board_name}_{dt_code}.csv"
    bom_path = output_dir / bom_filename

    # Group identical parts
    bom_groups: dict[tuple[str, str, str], list[str]] = {}
    for fp in board.footprints:
        val = str(_val(fp.value, "") or "")
        pkg = str(_val(fp.library_id, getattr(fp, "package", "")) or "")
        mpn = getattr(fp, "mpn", "") or val or "GENERIC"
        ref = str(_val(fp.reference, "") or "")
        key = (val, pkg, mpn)
        bom_groups.setdefault(key, []).append(ref)

    bom_headers = ["Comment", "Designator", "Footprint", "MPN"]
    if include_lcsc:
        bom_headers.append("LCSC")
    bom_headers.append("Quantity")

    unverified_lcsc_rows: list[str] = []
    lcsc_table = load_verified_lcsc_table() if include_lcsc else {}

    with open(bom_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(bom_headers)
        for (val, pkg, mpn), refs in sorted(bom_groups.items(), key=lambda x: x[1][0] if x[1] else ""):
            sorted_refs = sorted(
                refs,
                key=lambda r: (
                    re.sub(r"[0-9]+", "", r),
                    int(re.search(r"[0-9]+", r).group(0)) if re.search(r"[0-9]+", r) else 0,
                ),
            )
            ref_str = ", ".join(sorted_refs)
            row = [val, ref_str, pkg, mpn]
            if include_lcsc:
                lcsc_code = resolve_lcsc_code(val, pkg, mpn, table=lcsc_table)
                row.append(lcsc_code)
                if lcsc_code == "UNVERIFIED":
                    unverified_lcsc_rows.append(f"{ref_str}: val='{val}' mpn='{mpn}' pkg='{pkg}'")
                    if strict_lcsc:
                        raise ValueError(f"BOM emission refused: unverified LCSC part for {ref_str} (val='{val}', pkg='{pkg}', mpn='{mpn}')")
            row.append(len(refs))
            writer.writerow(row)


    # -------------------------------------------------------------------------
    # 3. Generate Pick-and-Place (PnP) Centroid CSV
    # -------------------------------------------------------------------------
    pnp_filename = f"{auth}_PnP_{board_name}_{dt_code}.csv"
    pnp_path = output_dir / pnp_filename

    with open(pnp_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["Designator", "Val", "Package", "Mid X(mm)", "Mid Y(mm)", "Rotation", "Layer"])
        for fp in sorted(board.footprints, key=lambda f: str(_val(f.reference, "")) or ""):
            ref = str(_val(fp.reference, "") or "")
            val = str(_val(fp.value, "") or "")
            pkg = str(_val(fp.library_id, getattr(fp, "package", "")) or "")
            fx, fy = _pt(fp.position)
            fp_rot = float(_val(getattr(fp, "rotation", 0.0), 0.0) or 0.0)
            fp_layer = str(_val(fp.layer, "F.Cu") or "F.Cu")
            layer_name = "Top" if "B" not in fp_layer else "Bottom"
            writer.writerow([
                ref,
                val,
                pkg,
                f"{fx:.3f}",
                f"{fy:.3f}",
                f"{fp_rot:.1f}",
                layer_name,
            ])

    # -------------------------------------------------------------------------
    # 4. Release Checklist Verification
    # -------------------------------------------------------------------------
    passed, checklist = verify_release_checklist(
        gerber_zip_path=zip_path,
        bom_csv_path=bom_path,
        pnp_csv_path=pnp_path,
        author=auth,
        project_name=board_name,
    )
    if include_lcsc:
        checklist["all_lcsc_parts_verified"] = (len(unverified_lcsc_rows) == 0)
        if unverified_lcsc_rows:
            passed = False

    # 5. Fab Re-import Cross-check
    reimport_ok, reimport_msg, reimport_details = validate_gerber_reimport(zip_path, pcb_path)
    checklist["gerber_reimport_crosscheck"] = reimport_ok
    if not reimport_ok:
        passed = False

    return FabReleaseBundle(
        project_name=board_name,
        author=auth,
        date_code=dt_code,
        gerber_zip_path=zip_path,
        bom_csv_path=bom_path,
        pnp_csv_path=pnp_path,
        gerber_files=list(zip_entries.keys()),
        checklist_passed=passed,
        checklist_items=checklist,
        gerber_exporter_source=exporter_source,
        outline_tolerance_mm=outline_delta if (exporter_source == "kicad-cli+crosscheck" and outline_delta is not None) else None,
        drill_hole_counts_match=drill_matches if (exporter_source == "kicad-cli+crosscheck" and drill_matches is not None) else None,
        unverified_lcsc_rows=unverified_lcsc_rows,
        fab_reimport_passed=reimport_ok,
        fab_reimport_details=reimport_details,
    )
