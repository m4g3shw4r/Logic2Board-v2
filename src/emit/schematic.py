"""Deterministic KiCad 8/9 schematic emitter (.kicad_sch).

Emits valid KiCad S-expression schematics with complete symbol definitions,
placed component instances, power/ground labels, and wire connections.
"""
from __future__ import annotations

import datetime
from pathlib import Path
import re
import uuid
from typing import Any

from src.emit.circuit import ComponentInstance, SynthesizedCircuit


def _deterministic_uuid(seed: str) -> str:
    """Generate deterministic UUID v5 from a string key."""
    namespace = uuid.UUID("a5b6c7d8-1234-5678-9abc-def012345678")
    return str(uuid.uuid5(namespace, seed))


def _pin_relative_pos(comp_lib: str, pin_num: str, idx: int, total_pins: int) -> tuple[float, float, int]:
    """Return relative (x, y, angle) for a symbol pin."""
    lib = comp_lib.lower()
    if "conn_01x02" in lib:
        if pin_num == "1":
            return (0.0, 2.54, 180)
        return (0.0, -2.54, 180)
    elif "testpoint" in lib:
        return (0.0, 0.0, 0)
    elif lib.endswith((":c", ":c_small", ":r", ":r_small")):
        if pin_num == "1":
            return (0.0, 3.81, 270)
        return (0.0, -3.81, 90)
    elif lib.endswith((":l", ":l_small")):
        if pin_num == "1":
            return (-5.08, 0.0, 0)
        return (5.08, 0.0, 180)
    elif lib.endswith((":d", ":d_small", ":d_schottky", ":d_schottky_small")):
        if pin_num == "1":
            return (0.0, 3.81, 270)
        return (0.0, -3.81, 90)
    elif "ams1117" in lib:
        if pin_num == "1":
            return (0.0, -7.62, 90)
        elif pin_num == "2":
            return (7.62, 0.0, 180)
        return (-7.62, 0.0, 0)
    elif "tps54302" in lib:
        if pin_num == "1":
            return (0.0, -10.16, 90)
        elif pin_num == "2":
            return (10.16, 2.54, 180)
        elif pin_num == "3":
            return (-10.16, 2.54, 0)
        elif pin_num == "4":
            return (10.16, -2.54, 180)
        elif pin_num == "5":
            return (-10.16, -2.54, 0)
        return (0.0, 10.16, 270)
    elif "mt3608" in lib:
        if pin_num == "1":
            return (10.16, 2.54, 180)
        elif pin_num == "2":
            return (0.0, -10.16, 90)
        elif pin_num == "3":
            return (10.16, -2.54, 180)
        elif pin_num == "4":
            return (-10.16, -2.54, 0)
        elif pin_num == "5":
            return (-10.16, 2.54, 0)
        return (0.0, 10.16, 270)

    # Generic dual-column IC placement
    if total_pins <= 4:
        return (0.0, (idx - (total_pins - 1) / 2.0) * 2.54, 0)
    half = (total_pins + 1) // 2
    if idx < half:
        return (-7.62, (idx - (half - 1) / 2.0) * 2.54, 0)
    return (7.62, ((idx - half) - (half - 1) / 2.0) * 2.54, 180)


def _pin_elec_type(pin: Any, comp: ComponentInstance | None = None) -> str:
    """Return electrical pin type (power_in, power_out, output, input, bidirectional, passive)."""
    # 1. Explicit electrical_type on PinConnection
    if hasattr(pin, "electrical_type") and getattr(pin, "electrical_type", None):
        t = str(getattr(pin, "electrical_type")).lower()
        if t in ("power_in", "power_out", "output", "input", "bidirectional", "passive"):
            return t

    pin_name = pin.pin_name if hasattr(pin, "pin_name") else str(pin)
    p_up = pin_name.upper().strip()

    # Passives (resistors, caps, inductors, test points, connectors) are passive
    if comp is not None:
        ref_prefix = re.sub(r"[0-9]+", "", getattr(comp, "ref", "")).upper()
        if ref_prefix in ("R", "C", "L", "TP", "J", "JP"):
            return "passive"

    # IC / active component pin classifications
    if p_up in ("GND", "VSS", "VIN", "VCC", "VDD", "VBAT", "ADC_AVDD", "USB_VDD", "IOVDD") or p_up.startswith("VDD_") or p_up.startswith("DVDD_") or p_up.startswith("IOVDD_"):
        return "power_in"
    if p_up in ("VOUT", "VREG_VOUT"):
        return "power_out"
    if p_up in ("SW", "TX", "CLKOUT"):
        return "output"
    if p_up in ("FB", "EN", "BOOT", "COMP", "RT", "SYNC", "RESET", "NRST", "BOOT0", "TESTEN", "RX"):
        return "input"
    if p_up.startswith("IO") or p_up.startswith("GPIO") or p_up in ("SDA", "SCL", "SWDIO", "SWCLK", "USB_DP", "USB_DM", "D+", "D-"):
        return "bidirectional"

    return "passive"


def _component_schematic_pos(circuit: SynthesizedCircuit, comp: ComponentInstance) -> tuple[float, float]:
    """Place component on schematic grid (left to right flow)."""
    if getattr(comp, "schematic_x", None) is not None and getattr(comp, "schematic_y", None) is not None:
        return (comp.schematic_x, comp.schematic_y)

    ref = comp.ref
    top = circuit.topology

    # Input stage
    if ref == "J1":
        return (40.0, 80.0)
    if ref == "TP1":
        return (55.0, 60.0)
    if ref == "C1":
        return (70.0, 80.0)

    # Center stage (regulator / inductor)
    if top == "ldo":
        if ref == "U1":
            return (110.0, 80.0)
    elif top == "buck":
        if ref == "U1":
            return (110.0, 90.0)
        if ref == "L1":
            return (145.0, 80.0)
        if ref == "C3":
            return (110.0, 65.0)
    elif top == "boost":
        if ref == "L1":
            return (95.0, 80.0)
        if ref == "U1":
            return (120.0, 90.0)
        if ref == "D1":
            return (145.0, 80.0)

    # Output stage
    if ref == "R1":
        return (175.0, 80.0)
    if ref == "R2":
        return (175.0, 110.0)
    if ref == "C2":
        return (195.0, 80.0)
    if ref == "TP2":
        return (215.0, 60.0)
    if ref == "TP3":
        return (215.0, 110.0)
    if ref == "J2":
        return (235.0, 80.0)

    return (150.0, 150.0)


def generate_schematic_sexpr(circuit: SynthesizedCircuit) -> str:
    """Generate complete .kicad_sch S-expression string."""
    sch_uuid = _deterministic_uuid(f"{circuit.name}-sch")
    date_str = datetime.date.today().isoformat()

    lines: list[str] = [
        '(kicad_sch',
        '  (version 20231120)',
        '  (generator "logic2board")',
        '  (generator_version "1.0.0")',
        f'  (uuid "{sch_uuid}")',
        '  (paper "A4")',
        '  (title_block',
        f'    (title "{circuit.name}")',
        f'    (date "{date_str}")',
        '    (rev "1.0")',
        '    (company "Logic2Board")',
        f'    (comment 1 "Topology: {circuit.topology.upper()} {circuit.vin:.1f}V to {circuit.vout:.1f}V @ {circuit.iout:.1f}A")',
        '  )',
        '  (lib_symbols',
    ]

    # Emit lib_symbols for all unique component symbols
    seen_libs: set[str] = set()
    for comp in circuit.components:
        if comp.symbol_lib in seen_libs:
            continue
        seen_libs.add(comp.symbol_lib)

        part_name = comp.symbol_lib.split(":")[-1]
        lines.append(f'    (symbol "{comp.symbol_lib}" (pin_names (offset 1.016)) (in_bom yes) (on_board yes)')
        lines.append(f'      (property "Reference" "{comp.ref[0]}" (at 0 2.54 0) (effects (font (size 1.27 1.27))))')
        lines.append(f'      (property "Value" "{comp.value}" (at 0 -2.54 0) (effects (font (size 1.27 1.27))))')
        lines.append(f'      (property "Footprint" "{comp.footprint}" (at 0 0 0) (effects (font (size 1.27 1.27)) hide))')
        lines.append('      (property "Datasheet" "~" (at 0 0 0) (effects (font (size 1.27 1.27)) hide))')
        lines.append(f'      (symbol "{part_name}_1_1"')

        for idx, pin in enumerate(comp.pins):
            rx, ry, angle = _pin_relative_pos(comp.symbol_lib, pin.pin_number, idx, len(comp.pins))
            etype = _pin_elec_type(pin, comp)
            lines.append(f'        (pin {etype} line (at {rx:.2f} {ry:.2f} {angle}) (length 2.54)')
            lines.append(f'          (name "{pin.pin_name}" (effects (font (size 1.27 1.27))))')
            lines.append(f'          (number "{pin.pin_number}" (effects (font (size 1.27 1.27))))')
            lines.append('        )')

        lines.append('      )')
        lines.append('    )')

    # Add power:PWR_FLAG definition if driven rails are present
    all_net_names = {p.net_name for comp in circuit.components for p in comp.pins if p.net_name}
    pwr_rails = [n for n in ["GND", "VIN", "VOUT", "3V3", "5V", "DVDD_1V1"] if n in all_net_names]

    if pwr_rails:
        lines.append('    (symbol "power:PWR_FLAG" (pin_names (offset 1.016)) (in_bom no) (on_board no)')
        lines.append('      (property "Reference" "#PWR" (at 0 2.54 0) (effects (font (size 1.27 1.27)) hide))')
        lines.append('      (property "Value" "PWR_FLAG" (at 0 -2.54 0) (effects (font (size 1.27 1.27))))')
        lines.append('      (property "Footprint" "" (at 0 0 0) (effects (font (size 1.27 1.27)) hide))')
        lines.append('      (property "Datasheet" "~" (at 0 0 0) (effects (font (size 1.27 1.27)) hide))')
        lines.append('      (symbol "PWR_FLAG_1_1"')
        lines.append('        (pin power_out line (at 0.00 0.00 90) (length 0)')
        lines.append('          (name "pwr" (effects (font (size 1.27 1.27))))')
        lines.append('          (number "1" (effects (font (size 1.27 1.27))))')
        lines.append('        )')
        lines.append('      )')
        lines.append('    )')

    lines.append('  )')

    # Count pin connections per net to identify 1-terminal floating nets
    net_pin_counts: dict[str, int] = {}
    for comp in circuit.components:
        for p in comp.pins:
            if p.net_name:
                net_pin_counts[p.net_name] = net_pin_counts.get(p.net_name, 0) + 1

    wires: list[str] = []
    labels: list[str] = []
    no_connects: list[str] = []

    # Emit component instances, wires, and net labels
    for comp in circuit.components:
        cx, cy = _component_schematic_pos(circuit, comp)
        comp_uuid = _deterministic_uuid(f"{circuit.name}-{comp.ref}")

        lines.append(f'  (symbol (lib_id "{comp.symbol_lib}") (at {cx:.2f} {cy:.2f} 0) (unit 1)')
        lines.append('    (in_bom yes) (on_board yes) (dnp no)')
        lines.append(f'    (uuid "{comp_uuid}")')
        lines.append(f'    (property "Reference" "{comp.ref}" (at {cx:.2f} {cy - 5.08:.2f} 0) (effects (font (size 1.27 1.27))))')
        lines.append(f'    (property "Value" "{comp.value}" (at {cx:.2f} {cy + 5.08:.2f} 0) (effects (font (size 1.27 1.27))))')
        lines.append(f'    (property "Footprint" "{comp.footprint}" (at {cx:.2f} {cy:.2f} 0) (effects (font (size 1.27 1.27)) hide))')
        lines.append(f'    (property "Datasheet" "~" (at {cx:.2f} {cy:.2f} 0) (effects (font (size 1.27 1.27)) hide))')

        for idx, pin in enumerate(comp.pins):
            pin_uuid = _deterministic_uuid(f"{circuit.name}-{comp.ref}-{pin.pin_number}")
            lines.append(f'    (pin "{pin.pin_number}" (uuid "{pin_uuid}"))')

            rx, ry, angle = _pin_relative_pos(comp.symbol_lib, pin.pin_number, idx, len(comp.pins))
            pin_x = cx + rx
            pin_y = cy - ry

            is_nc = (
                not pin.net_name
                or pin.net_name.upper() in ("NC", "NO_CONNECT", "NONE")
            )

            if is_nc:
                nc_uuid = _deterministic_uuid(f"{circuit.name}-{comp.ref}-{pin.pin_number}-nc")
                no_connects.append(f'  (no_connect (at {pin_x:.2f} {pin_y:.2f}) (uuid "{nc_uuid}"))')
            else:
                # Wire out 5.08mm from pin
                if angle == 180:
                    wire_end_x = pin_x + 5.08
                    wire_end_y = pin_y
                    lbl_justify = "left"
                elif angle == 0:
                    wire_end_x = pin_x - 5.08
                    wire_end_y = pin_y
                    lbl_justify = "right"
                elif angle == 90:
                    wire_end_x = pin_x
                    wire_end_y = pin_y + 5.08
                    lbl_justify = "left"
                else:  # 270
                    wire_end_x = pin_x
                    wire_end_y = pin_y - 5.08
                    lbl_justify = "left"

                wires.append(f'  (wire (pts (xy {pin_x:.2f} {pin_y:.2f}) (xy {wire_end_x:.2f} {wire_end_y:.2f})) (stroke (width 0) (type default)))')
                labels.append(f'  (label "{pin.net_name}" (at {wire_end_x:.2f} {wire_end_y:.2f} 0) (fields_autoplaced) (effects (font (size 1.27 1.27)) (justify {lbl_justify} bottom)))')

        lines.append('    (instances')
        lines.append(f'      (project "{circuit.name}"')
        lines.append(f'        (path "/{sch_uuid}" (reference "{comp.ref}") (unit 1))')
        lines.append('      )')
        lines.append('    )')
        lines.append('  )')

    # Add wires, labels, and no_connect flags
    lines.extend(wires)
    lines.extend(labels)
    lines.extend(no_connects)

    # Add PWR_FLAG instances on driven rails
    for i, rail_name in enumerate(pwr_rails):
        flg_x = 30.0 + i * 15.0
        flg_y = 30.0
        flg_uuid = _deterministic_uuid(f"{circuit.name}-pwr-flag-{rail_name}")
        flg_pin_uuid = _deterministic_uuid(f"{circuit.name}-pwr-flag-pin-{rail_name}")
        lines.append(f'  (symbol (lib_id "power:PWR_FLAG") (at {flg_x:.2f} {flg_y:.2f} 0) (unit 1)')
        lines.append('    (in_bom no) (on_board no) (dnp no)')
        lines.append(f'    (uuid "{flg_uuid}")')
        lines.append(f'    (property "Reference" "#FLG{i+1}" (at {flg_x:.2f} {flg_y:.2f} 0) (effects (font (size 1.27 1.27)) hide))')
        lines.append(f'    (property "Value" "PWR_FLAG" (at {flg_x:.2f} {flg_y + 3.81:.2f} 0) (effects (font (size 1.27 1.27))))')
        lines.append(f'    (property "Footprint" "" (at {flg_x:.2f} {flg_y:.2f} 0) (effects (font (size 1.27 1.27)) hide))')
        lines.append(f'    (property "Datasheet" "~" (at {flg_x:.2f} {flg_y:.2f} 0) (effects (font (size 1.27 1.27)) hide))')
        lines.append(f'    (pin "1" (uuid "{flg_pin_uuid}"))')
        lines.append('    (instances')
        lines.append(f'      (project "{circuit.name}"')
        lines.append(f'        (path "/{sch_uuid}" (reference "#FLG{i+1}") (unit 1))')
        lines.append('      )')
        lines.append('    )')
        lines.append('  )')
        lines.append(f'  (wire (pts (xy {flg_x:.2f} {flg_y:.2f}) (xy {flg_x:.2f} {flg_y + 2.54:.2f})) (stroke (width 0) (type default)))')
        lines.append(f'  (label "{rail_name}" (at {flg_x:.2f} {flg_y + 2.54:.2f} 0) (fields_autoplaced) (effects (font (size 1.27 1.27))))')

    # Sheet instance footer
    lines.append('  (sheet_instances')
    lines.append('    (path "/" (page "1"))')
    lines.append('  )')
    lines.append(')')
    lines.append('')

    return "\n".join(lines)


def emit_schematic(circuit: SynthesizedCircuit, output_path: Path | str) -> str:
    """Emit synthesized circuit to .kicad_sch file on disk."""
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    sexpr = generate_schematic_sexpr(circuit)
    path.write_text(sexpr, encoding="utf-8")
    return str(path)
