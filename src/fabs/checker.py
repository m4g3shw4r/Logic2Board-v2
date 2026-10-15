"""Board verification against manufacturer capability rules."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Union
from src.fabs.models import FabCapabilities, FabCheckResult
from src.fabs.db import load_fab, normalize_fab_name
from src.models.ir import Board, Circuit


PACKAGE_RANK: dict[str, int] = {
    "01005": 1,
    "0201": 2,
    "0402": 3,
    "0603": 4,
    "0805": 5,
    "1206": 6,
}


def extract_board_stats(board: Board) -> dict[str, Any]:
    """Extract physical and geometrical metrics from a Board IR."""
    # 1. Copper layer count
    copper_layers = []
    if board.layers:
        for layer in board.layers:
            name = (layer.name.value or "") if layer.name else ""
            ltype = (layer.type.value or "") if layer.type else ""
            if name.endswith(".Cu") or ltype in ("signal", "mixed", "power"):
                copper_layers.append(name)
    
    if not copper_layers:
        seen_layers = set()
        for t in board.tracks:
            if t.layer and t.layer.value:
                seen_layers.add(t.layer.value)
        for v in board.vias:
            if v.layers and v.layers.value:
                for vl in v.layers.value:
                    seen_layers.add(vl)
        copper_layers = [l for l in seen_layers if l.endswith(".Cu") or "Cu" in l]

    layer_count = max(2, len(copper_layers)) if copper_layers else 2

    # 2. Dimensions from outline or entities
    xs = []
    ys = []
    if board.outline:
        for seg in board.outline:
            if seg.start and seg.start.value:
                xs.append(seg.start.value.x)
                ys.append(seg.start.value.y)
            if seg.end and seg.end.value:
                xs.append(seg.end.value.x)
                ys.append(seg.end.value.y)
            if seg.center and seg.center.value:
                xs.append(seg.center.value.x)
                ys.append(seg.center.value.y)

    if not xs or not ys:
        for t in board.tracks:
            if t.start and t.start.value:
                xs.append(t.start.value.x)
                ys.append(t.start.value.y)
            if t.end and t.end.value:
                xs.append(t.end.value.x)
                ys.append(t.end.value.y)
        for v in board.vias:
            if v.position and v.position.value:
                xs.append(v.position.value.x)
                ys.append(v.position.value.y)
        for fp in board.footprints:
            if fp.position and fp.position.value:
                xs.append(fp.position.value.x)
                ys.append(fp.position.value.y)

    if xs and ys:
        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)
        width_mm = round(max(1.0, max_x - min_x), 2)
        height_mm = round(max(1.0, max_y - min_y), 2)
    else:
        width_mm = 50.0
        height_mm = 50.0

    area_cm2 = round((width_mm * height_mm) / 100.0, 2)

    # 3. Track widths
    track_widths = []
    for t in board.tracks:
        if t.width and t.width.value is not None:
            track_widths.append(float(t.width.value))
    min_trace_mm = min(track_widths) if track_widths else None

    # 4. Via drills and annular rings
    via_drills = []
    annular_rings = []
    for v in board.vias:
        d = float(v.drill.value) if (v.drill and v.drill.value is not None) else None
        s = float(v.size.value) if (v.size and v.size.value is not None) else None
        if d is not None:
            via_drills.append(d)
        if d is not None and s is not None and s > d:
            annular_rings.append((s - d) / 2.0)

    min_drill_mm = min(via_drills) if via_drills else None
    min_annular_ring_mm = min(annular_rings) if annular_rings else None

    # 5. Component pad pitch and packages
    pad_pitches = []
    packages = []
    has_smd = False

    for fp in board.footprints:
        fp_lib = (fp.library_id.value if fp.library_id and fp.library_id.value else "") + " " + (fp.reference.value if fp.reference else "")
        packages.append(fp_lib)
        smd_pads = [p for p in fp.pads if p.type and p.type.value == "smd"]
        if smd_pads:
            has_smd = True
        if len(smd_pads) >= 2:
            coords = []
            for p in smd_pads:
                if p.position and p.position.value:
                    coords.append((p.position.value.x, p.position.value.y))
            for i in range(len(coords)):
                for j in range(i + 1, len(coords)):
                    d = math.hypot(coords[i][0] - coords[j][0], coords[i][1] - coords[j][1])
                    if d > 1e-4:
                        pad_pitches.append(d)

    min_pad_pitch_mm = min(pad_pitches) if pad_pitches else None

    return {
        "layer_count": layer_count,
        "width_mm": width_mm,
        "height_mm": height_mm,
        "area_cm2": area_cm2,
        "min_trace_mm": min_trace_mm,
        "min_drill_mm": min_drill_mm,
        "min_annular_ring_mm": min_annular_ring_mm,
        "min_pad_pitch_mm": min_pad_pitch_mm,
        "packages": packages,
        "has_smd": has_smd,
        "track_count": len(board.tracks),
        "via_count": len(board.vias),
        "footprint_count": len(board.footprints),
    }


def validate_board_against_fab(
    board_or_circuit_or_path: Union[Board, Circuit, str, Path],
    fab: Union[FabCapabilities, str],
    copper_oz: Union[int, float] = 1,
    check_assembly: bool = False,
) -> FabCheckResult:
    """Validate a board against manufacturer constraints and calculate cost/lead time."""
    if isinstance(fab, str):
        fab = load_fab(fab)

    board: Board
    if isinstance(board_or_circuit_or_path, (str, Path)):
        from src.kicad.reader import read_file
        circuit = read_file(board_or_circuit_or_path)
        if not circuit.board:
            raise ValueError(f"No board model found in {board_or_circuit_or_path}")
        board = circuit.board
    elif isinstance(board_or_circuit_or_path, Circuit):
        if not board_or_circuit_or_path.board:
            raise ValueError("Circuit does not contain a board model")
        board = board_or_circuit_or_path.board
    elif isinstance(board_or_circuit_or_path, Board):
        board = board_or_circuit_or_path
    else:
        raise TypeError(f"Unsupported board type: {type(board_or_circuit_or_path)}")

    stats = extract_board_stats(board)
    violations = []
    warnings = []

    # Check 1: Layer count
    layers = stats["layer_count"]
    if layers not in fab.layers:
        violations.append(
            f"Board layer count ({layers}) is not supported by {fab.name} (supports: {fab.layers})"
        )

    # Check 2: Minimum trace width (with copper_oz lookup)
    min_trace = stats["min_trace_mm"]
    copper_key = str(int(copper_oz)) if float(copper_oz).is_integer() else str(copper_oz)
    rule_trace_mm = fab.trace_space.min_trace_mm

    if fab.trace_space.by_copper_oz and copper_key in fab.trace_space.by_copper_oz:
        rule_trace_mm = fab.trace_space.by_copper_oz[copper_key].get("min_trace_mm", rule_trace_mm)

    if min_trace is not None and min_trace < rule_trace_mm - 1e-4:
        violations.append(
            f"Minimum trace width ({min_trace:.3f} mm) is smaller than {fab.name} limit for {copper_key}oz copper ({rule_trace_mm:.3f} mm)"
        )

    # Check 3: Minimum drill diameter
    min_drill = stats["min_drill_mm"]
    if min_drill is not None and min_drill < fab.drill.min_drill_mm - 1e-4:
        violations.append(
            f"Minimum drill size ({min_drill:.3f} mm) is smaller than {fab.name} limit ({fab.drill.min_drill_mm:.3f} mm)"
        )

    # Check 4: Minimum annular ring
    min_annular = stats["min_annular_ring_mm"]
    if min_annular is not None and min_annular < fab.drill.min_annular_ring_mm - 1e-4:
        violations.append(
            f"Minimum annular ring ({min_annular:.3f} mm) is smaller than {fab.name} limit ({fab.drill.min_annular_ring_mm:.3f} mm)"
        )

    # Check 5: Maximum dimensions
    w, h = stats["width_mm"], stats["height_mm"]
    max_dims = fab.panelization.max_panel_size_mm or getattr(fab.panelization, "max_panel_mm", None)
    if max_dims and len(max_dims) == 2:
        max_w, max_h = max_dims
        if (w > max(max_w, max_h)) or (h > max(max_w, max_h)) or (min(w, h) > min(max_w, max_h)):
            violations.append(
                f"Board dimensions ({w:.1f} x {h:.1f} mm) exceed {fab.name} max size ({max_w:.1f} x {max_h:.1f} mm)"
            )

    # Check 6: Assembly minimum pitch
    if fab.assembly and fab.assembly.min_pitch_mm is not None:
        min_pitch = stats["min_pad_pitch_mm"]
        if min_pitch is not None and min_pitch < fab.assembly.min_pitch_mm - 1e-4:
            violations.append(
                f"Component pad pitch ({min_pitch:.3f} mm) is smaller than {fab.name} minimum assembly pitch ({fab.assembly.min_pitch_mm:.3f} mm)"
            )

    # Check 7: Assembly minimum component package size
    if check_assembly:
        if not fab.assembly or not fab.assembly.supported:
            if stats["has_smd"]:
                violations.append(
                    f"SMD assembly is not supported by {fab.name}"
                )
        elif fab.assembly and fab.assembly.min_component_size:
            min_allowed_code = fab.assembly.min_component_size.upper()
            min_allowed_rank = PACKAGE_RANK.get(min_allowed_code, 3)
            seen_pkg_violations = set()
            for pkg in stats["packages"]:
                pkg_upper = pkg.upper()
                for code, rank in PACKAGE_RANK.items():
                    if code in pkg_upper and code not in seen_pkg_violations:
                        if rank < min_allowed_rank:
                            seen_pkg_violations.add(code)
                            violations.append(
                                f"Component package {code} is smaller than {fab.name} minimum supported assembly size ({min_allowed_code})"
                            )

    # Warning: Minimum dimensions (may require panelization)
    if fab.panelization.min_panel_size_mm and len(fab.panelization.min_panel_size_mm) == 2:
        min_w, min_h = fab.panelization.min_panel_size_mm
        if min(w, h) < min(min_w, min_h):
            warnings.append(
                f"Board dimensions ({w:.1f} x {h:.1f} mm) are smaller than {fab.name} single-board limit ({min_w:.1f} x {min_h:.1f} mm); panelization required"
            )

    cost_usd = fab.calculate_cost(layers=layers, area_cm2=stats["area_cm2"], qty=5)
    lead_time_days = fab.calculate_lead_time(layers=layers)

    return FabCheckResult(
        fab_name=fab.name,
        passed=(len(violations) == 0),
        violations=violations,
        warnings=warnings,
        board_stats=stats,
        cost_usd=cost_usd,
        lead_time_days=lead_time_days,
    )
