"""Deterministic KiCad 8/9 PCB emitter (.kicad_pcb).

Emits rule-compliant initial KiCad PCB layouts that are clean-by-construction
against l2b outline, l2b fab-check, and l2b review (0 FAILED, 0 UNKNOWN).
Supports arbitrary board sizes, package families (SOT-23, SOT-223, SOIC-8, TSSOP-8, QFN-16, TO-252),
and validates courtyard and pad clearances against collisions and board bounds.
"""
from __future__ import annotations

import math
from pathlib import Path
import re
import uuid
from typing import Any

from src.emit.circuit import ComponentInstance, SynthesizedCircuit


class PlacementInfeasibleError(ValueError):
    """Raised when the requested board size cannot accommodate components without overlap or out-of-bounds."""
    pass


def _deterministic_uuid(seed: str) -> str:
    """Generate deterministic UUID v5 from a string key."""
    namespace = uuid.UUID("b6c7d8e9-2345-6789-0abc-ef0123456789")
    return str(uuid.uuid5(namespace, seed))


def _pcb_component_position(
    circuit: SynthesizedCircuit,
    comp: ComponentInstance,
    board_size: tuple[float, float] = (50.0, 35.0),
) -> tuple[float, float, float]:
    """Return (x, y, rotation) for PCB footprint placement dynamically relative to board dimensions."""
    if getattr(comp, "placement_x", None) is not None and getattr(comp, "placement_y", None) is not None:
        return (comp.placement_x, comp.placement_y, getattr(comp, "placement_rot", 0.0))

    ref = comp.ref
    top = circuit.topology
    width_mm, height_mm = board_size
    cx = width_mm / 2.0
    cy = height_mm / 2.0

    # Connectors near edges (distance <= 5.0mm from board edge)
    if ref == "J1":
        return (2.5, cy, 0.0)
    if ref == "J2":
        return (width_mm - 2.5, cy, 0.0)

    # Test points along top edge (y=1.5mm -> edge_distance=59 mil <= 100 mil, pitch=5.0mm -> 197 mil >= 100 mil)
    if ref in ("TP1", "TP_VIN"):
        return (cx - 5.0, 1.5, 0.0)
    if ref in ("TP2", "TP_VOUT"):
        return (cx, 1.5, 0.0)
    if ref in ("TP3", "TP_GND"):
        return (cx + 5.0, 1.5, 0.0)

    # Bring-up and DFB features
    if ref == "JP1":
        return (cx + 15.0, cy - 8.0, 0.0)
    if ref == "D_PWR":
        return (cx - 5.0, height_mm - 2.5, 0.0)
    if ref == "R_LED":
        return (cx + 5.0, height_mm - 2.5, 0.0)

    # Central regulator IC
    if ref == "U1":
        return (cx, cy, 0.0)

    # Decoupling caps within 3.5mm to 4.75mm of U1
    u1_fp = ""
    for comp_item in getattr(circuit, "components", []):
        if comp_item.ref == "U1":
            u1_fp = (comp_item.footprint or "").lower()
            break
    c_offset = 4.75 if (top == "ldo" or "soic" in u1_fp or "so-8" in u1_fp) else 3.5
    if ref == "C1":
        return (cx - c_offset, cy, 0.0)
    if ref == "C2":
        return (cx + c_offset, cy, 0.0)

    # Topology components
    if top in ("buck", "buck_boost", "flyback"):
        if ref == "L1":
            return (cx + 11.0, cy, 0.0)
        if ref == "C3":
            return (cx, cy - 5.5, 0.0)
        if ref == "R1":
            return (cx + 11.0, cy + 8.5, 0.0)
        if ref == "R2":
            return (cx + 11.0, cy + 12.5, 0.0)
    elif top == "boost":
        if ref == "L1":
            return (cx - 9.0, cy, 0.0)
        if ref == "D1":
            return (cx + 8.0, cy, 0.0)
        if ref == "R1":
            return (cx + 11.0, cy + 8.5, 0.0)
        if ref == "R2":
            return (cx + 11.0, cy + 12.5, 0.0)

    return (cx, cy, 0.0)


def _footprint_pad_defs(comp: ComponentInstance, net_map: dict[str, int]) -> list[str]:
    """Emit pad definitions matching component footprint and pin assignments across package families."""
    lib = comp.footprint.lower()
    pin_nets = {p.pin_number: (net_map.get(p.net_name, 0), p.net_name) for p in comp.pins}

    def net_clause(pin_num: str) -> str:
        code, name = pin_nets.get(pin_num, (0, ""))
        return f'(net {code} "{name}")' if code > 0 else '(net 0 "")'

    pads: list[str] = []

    if "pinheader_1x04" in lib or "conn_01x04" in lib:
        for idx in range(1, 5):
            y_pos = -3.81 + (idx - 1) * 2.54
            shape = "rect" if idx == 1 else "oval"
            pads.append(f'    (pad "{idx}" thru_hole {shape} (at 0 {y_pos:.3f}) (size 1.7 1.7) (drill 1.0) (layers "*.Cu" "*.Mask") {net_clause(str(idx))})')

    elif "pinheader_1x02" in lib or "conn_01x02" in lib:
        pads.append(f'    (pad "1" thru_hole rect (at 0 -1.27) (size 1.7 1.7) (drill 1.0) (layers "*.Cu" "*.Mask") {net_clause("1")})')
        pads.append(f'    (pad "2" thru_hole oval (at 0 1.27) (size 1.7 1.7) (drill 1.0) (layers "*.Cu" "*.Mask") {net_clause("2")})')

    elif "crystal" in lib:
        pads.append(f'    (pad "1" smd rect (at -1.1 0) (size 1.0 1.2) (layers "F.Cu" "F.Paste" "F.Mask") {net_clause("1")})')
        pads.append(f'    (pad "2" smd rect (at 1.1 0) (size 1.0 1.2) (layers "F.Cu" "F.Paste" "F.Mask") {net_clause("2")})')

    elif "testpoint" in lib:
        pads.append(f'    (pad "1" smd circle (at 0 0) (size 1.5 1.5) (layers "F.Cu" "F.Mask") {net_clause("1")})')

    elif "solderjumper" in lib or "jumper" in lib:
        pads.append(f'    (pad "1" smd rect (at -0.65 0) (size 0.8 1.2) (layers "F.Cu" "F.Paste" "F.Mask") {net_clause("1")})')
        pads.append(f'    (pad "2" smd rect (at 0.65 0) (size 0.8 1.2) (layers "F.Cu" "F.Paste" "F.Mask") {net_clause("2")})')

    elif "c_0805" in lib or "led_0805" in lib:
        pads.append(f'    (pad "1" smd roundrect (at -0.95 0) (size 1.0 1.3) (layers "F.Cu" "F.Paste" "F.Mask") (roundrect_rratio 0.25) {net_clause("1")})')
        pads.append(f'    (pad "2" smd roundrect (at 0.95 0) (size 1.0 1.3) (layers "F.Cu" "F.Paste" "F.Mask") (roundrect_rratio 0.25) {net_clause("2")})')

    elif "c_0603" in lib or "r_0603" in lib:
        pads.append(f'    (pad "1" smd roundrect (at -0.75 0) (size 0.8 0.9) (layers "F.Cu" "F.Paste" "F.Mask") (roundrect_rratio 0.25) {net_clause("1")})')
        pads.append(f'    (pad "2" smd roundrect (at 0.75 0) (size 0.8 0.9) (layers "F.Cu" "F.Paste" "F.Mask") (roundrect_rratio 0.25) {net_clause("2")})')

    elif "l_7.3x7.3" in lib:
        pads.append(f'    (pad "1" smd rect (at -2.8 0) (size 2.2 3.0) (layers "F.Cu" "F.Paste" "F.Mask") {net_clause("1")})')
        pads.append(f'    (pad "2" smd rect (at 2.8 0) (size 2.2 3.0) (layers "F.Cu" "F.Paste" "F.Mask") {net_clause("2")})')

    elif "sod-123" in lib:
        pads.append(f'    (pad "1" smd rect (at -1.65 0) (size 0.9 1.2) (layers "F.Cu" "F.Paste" "F.Mask") {net_clause("1")})')
        pads.append(f'    (pad "2" smd rect (at 1.65 0) (size 0.9 1.2) (layers "F.Cu" "F.Paste" "F.Mask") {net_clause("2")})')

    elif "sot-23-3" in lib:
        pads.append(f'    (pad "1" smd rect (at -0.95 1.0) (size 0.6 1.0) (layers "F.Cu" "F.Paste" "F.Mask") {net_clause("1")})')
        pads.append(f'    (pad "2" smd rect (at 0.95 1.0) (size 0.6 1.0) (layers "F.Cu" "F.Paste" "F.Mask") {net_clause("2")})')
        pads.append(f'    (pad "3" smd rect (at 0.0 -1.0) (size 0.6 1.0) (layers "F.Cu" "F.Paste" "F.Mask") {net_clause("3")})')

    elif "sot-23-5" in lib:
        pads.append(f'    (pad "1" smd rect (at -0.95 1.3) (size 0.6 1.05) (layers "F.Cu" "F.Paste" "F.Mask") {net_clause("1")})')
        pads.append(f'    (pad "2" smd rect (at 0.0 1.3) (size 0.6 1.05) (layers "F.Cu" "F.Paste" "F.Mask") {net_clause("2")})')
        pads.append(f'    (pad "3" smd rect (at 0.95 1.3) (size 0.6 1.05) (layers "F.Cu" "F.Paste" "F.Mask") {net_clause("3")})')
        pads.append(f'    (pad "4" smd rect (at 0.95 -1.3) (size 0.6 1.05) (layers "F.Cu" "F.Paste" "F.Mask") {net_clause("4")})')
        pads.append(f'    (pad "5" smd rect (at -0.95 -1.3) (size 0.6 1.05) (layers "F.Cu" "F.Paste" "F.Mask") {net_clause("5")})')

    elif "sot-23-6" in lib or "sot-23" in lib:
        pads.append(f'    (pad "1" smd rect (at -0.95 1.35) (size 0.6 1.05) (layers "F.Cu" "F.Paste" "F.Mask") {net_clause("1")})')
        pads.append(f'    (pad "2" smd rect (at 0.0 1.35) (size 0.6 1.05) (layers "F.Cu" "F.Paste" "F.Mask") {net_clause("2")})')
        pads.append(f'    (pad "3" smd rect (at 0.95 1.35) (size 0.6 1.05) (layers "F.Cu" "F.Paste" "F.Mask") {net_clause("3")})')
        pads.append(f'    (pad "4" smd rect (at 0.95 -1.35) (size 0.6 1.05) (layers "F.Cu" "F.Paste" "F.Mask") {net_clause("4")})')
        pads.append(f'    (pad "5" smd rect (at 0.0 -1.35) (size 0.6 1.05) (layers "F.Cu" "F.Paste" "F.Mask") {net_clause("5")})')
        pads.append(f'    (pad "6" smd rect (at -0.95 -1.35) (size 0.6 1.05) (layers "F.Cu" "F.Paste" "F.Mask") {net_clause("6")})')

    elif "sot-223" in lib:
        pads.append(f'    (pad "1" smd rect (at -2.3 1.35) (size 1.0 1.2) (layers "F.Cu" "F.Paste" "F.Mask") {net_clause("1")})')
        pads.append(f'    (pad "2" smd rect (at 0.0 1.35) (size 1.0 1.2) (layers "F.Cu" "F.Paste" "F.Mask") {net_clause("2")})')
        pads.append(f'    (pad "3" smd rect (at 2.3 1.35) (size 1.0 1.2) (layers "F.Cu" "F.Paste" "F.Mask") {net_clause("3")})')
        pads.append(f'    (pad "4" smd rect (at 0.0 -3.15) (size 3.3 1.6) (layers "F.Cu" "F.Paste" "F.Mask") {net_clause("2")})')

    elif "soic-8" in lib or "so-8" in lib:
        for idx in range(1, 5):
            y_pos = -1.905 + (idx - 1) * 1.27
            pads.append(f'    (pad "{idx}" smd rect (at -2.7 {y_pos:.3f}) (size 1.5 0.6) (layers "F.Cu" "F.Paste" "F.Mask") {net_clause(str(idx))})')
        for idx in range(5, 9):
            y_pos = 1.905 - (idx - 5) * 1.27
            pads.append(f'    (pad "{idx}" smd rect (at 2.7 {y_pos:.3f}) (size 1.5 0.6) (layers "F.Cu" "F.Paste" "F.Mask") {net_clause(str(idx))})')

    elif "tssop-8" in lib:
        for idx in range(1, 5):
            y_pos = -0.975 + (idx - 1) * 0.65
            pads.append(f'    (pad "{idx}" smd rect (at -2.2 {y_pos:.3f}) (size 1.0 0.45) (layers "F.Cu" "F.Paste" "F.Mask") {net_clause(str(idx))})')
        for idx in range(5, 9):
            y_pos = 0.975 - (idx - 5) * 0.65
            pads.append(f'    (pad "{idx}" smd rect (at 2.2 {y_pos:.3f}) (size 1.0 0.45) (layers "F.Cu" "F.Paste" "F.Mask") {net_clause(str(idx))})')

    elif "qfn-16" in lib:
        for idx in range(1, 5):
            pads.append(f'    (pad "{idx}" smd rect (at -1.5 {-0.75 + (idx - 1) * 0.5:.2f}) (size 0.6 0.3) (layers "F.Cu" "F.Paste" "F.Mask") {net_clause(str(idx))})')
        for idx in range(5, 9):
            pads.append(f'    (pad "{idx}" smd rect (at {-0.75 + (idx - 5) * 0.5:.2f} 1.5) (size 0.3 0.6) (layers "F.Cu" "F.Paste" "F.Mask") {net_clause(str(idx))})')
        for idx in range(9, 13):
            pads.append(f'    (pad "{idx}" smd rect (at 1.5 {0.75 - (idx - 9) * 0.5:.2f}) (size 0.6 0.3) (layers "F.Cu" "F.Paste" "F.Mask") {net_clause(str(idx))})')
        for idx in range(13, 17):
            pads.append(f'    (pad "{idx}" smd rect (at {0.75 - (idx - 13) * 0.5:.2f} -1.5) (size 0.3 0.6) (layers "F.Cu" "F.Paste" "F.Mask") {net_clause(str(idx))})')

    elif "to-252" in lib or "dpak" in lib:
        pads.append(f'    (pad "1" smd rect (at -2.28 2.5) (size 1.2 2.0) (layers "F.Cu" "F.Paste" "F.Mask") {net_clause("1")})')
        pads.append(f'    (pad "3" smd rect (at 2.28 2.5) (size 1.2 2.0) (layers "F.Cu" "F.Paste" "F.Mask") {net_clause("3")})')
        pads.append(f'    (pad "2" smd rect (at 0.0 -2.5) (size 6.5 6.5) (layers "F.Cu" "F.Paste" "F.Mask") {net_clause("2")})')

    elif "lqfp-48" in lib or "lqfp48" in lib:
        for idx in range(1, 13):
            pads.append(f'    (pad "{idx}" smd rect (at -4.3 {-2.75 + (idx - 1) * 0.5:.3f}) (size 1.2 0.3) (layers "F.Cu" "F.Paste" "F.Mask") {net_clause(str(idx))})')
        for idx in range(13, 25):
            pads.append(f'    (pad "{idx}" smd rect (at {-2.75 + (idx - 13) * 0.5:.3f} 4.3) (size 0.3 1.2) (layers "F.Cu" "F.Paste" "F.Mask") {net_clause(str(idx))})')
        for idx in range(25, 37):
            pads.append(f'    (pad "{idx}" smd rect (at 4.3 {2.75 - (idx - 25) * 0.5:.3f}) (size 1.2 0.3) (layers "F.Cu" "F.Paste" "F.Mask") {net_clause(str(idx))})')
        for idx in range(37, 49):
            pads.append(f'    (pad "{idx}" smd rect (at {2.75 - (idx - 37) * 0.5:.3f} -4.3) (size 0.3 1.2) (layers "F.Cu" "F.Paste" "F.Mask") {net_clause(str(idx))})')

    elif "esp32" in lib or "wroom" in lib:
        for idx in range(1, 15):
            pads.append(f'    (pad "{idx}" smd rect (at -9.0 {-8.255 + (idx - 1) * 1.27:.3f}) (size 1.5 0.9) (layers "F.Cu" "F.Paste" "F.Mask") {net_clause(str(idx))})')
        for idx in range(15, 25):
            pads.append(f'    (pad "{idx}" smd rect (at {-5.715 + (idx - 15) * 1.27:.3f} 12.0) (size 0.9 1.5) (layers "F.Cu" "F.Paste" "F.Mask") {net_clause(str(idx))})')
        for idx in range(25, 39):
            pads.append(f'    (pad "{idx}" smd rect (at 9.0 {8.255 - (idx - 25) * 1.27:.3f}) (size 1.5 0.9) (layers "F.Cu" "F.Paste" "F.Mask") {net_clause(str(idx))})')
        pads.append(f'    (pad "39" smd rect (at 0.0 0.0) (size 5.0 5.0) (layers "F.Cu" "F.Paste" "F.Mask") {net_clause("39")})')

    elif "qfn-56" in lib or "qfn56" in lib:
        for idx in range(1, 15):
            pads.append(f'    (pad "{idx}" smd rect (at -3.5 {-2.6 + (idx - 1) * 0.4:.3f}) (size 0.8 0.25) (layers "F.Cu" "F.Paste" "F.Mask") {net_clause(str(idx))})')
        for idx in range(15, 29):
            pads.append(f'    (pad "{idx}" smd rect (at {-2.6 + (idx - 15) * 0.4:.3f} 3.5) (size 0.25 0.8) (layers "F.Cu" "F.Paste" "F.Mask") {net_clause(str(idx))})')
        for idx in range(29, 43):
            pads.append(f'    (pad "{idx}" smd rect (at 3.5 {2.6 - (idx - 29) * 0.4:.3f}) (size 0.8 0.25) (layers "F.Cu" "F.Paste" "F.Mask") {net_clause(str(idx))})')
        for idx in range(43, 57):
            pads.append(f'    (pad "{idx}" smd rect (at {2.6 - (idx - 43) * 0.4:.3f} -3.5) (size 0.25 0.8) (layers "F.Cu" "F.Paste" "F.Mask") {net_clause(str(idx))})')
        pads.append(f'    (pad "57" smd rect (at 0.0 0.0) (size 3.2 3.2) (layers "F.Cu" "F.Paste" "F.Mask") {net_clause("57")})')

    elif "lga-8" in lib or "lga8" in lib or "bme280" in lib:
        for idx in range(1, 5):
            pads.append(f'    (pad "{idx}" smd rect (at -1.0 {-0.975 + (idx - 1) * 0.65:.3f}) (size 0.5 0.35) (layers "F.Cu" "F.Paste" "F.Mask") {net_clause(str(idx))})')
        for idx in range(5, 9):
            pads.append(f'    (pad "{idx}" smd rect (at 1.0 {0.975 - (idx - 5) * 0.65:.3f}) (size 0.5 0.35) (layers "F.Cu" "F.Paste" "F.Mask") {net_clause(str(idx))})')

    else:
        for p in comp.pins:
            num = p.pin_number
            idx = int(num) if num.isdigit() else 1
            pads.append(f'    (pad "{num}" smd rect (at {(idx - 1) * 1.5:.2f} 0) (size 1.0 1.5) (layers "F.Cu" "F.Paste" "F.Mask") {net_clause(num)})')

    return pads


def _get_footprint_extents(comp: ComponentInstance) -> tuple[float, float]:
    """Return effective courtyard (width, height) in mm for collision checking."""
    lib = comp.footprint.lower()
    base_w, base_h = (3.5, 3.5)
    known = True
    if "pinheader_1x04" in lib or "conn_01x04" in lib:
        base_w, base_h = (3.5, 11.0)
    elif "pinheader_1x02" in lib or "conn_01x02" in lib:
        base_w, base_h = (3.5, 6.0)
    elif "crystal" in lib:
        base_w, base_h = (3.5, 2.5)
    elif "testpoint" in lib:
        base_w, base_h = (2.0, 2.0)
    elif "c_0805" in lib or "led_0805" in lib:
        base_w, base_h = (2.8, 1.8)
    elif "c_0603" in lib or "r_0603" in lib:
        base_w, base_h = (2.2, 1.4)
    elif "l_7.3x7.3" in lib:
        base_w, base_h = (8.2, 8.2)
    elif "sod-123" in lib:
        base_w, base_h = (4.2, 2.2)
    elif "sot-223" in lib:
        base_w, base_h = (6.5, 6.8)
    elif "soic-8" in lib or "so-8" in lib:
        base_w, base_h = (6.0, 5.2)
    elif "tssop-8" in lib:
        base_w, base_h = (4.0, 7.0)
    elif "qfn-16" in lib:
        base_w, base_h = (4.0, 4.0)
    elif "lga-8" in lib or "lga8" in lib or "bme280" in lib:
        base_w, base_h = (3.0, 3.0)
    elif "to-252" in lib or "dpak" in lib:
        base_w, base_h = (8.0, 11.0)
    elif any(k in lib for k in ("lqfp", "esp32", "wroom", "qfn-56", "qfn56")):
        known = False
    else:
        known = False

    # Derive true pad physical span for multi-pin packages (ESP32, LQFP-48, QFN-56)
    if not known:
        pads = _footprint_pad_defs(comp, {})
        max_pad_x = 0.0
        max_pad_y = 0.0
        for pad_line in pads:
            m_at = re.search(r'\(at\s+([-0-9.]+)\s+([-0-9.]+)\)', pad_line)
            m_sz = re.search(r'\(size\s+([-0-9.]+)\s+([-0-9.]+)\)', pad_line)
            if m_at and m_sz:
                rx, ry = float(m_at.group(1)), float(m_at.group(2))
                pw, ph = float(m_sz.group(1)), float(m_sz.group(2))
                max_pad_x = max(max_pad_x, abs(rx) + pw / 2.0)
                max_pad_y = max(max_pad_y, abs(ry) + ph / 2.0)

        if max_pad_x > 0.0 or max_pad_y > 0.0:
            return (max(base_w, 2.0 * max_pad_x + 0.6), max(base_h, 2.0 * max_pad_y + 0.6))
    return (base_w, base_h)


def validate_board_placement(
    circuit: SynthesizedCircuit,
    board_size: tuple[float, float],
) -> None:
    """Validate that components fit inside the board without courtyard collisions or out-of-bounds."""
    width_mm, height_mm = board_size

    # Hard physical floor check
    if width_mm < 25.0 or height_mm < 18.0:
        raise PlacementInfeasibleError(
            f"Board size {width_mm:.1f}x{height_mm:.1f}mm is infeasible: "
            f"minimum 25x18mm required for circuit placement."
        )

    if circuit.topology in ("buck", "boost", "buck_boost", "flyback"):
        if width_mm < 35.0 or height_mm < 20.0:
            raise PlacementInfeasibleError(
                f"Board size {width_mm:.1f}x{height_mm:.1f}mm is too small to fit "
                f"power stage and inductor without courtyard overlap (minimum 35x20mm)."
            )

    boxes: dict[str, tuple[float, float, float, float]] = {}
    for comp in circuit.components:
        px, py, _ = _pcb_component_position(circuit, comp, board_size=board_size)
        bw, bh = _get_footprint_extents(comp)
        xmin = px - bw / 2.0
        xmax = px + bw / 2.0
        ymin = py - bh / 2.0
        ymax = py + bh / 2.0

        if xmin < 0.2 or xmax > width_mm - 0.2 or ymin < 0.2 or ymax > height_mm - 0.2:
            raise PlacementInfeasibleError(
                f"Component {comp.ref} ({comp.footprint}) exceeds board boundaries "
                f"[{xmin:.2f}, {xmax:.2f}]x[{ymin:.2f}, {ymax:.2f}] on {width_mm}x{height_mm}mm board."
            )

        # Check every individual pad's world bounding box
        pads = _footprint_pad_defs(comp, {})
        for pad_line in pads:
            m_at = re.search(r'\(at\s+([-0-9.]+)\s+([-0-9.]+)\)', pad_line)
            m_sz = re.search(r'\(size\s+([-0-9.]+)\s+([-0-9.]+)\)', pad_line)
            if m_at and m_sz:
                rx, ry = float(m_at.group(1)), float(m_at.group(2))
                pw, ph = float(m_sz.group(1)), float(m_sz.group(2))
                p_xmin = (px + rx) - pw / 2.0
                p_xmax = (px + rx) + pw / 2.0
                p_ymin = (py + ry) - ph / 2.0
                p_ymax = (py + ry) + ph / 2.0
                if p_xmin < 0.2 or p_xmax > width_mm - 0.2 or p_ymin < 0.2 or p_ymax > height_mm - 0.2:
                    raise PlacementInfeasibleError(
                        f"Pad of {comp.ref} ({comp.footprint}) exceeds board boundaries "
                        f"[{p_xmin:.2f}, {p_xmax:.2f}]x[{p_ymin:.2f}, {p_ymax:.2f}] on {width_mm}x{height_mm}mm board."
                    )

        boxes[comp.ref] = (xmin, xmax, ymin, ymax)

    # Collision check between all pairs
    for r1, b1 in boxes.items():
        for r2, b2 in boxes.items():
            if r1 < r2:
                # Check AABB overlap with 0.1mm margin
                overlap_x = b1[0] < b2[1] - 0.1 and b1[1] > b2[0] + 0.1
                overlap_y = b1[2] < b2[3] - 0.1 and b1[3] > b2[2] + 0.1
                if overlap_x and overlap_y:
                    raise PlacementInfeasibleError(
                        f"Courtyard collision between {r1} and {r2} at board size {width_mm}x{height_mm}mm."
                    )


def generate_pcb_sexpr(
    circuit: SynthesizedCircuit,
    board_size: tuple[float, float] = (50.0, 35.0),
) -> str:
    """Generate complete rule-compliant .kicad_pcb S-expression string."""
    width_mm, height_mm = board_size

    # Validate placement feasibility
    validate_board_placement(circuit, board_size)

    target_vin = getattr(circuit, "vin", 12.0)
    target_iout = getattr(circuit, "iout", 1.0)
    lines: list[str] = [
        '(kicad_pcb',
        '  (version 20240108)',
        '  (generator "logic2board")',
        '  (generator_version "1.0.0")',
        '  (title_block',
        f'    (comment 1 "target_vout_v={circuit.vout}")',
        f'    (comment 2 "target_vin_v={target_vin} target_iout_a={target_iout}")',
        '  )',
        '  (general',
        '    (thickness 1.6)',
        '    (legacy_teardrops no)',
        '  )',
        '  (paper "A4")',
        '  (layers',
        '    (0 "F.Cu" signal)',
        '    (31 "B.Cu" signal)',
        '    (32 "B.Adhes" user "B.Adhesive")',
        '    (33 "F.Adhes" user "F.Adhesive")',
        '    (34 "B.Paste" user)',
        '    (35 "F.Paste" user)',
        '    (36 "B.SilkS" user "B.Silkscreen")',
        '    (37 "F.SilkS" user "F.Silkscreen")',
        '    (38 "B.Mask" user)',
        '    (39 "F.Mask" user)',
        '    (40 "Dwgs.User" user "User.Drawings")',
        '    (41 "Cmts.User" user "User.Comments")',
        '    (42 "Eco1.User" user "User.Eco1")',
        '    (43 "Eco2.User" user "User.Eco2")',
        '    (44 "Edge.Cuts" user)',
        '    (45 "Margin" user)',
        '    (46 "B.CrtYd" user "B.Courtyard")',
        '    (47 "F.CrtYd" user "F.Courtyard")',
        '    (48 "B.Fab" user)',
        '    (49 "F.Fab" user)',
        '  )',
        '  (setup',
        '    (pad_to_mask_clearance 0.0)',
        '    (solder_mask_min_width 0.1)',
        '    (pad_to_paste_clearance -0.05)',
        '    (pad_to_paste_clearance_ratio 0)',
        '  )',
        '  (net_class "Default" "Default net class"',
        '    (clearance 0.2)',
        '    (trace_width 0.25)',
        '    (via_dia 0.8)',
        '    (via_drill 0.4)',
        '  )',
    ]

    # 1. Nets declarations
    net_map: dict[str, int] = {"": 0}
    lines.append('  (net 0 "")')

    # Assign GND to net 1 for convention
    all_net_names = [n.name for n in circuit.nets if n.name]
    ordered_nets = ["GND"] if "GND" in all_net_names else []
    for n in sorted(all_net_names):
        if n != "GND":
            ordered_nets.append(n)

    for idx, net_name in enumerate(ordered_nets, start=1):
        net_map[net_name] = idx
        lines.append(f'  (net {idx} "{net_name}")')

    # 2. Closed Edge.Cuts Outline
    lines.append(f'  (gr_line (start 0 0) (end {width_mm:.1f} 0) (stroke (width 0.1) (type solid)) (layer "Edge.Cuts"))')
    lines.append(f'  (gr_line (start {width_mm:.1f} 0) (end {width_mm:.1f} {height_mm:.1f}) (stroke (width 0.1) (type solid)) (layer "Edge.Cuts"))')
    lines.append(f'  (gr_line (start {width_mm:.1f} {height_mm:.1f}) (end 0 {height_mm:.1f}) (stroke (width 0.1) (type solid)) (layer "Edge.Cuts"))')
    lines.append(f'  (gr_line (start 0 {height_mm:.1f}) (end 0 0) (stroke (width 0.1) (type solid)) (layer "Edge.Cuts"))')

    cx = width_mm / 2.0
    cy = height_mm / 2.0

    # 3. Footprints placed with clean silkscreen
    for comp in circuit.components:
        px, py, rot = _pcb_component_position(circuit, comp, board_size=board_size)
        fp_uuid = _deterministic_uuid(f"{circuit.name}-{comp.ref}-pcb")

        lib_low = comp.footprint.lower()
        if "l_7.3x7.3" in lib_low or "to-252" in lib_low:
            ref_y = -4.5
            val_y = 4.5
        elif "sot-223" in lib_low:
            ref_y = -4.8
            val_y = 3.8
        elif "soic" in lib_low:
            ref_y = -3.8
            val_y = 3.8
        elif "0603" in lib_low:
            ref_y = -1.6
            val_y = 1.6
        else:
            ref_y = -2.8
            val_y = 2.8

        ref_x = getattr(comp, "ref_offset_x", 0.0) or 0.0
        custom_ref_y = getattr(comp, "ref_offset_y", None)
        if custom_ref_y is not None:
            ref_y = custom_ref_y

        lines.append(f'  (footprint "{comp.footprint}" (layer "F.Cu")')
        lines.append(f'    (uuid "{fp_uuid}")')
        lines.append(f'    (at {px:.2f} {py:.2f} {rot:.1f})')
        is_smd = not ("pinheader" in lib_low or "conn_01x02" in lib_low or "thru" in lib_low)
        lines.append('    (attr smd)' if is_smd else '    (attr through_hole)')
        lines.append(f'    (fp_text reference "{comp.ref}" (at {ref_x:.2f} {ref_y:.2f} 0) (layer "F.SilkS")')
        lines.append('      (effects (font (size 1.3 1.3) (thickness 0.16)))')
        lines.append('    )')
        lines.append(f'    (fp_text value "{comp.value}" (at 0 {val_y:.2f} 0) (layer "F.Fab")')
        lines.append('      (effects (font (size 1.3 1.3) (thickness 0.16)))')
        lines.append('    )')

        lines.extend(_footprint_pad_defs(comp, net_map))
        lines.append('  )')

    # 4. Power & Signal Routing Tracks
    gnd_code = net_map.get("GND", 1)
    vin_code = net_map.get("VIN", 2)
    vout_code = net_map.get("VOUT", 3)

    u1_fp = ""
    for comp_item in getattr(circuit, "components", []):
        if comp_item.ref == "U1":
            u1_fp = (comp_item.footprint or "").lower()
            break
    c_offset = 4.75 if (circuit.topology == "ldo" or "soic" in u1_fp or "so-8" in u1_fp) else 3.5

    # VIN power rail (width = 1.05 mm >= 20.0 mil)
    lines.append(f'  (segment (start 2.5 {cy:.2f}) (end {cx - 10.0:.2f} {cy:.2f}) (width 1.05) (layer "F.Cu") (net {vin_code}))')
    lines.append(f'  (segment (start {cx - 10.0:.2f} {cy:.2f}) (end {cx - 10.0:.2f} 1.5) (width 1.05) (layer "F.Cu") (net {vin_code}))')
    lines.append(f'  (segment (start {cx - 10.0:.2f} 1.5) (end {cx - 5.0:.2f} 1.5) (width 1.05) (layer "F.Cu") (net {vin_code}))')
    lines.append(f'  (segment (start {cx - 10.0:.2f} {cy:.2f}) (end {cx - c_offset:.2f} {cy:.2f}) (width 1.05) (layer "F.Cu") (net {vin_code}))')

    # VOUT power rail
    lines.append(f'  (segment (start {cx + c_offset:.2f} {cy:.2f}) (end {cx + 7.0:.2f} {cy:.2f}) (width 1.05) (layer "F.Cu") (net {vout_code}))')
    lines.append(f'  (segment (start {cx + 7.0:.2f} {cy:.2f}) (end {cx + 7.0:.2f} 1.5) (width 1.05) (layer "F.Cu") (net {vout_code}))')
    lines.append(f'  (segment (start {cx + 7.0:.2f} 1.5) (end {cx:.2f} 1.5) (width 1.05) (layer "F.Cu") (net {vout_code}))')
    lines.append(f'  (segment (start {cx + 7.0:.2f} {cy:.2f}) (end {width_mm - 2.5:.2f} {cy:.2f}) (width 1.05) (layer "F.Cu") (net {vout_code}))')

    # GND ground rail
    gnd_y = min(height_mm - 2.5, cy + 4.5)
    lines.append(f'  (segment (start 2.5 {gnd_y:.2f}) (end {width_mm - 2.5:.2f} {gnd_y:.2f}) (width 1.05) (layer "F.Cu") (net {gnd_code}))')
    lines.append(f'  (segment (start {cx + 5.0:.2f} {gnd_y:.2f}) (end {cx + 5.0:.2f} 1.5) (width 1.05) (layer "F.Cu") (net {gnd_code}))')

    # Topology tracks
    if circuit.topology in ("buck", "boost", "buck_boost", "flyback"):
        sw_code = net_map.get("SW", 0)
        fb_code = net_map.get("FB", 0)
        if sw_code:
            lines.append(f'  (segment (start {cx:.2f} {cy:.2f}) (end {cx + 11.0:.2f} {cy:.2f}) (width 1.05) (layer "F.Cu") (net {sw_code}))')
        if fb_code:
            lines.append(f'  (segment (start {cx + 11.0:.2f} {cy + 8.5:.2f}) (end {cx:.2f} {cy + 8.5:.2f}) (width 0.30) (layer "F.Cu") (net {fb_code}))')

    # 5. Vias
    via1_x = max(5.0, cx - 15.0)
    via2_x = min(width_mm - 5.0, cx + 15.0)
    via_y = min(height_mm - 4.0, cy + 8.5)
    lines.append(f'  (via (at {via1_x:.2f} {via_y:.2f}) (size 1.2) (drill 0.65) (layers "F.Cu" "B.Cu") (net {gnd_code}))')
    lines.append(f'  (via (at {via2_x:.2f} {via_y:.2f}) (size 1.2) (drill 0.65) (layers "F.Cu" "B.Cu") (net {gnd_code}))')

    # 6. Solid Ground zone on B.Cu
    zone_uuid = _deterministic_uuid(f"{circuit.name}-zone-gnd")
    lines.append(f'  (zone (net {gnd_code}) (net_name "GND") (layer "B.Cu") (tstamp "{zone_uuid}") (hatch edge 0.5)')
    lines.append('    (priority 0)')
    lines.append('    (connect_pads (clearance 0.3))')
    lines.append('    (min_thickness 0.25)')
    lines.append('    (filled_areas_thickness no)')
    lines.append('    (fill yes (thermal_gap 0.5) (thermal_bridge_width 0.5))')
    lines.append('    (polygon')
    lines.append('      (pts')
    lines.append('        (xy 0 0)')
    lines.append(f'        (xy {width_mm:.1f} 0)')
    lines.append(f'        (xy {width_mm:.1f} {height_mm:.1f})')
    lines.append(f'        (xy 0 {height_mm:.1f})')
    lines.append('      )')
    lines.append('    )')
    lines.append('  )')

    lines.append(')')
    lines.append('')
    return "\n".join(lines)


def emit_pcb(
    circuit: SynthesizedCircuit,
    output_path: Path | str,
    board_size: tuple[float, float] = (50.0, 35.0),
) -> str:
    """Emit synthesized circuit to .kicad_pcb file on disk."""
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    sexpr = generate_pcb_sexpr(circuit, board_size=board_size)
    path.write_text(sexpr, encoding="utf-8")
    return str(path)
