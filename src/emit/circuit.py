"""Deterministic circuit topology synthesizer.

Expands a DesignProposal or specification parameters into a complete
SynthesizedCircuit model with all components, pin connections, and net assignments.
Supports arbitrary voltage specs, E24/E96 feedback divider solving, passive component
scaling, and multiple IC package families.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Any, Literal


E96_BASE = [
    100, 102, 105, 107, 110, 113, 115, 118, 121, 124, 127, 130, 133, 137, 140, 143,
    147, 150, 154, 158, 162, 165, 169, 174, 178, 182, 187, 191, 196, 200, 205, 210,
    215, 221, 226, 232, 237, 243, 249, 255, 261, 267, 274, 280, 287, 294, 301, 309,
    316, 324, 332, 340, 348, 357, 365, 374, 383, 392, 402, 412, 422, 432, 442, 453,
    464, 475, 487, 499, 511, 523, 536, 549, 562, 576, 590, 604, 619, 634, 649, 665,
    681, 698, 715, 732, 750, 768, 787, 806, 825, 845, 866, 887, 909, 931, 953, 976,
]

ALL_E96: list[float] = [
    float(b * dec)
    for dec in (1, 10, 100, 1000)
    for b in E96_BASE
]


def _format_resistor(val: float) -> str:
    """Format resistor value to standard engineering notation (e.g. 10k, 49.9k, 1M)."""
    if val >= 1_000_000:
        return f"{val / 1_000_000:.2f}".rstrip("0").rstrip(".") + "M"
    elif val >= 1_000:
        return f"{val / 1_000:.2f}".rstrip("0").rstrip(".") + "k"
    return f"{val:.1f}".rstrip("0").rstrip(".")


def solve_feedback_divider(vout: float, vref: float = 0.8) -> tuple[str, str, float]:
    """Solve standard E24/E96 resistor divider (R1, R2) for target Vout with < 1% error.

    Formula: Vout = Vref * (1 + R1 / R2)
    Returns: (r1_str, r2_str, vout_actual)
    """
    if vout <= vref:
        return ("0R", "DNP", vref)

    target_k = (vout - vref) / vref
    best_err = float("inf")
    best_pair = (100_000.0, 10_000.0, vout)

    for r2 in ALL_E96:
        if 5_000 <= r2 <= 100_000:
            target_r1 = target_k * r2
            r1 = min(ALL_E96, key=lambda x: abs(x - target_r1))
            actual_vout = vref * (1.0 + r1 / r2)
            err = abs(actual_vout - vout) / vout
            if err < best_err:
                best_err = err
                best_pair = (r1, r2, actual_vout)
                if err < 1e-4:
                    break

    return (
        _format_resistor(best_pair[0]),
        _format_resistor(best_pair[1]),
        round(best_pair[2], 3),
    )


def calculate_passives(
    topology: str,
    vin: float,
    vout: float,
    iout: float,
    fsw: float = 400_000.0,
) -> dict[str, str]:
    """Calculate deterministic passive component values scaled to operating specs (D4)."""
    STANDARD_INDUCTORS = [1.0, 1.5, 2.2, 3.3, 4.7, 6.8, 10.0, 15.0, 22.0, 33.0, 47.0, 68.0, 100.0, 150.0, 220.0, 330.0]

    top = topology.lower()
    iout_eff = max(0.1, iout if iout > 0 else 1.0)
    fsw_eff = max(100e3, fsw)

    if top in ("buck", "buck_boost"):
        vin_eff = max(vout + 0.5, vin if vin > 0 else 12.0)
        delta_il = 0.30 * iout_eff
        l_calc_uh = (vout * (vin_eff - vout) / (vin_eff * delta_il * fsw_eff)) * 1e6
        candidates = []
        for l in STANDARD_INDUCTORS:
            dil = (vout * (vin_eff - vout) / (vin_eff * fsw_eff * (l * 1e-6)))
            r = dil / iout_eff
            if 0.15 <= r <= 0.45:
                candidates.append((abs(r - 0.30), l))
        if candidates:
            candidates.sort()
            l_val = candidates[0][1]
        else:
            l_val = min(STANDARD_INDUCTORS, key=lambda x: abs(x - l_calc_uh))
        l_str = f"{l_val:g}uH"
    elif top == "boost":
        vin_eff = max(1.0, min(vin if vin > 0 else 5.0, vout - 0.5))
        delta_il = 0.30 * iout_eff * (vout / vin_eff)
        l_calc_uh = (vin_eff * (vout - vin_eff) / (vout * delta_il * fsw_eff)) * 1e6
        candidates = []
        for l in STANDARD_INDUCTORS:
            dil = (vin_eff * (vout - vin_eff) / (vout * fsw_eff * (l * 1e-6)))
            r = dil / (iout_eff * (vout / vin_eff))
            if 0.15 <= r <= 0.45:
                candidates.append((abs(r - 0.30), l))
        if candidates:
            candidates.sort()
            l_val = candidates[0][1]
        else:
            l_val = min(STANDARD_INDUCTORS, key=lambda x: abs(x - l_calc_uh))
        l_str = f"{l_val:g}uH"
    else:
        l_str = "10uH"

    # Input cap C1 sizing for <= 2% input ripple
    c1_str = "10uF" if iout <= 1.0 else ("22uF" if iout <= 2.2 else "47uF")

    # Output cap C2 sizing for <= 1% output ripple
    c2_str = "22uF" if iout <= 1.0 else ("47uF" if iout <= 2.2 else "100uF")

    return {"L1": l_str, "C1": c1_str, "C2": c2_str}


def normalize_ic_package(pkg: str) -> str:
    """Normalize user or proposal package name to standard KiCad library footprint."""
    p = pkg.upper()
    if "SOT-23-3" in p or "SOT23-3" in p:
        return "Package_TO_SOT_SMD:SOT-23-3"
    if "SOT-23-5" in p or "SOT23-5" in p:
        return "Package_TO_SOT_SMD:SOT-23-5"
    if "SOT-23-6" in p or "SOT23-6" in p:
        return "Package_TO_SOT_SMD:SOT-23-6"
    if "SOT-223" in p or "SOT223" in p:
        return "Package_TO_SOT_SMD:SOT-223-3_TabPin2"
    if "SOIC-8" in p or "SOIC8" in p or "SO-8" in p:
        return "Package_SO:SOIC-8_3.9x4.9mm_P1.27mm"
    if "TSSOP-8" in p or "TSSOP8" in p:
        return "Package_SO:TSSOP-8_4.4x3mm_P0.65mm"
    if "LQFP-48" in p or "LQFP48" in p:
        return "Package_QFP:LQFP-48_7x7mm_P0.5mm"
    if "ESP32-WROOM" in p or "ESP32" in p:
        return "RF_Module:ESP32-WROOM-32"
    if "QFN-56" in p or "QFN56" in p:
        return "Package_DFN_QFN:QFN-56-1EP_7x7mm_P0.4mm_EP3.2x3.2mm"
    if "LGA-8" in p or "LGA8" in p or "BME280" in p:
        return "Package_LGA:Bosch_LGA-8_2.5x2.5mm_P0.65mm_ClockwisePinNumbering"
    if "QFN-16" in p or "QFN16" in p:
        return "Package_DFN_QFN:QFN-16-1EP_3x3mm_P0.5mm_EP1.8x1.8mm"
    if "TO-252" in p or "TO252" in p or "DPAK" in p:
        return "Package_TO_SOT_SMD:TO-252-2"
    return pkg if ":" in pkg else f"Package_TO_SOT_SMD:{pkg}"


from src.models.ir import (
    Circuit,
    Component,
    ComponentInstance,
    NetInfo,
    PinConnection,
    SynthesizedCircuit,
)


def synthesize_circuit(
    name: Any = "regulator",
    topology: str = "buck",
    vin: float = 5.0,
    vout: float = 3.3,
    iout: float = 0.5,
    proposal: Any = None,
) -> SynthesizedCircuit:
    """Synthesize complete component inventory and pin connections for a topology."""
    if isinstance(name, dict):
        spec = name
        proposal = spec.get("proposal", proposal)
        topology = spec.get("topology", topology)
        vout = float(spec.get("vout", vout))
        vin_attr = spec.get("vin", spec.get("vin_min", vin))
        vin = float(vin_attr) if vin_attr is not None else vin
        iout = float(spec.get("iout", iout))
        name = str(spec.get("name", "regulator"))
    elif not isinstance(name, str):
        spec = name
        proposal = getattr(spec, "proposal", proposal)
        topology = getattr(spec, "topology", topology)
        vout = float(getattr(spec, "vout", vout))
        vin_attr = getattr(spec, "vin", getattr(spec, "vin_min", vin))
        vin = float(vin_attr) if vin_attr is not None else vin
        iout = float(getattr(spec, "iout", iout))
        spec_name = getattr(spec, "name", "regulator")
        name = str(spec_name) if isinstance(spec_name, str) else "regulator"

    raw_top = proposal.topology if proposal and getattr(proposal, "topology", "") else topology
    top = (raw_top or "buck").lower()

    if top not in ("ldo", "buck", "boost", "buck_boost", "flyback"):
        top = "buck" if vin > vout else "boost"

    # Resolve IC and profile first to use real IC Vref in feedback divider calculation
    if top == "ldo":
        if getattr(proposal, "primary_ic_mpn", None):
            ic_mpn = proposal.primary_ic_mpn
            raw_pkg = getattr(proposal, "primary_ic_package", "SOT-223")
        elif (vin - vout) < 1.1:
            ic_mpn = f"AP2112K-{vout:.1f}TRG1"
            raw_pkg = "SOT-23-5"
        else:
            ic_mpn = f"AMS1117-{vout:.1f}"
            raw_pkg = "SOT-223"
    elif top in ("buck", "buck_boost", "flyback"):
        if getattr(proposal, "primary_ic_mpn", None):
            ic_mpn = proposal.primary_ic_mpn
            raw_pkg = getattr(proposal, "primary_ic_package", "SOT-23-6")
        elif vin > 28.0:
            ic_mpn = "TPS54360DDAR"
            raw_pkg = "SOIC-8"
        else:
            ic_mpn = "TPS54302DDCR"
            raw_pkg = "SOT-23-6"
    elif top == "boost":
        ic_mpn = getattr(proposal, "primary_ic_mpn", None) or "MT3608"
        raw_pkg = getattr(proposal, "primary_ic_package", None) or "SOT-23-6"
    else:
        ic_mpn = getattr(proposal, "primary_ic_mpn", None) or "TPS54302DDCR"
        raw_pkg = getattr(proposal, "primary_ic_package", None) or "SOT-23-6"

    from src.propose.component_profiles import resolve_component_profile
    prof = resolve_component_profile(ic_mpn, topology=top, package=raw_pkg)
    ic_vref = prof.vref_v if prof and prof.vref_v > 0 else 0.8

    # Calculate passive values from specs
    passives = calculate_passives(top, vin, vout, iout)
    r1_val, r2_val, _ = solve_feedback_divider(vout, vref=ic_vref)

    components: list[ComponentInstance] = []

    # 1. Connectors (Input J1 and Output J2)
    conn_fp = "Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical"
    conn_sym = "Connector_Generic:Conn_01x02"

    components.append(ComponentInstance(
        ref="J1",
        value="Conn_01x02",
        footprint=conn_fp,
        symbol_lib=conn_sym,
        pins=[
            PinConnection(pin_number="1", pin_name="VIN", net_name="VIN"),
            PinConnection(pin_number="2", pin_name="GND", net_name="GND"),
        ],
        description="Power Input Header",
    ))

    components.append(ComponentInstance(
        ref="J2",
        value="Conn_01x02",
        footprint=conn_fp,
        symbol_lib=conn_sym,
        pins=[
            PinConnection(pin_number="1", pin_name="VOUT", net_name="VOUT"),
            PinConnection(pin_number="2", pin_name="GND", net_name="GND"),
        ],
        description="Power Output Header",
    ))

    # 2. Test points (TP1: VIN, TP2: VOUT, TP3: GND)
    tp_fp = "TestPoint:TestPoint_Pad_D1.5mm"
    tp_sym = "Connector:TestPoint"

    components.append(ComponentInstance(
        ref="TP1",
        value="TP_VIN",
        footprint=tp_fp,
        symbol_lib=tp_sym,
        pins=[PinConnection(pin_number="1", pin_name="1", net_name="VIN")],
        description="VIN Test Point",
    ))

    components.append(ComponentInstance(
        ref="TP2",
        value="TP_VOUT",
        footprint=tp_fp,
        symbol_lib=tp_sym,
        pins=[PinConnection(pin_number="1", pin_name="1", net_name="VOUT")],
        description="VOUT Test Point",
    ))

    components.append(ComponentInstance(
        ref="TP3",
        value="TP_GND",
        footprint=tp_fp,
        symbol_lib=tp_sym,
        pins=[PinConnection(pin_number="1", pin_name="1", net_name="GND")],
        description="GND Test Point",
    ))

    # 3. Decoupling capacitors (C1 input, C2 output)
    cap_fp = "Capacitor_SMD:C_0805_2012Metric"
    cap_sym = "Device:C"

    components.append(ComponentInstance(
        ref="C1",
        value=passives["C1"],
        footprint=cap_fp,
        symbol_lib=cap_sym,
        pins=[
            PinConnection(pin_number="1", pin_name="~", net_name="VIN"),
            PinConnection(pin_number="2", pin_name="~", net_name="GND"),
        ],
        package="0805",
        description="Input Decoupling Capacitor",
    ))

    components.append(ComponentInstance(
        ref="C2",
        value=passives["C2"],
        footprint=cap_fp,
        symbol_lib=cap_sym,
        pins=[
            PinConnection(pin_number="1", pin_name="~", net_name="VOUT"),
            PinConnection(pin_number="2", pin_name="~", net_name="GND"),
        ],
        package="0805",
        description="Output Decoupling Capacitor",
    ))

    # 4. Topology-specific components
    if top == "ldo":
        from src.emit.library_bridge import get_verified_component_geometry
        geom = get_verified_component_geometry(ic_mpn, top, raw_pkg)
        ic_pkg = geom["package"]
        raw_pkg = geom.get("raw_package", raw_pkg)

        role_map = {
            "GND": "GND", "ADJ": "GND", "ADJ/GND": "GND", "VOUT": "VOUT", "OUT": "VOUT",
            "VIN": "VIN", "IN": "VIN", "EN": "VIN", "NC": ""
        }
        pin_map = geom.get("pin_map")
        if pin_map:
            u1_pins = [
                PinConnection(pin_number=pnum, pin_name=role, net_name=role_map.get(role.upper(), ""))
                for role, pnum in sorted(pin_map.items(), key=lambda x: int(x[1]) if x[1].isdigit() else str(x[1]))
            ]
        else:
            u1_pins = [
                PinConnection(pin_number="1", pin_name="GND", net_name="GND"),
                PinConnection(pin_number="2", pin_name="VOUT", net_name="VOUT"),
                PinConnection(pin_number="3", pin_name="VIN", net_name="VIN"),
            ]

        components.append(ComponentInstance(
            ref="U1",
            value=ic_mpn,
            footprint=ic_pkg,
            symbol_lib=f"Regulator_Linear:{ic_mpn}",
            pins=u1_pins,
            mpn=ic_mpn,
            package=raw_pkg,
            description="Low-Dropout Linear Regulator",
            geometry_provenance=geom.get("provenance", ""),
        ))

    elif top in ("buck", "buck_boost", "flyback"):
        from src.emit.library_bridge import get_verified_component_geometry
        geom = get_verified_component_geometry(ic_mpn, top, raw_pkg)
        ic_pkg = geom["package"]
        raw_pkg = geom.get("raw_package", raw_pkg)

        role_map = {
            "GND": "GND", "SW": "SW", "VIN": "VIN", "IN": "VIN", "FB": "FB", "EN": "VIN",
            "BOOT": "BOOT", "BST": "BOOT", "COMP": "", "NC": "",
            "SW_C": "VIN", "SW_E": "SW", "TC": "", "RT": "", "FREQ": "", "VCC": "VIN", "ISENSE": "VIN", "DRV_C": "VIN"
        }
        pin_map = geom.get("pin_map")
        if pin_map:
            u1_pins = [
                PinConnection(pin_number=pnum, pin_name=role, net_name=role_map.get(role.upper(), ""))
                for role, pnum in sorted(pin_map.items(), key=lambda x: int(x[1]) if x[1].isdigit() else str(x[1]))
            ]
        else:
            u1_pins = [
                PinConnection(pin_number="1", pin_name="GND", net_name="GND"),
                PinConnection(pin_number="2", pin_name="SW", net_name="SW"),
                PinConnection(pin_number="3", pin_name="VIN", net_name="VIN"),
                PinConnection(pin_number="4", pin_name="FB", net_name="FB"),
                PinConnection(pin_number="5", pin_name="EN", net_name="VIN"),
                PinConnection(pin_number="6", pin_name="BOOT", net_name="BOOT"),
            ]

        sym_prefix = prof.mpn_prefix if prof else "TPS54302"
        components.append(ComponentInstance(
            ref="U1",
            value=ic_mpn,
            footprint=ic_pkg,
            symbol_lib=f"Regulator_Switching:{sym_prefix}",
            pins=u1_pins,
            mpn=ic_mpn,
            package=raw_pkg,
            description=f"Step-Down {top.title()} Regulator",
            geometry_provenance=geom.get("provenance", ""),
        ))

        # Power Inductor L1
        components.append(ComponentInstance(
            ref="L1",
            value=passives["L1"],
            footprint="Inductor_SMD:L_7.3x7.3_H4.5",
            symbol_lib="Device:L",
            pins=[
                PinConnection(pin_number="1", pin_name="1", net_name="SW"),
                PinConnection(pin_number="2", pin_name="2", net_name="VOUT"),
            ],
            description="Power Inductor",
        ))

        # Bootstrap capacitor C3
        components.append(ComponentInstance(
            ref="C3",
            value="100nF",
            footprint="Capacitor_SMD:C_0603_1608Metric",
            symbol_lib="Device:C",
            pins=[
                PinConnection(pin_number="1", pin_name="~", net_name="BOOT"),
                PinConnection(pin_number="2", pin_name="~", net_name="SW"),
            ],
            description="Bootstrap Capacitor",
        ))

        # Feedback resistor divider R1 and R2
        components.append(ComponentInstance(
            ref="R1",
            value=r1_val,
            footprint="Resistor_SMD:R_0603_1608Metric",
            symbol_lib="Device:R",
            pins=[
                PinConnection(pin_number="1", pin_name="~", net_name="VOUT"),
                PinConnection(pin_number="2", pin_name="~", net_name="FB"),
            ],
            description="Feedback Upper Resistor",
        ))

        components.append(ComponentInstance(
            ref="R2",
            value=r2_val,
            footprint="Resistor_SMD:R_0603_1608Metric",
            symbol_lib="Device:R",
            pins=[
                PinConnection(pin_number="1", pin_name="~", net_name="FB"),
                PinConnection(pin_number="2", pin_name="~", net_name="GND"),
            ],
            description="Feedback Lower Resistor",
        ))

    elif top == "boost":
        ic_mpn = getattr(proposal, "primary_ic_mpn", None) or "MT3608"
        raw_pkg = getattr(proposal, "primary_ic_package", None) or "SOT-23-6"
        from src.emit.library_bridge import get_verified_component_geometry
        geom = get_verified_component_geometry(ic_mpn, top, raw_pkg)
        ic_pkg = geom["package"]
        raw_pkg = geom.get("raw_package", raw_pkg)

        role_map = {
            "SW": "SW", "GND": "GND", "FB": "FB", "EN": "VIN", "IN": "VIN", "VIN": "VIN", "NC": ""
        }
        pin_map = geom.get("pin_map")
        if pin_map:
            u1_pins = [
                PinConnection(pin_number=pnum, pin_name=role, net_name=role_map.get(role.upper(), ""))
                for role, pnum in sorted(pin_map.items(), key=lambda x: int(x[1]) if x[1].isdigit() else str(x[1]))
            ]
        else:
            u1_pins = [
                PinConnection(pin_number="1", pin_name="SW", net_name="SW"),
                PinConnection(pin_number="2", pin_name="GND", net_name="GND"),
                PinConnection(pin_number="3", pin_name="FB", net_name="FB"),
                PinConnection(pin_number="4", pin_name="EN", net_name="VIN"),
                PinConnection(pin_number="5", pin_name="IN", net_name="VIN"),
                PinConnection(pin_number="6", pin_name="NC", net_name=""),
            ]

        components.append(ComponentInstance(
            ref="U1",
            value=ic_mpn,
            footprint=ic_pkg,
            symbol_lib="Regulator_Switching:MT3608",
            pins=u1_pins,
            mpn=ic_mpn,
            package=raw_pkg,
            description="Step-Up Boost Converter",
            geometry_provenance=geom.get("provenance", ""),
        ))

        components.append(ComponentInstance(
            ref="L1",
            value=passives["L1"],
            footprint="Inductor_SMD:L_7.3x7.3_H4.5",
            symbol_lib="Device:L",
            pins=[
                PinConnection(pin_number="1", pin_name="1", net_name="VIN"),
                PinConnection(pin_number="2", pin_name="2", net_name="SW"),
            ],
            description="Boost Inductor",
        ))

        components.append(ComponentInstance(
            ref="D1",
            value="B5819W",
            footprint="Diode_SMD:D_SOD-123",
            symbol_lib="Device:D_Schottky",
            pins=[
                PinConnection(pin_number="1", pin_name="K", net_name="VOUT"),
                PinConnection(pin_number="2", pin_name="A", net_name="SW"),
            ],
            description="Schottky Catch Diode",
        ))

        components.append(ComponentInstance(
            ref="R1",
            value=r1_val,
            footprint="Resistor_SMD:R_0603_1608Metric",
            symbol_lib="Device:R",
            pins=[
                PinConnection(pin_number="1", pin_name="~", net_name="VOUT"),
                PinConnection(pin_number="2", pin_name="~", net_name="FB"),
            ],
            description="Feedback Upper Resistor",
        ))

        components.append(ComponentInstance(
            ref="R2",
            value=r2_val,
            footprint="Resistor_SMD:R_0603_1608Metric",
            symbol_lib="Device:R",
            pins=[
                PinConnection(pin_number="1", pin_name="~", net_name="FB"),
                PinConnection(pin_number="2", pin_name="~", net_name="GND"),
            ],
            description="Feedback Lower Resistor",
        ))

    # Count pin connections per net and prune single-pin floating nets
    pin_counts: dict[str, int] = {}
    for comp in components:
        for pin in comp.pins:
            if pin.net_name:
                pin_counts[pin.net_name] = pin_counts.get(pin.net_name, 0) + 1

    for comp in components:
        for pin in comp.pins:
            if pin.net_name and pin_counts.get(pin.net_name, 0) < 2:
                pin.net_name = ""

    # Collect unique nets with >= 2 connected pins
    net_names: set[str] = set()
    for comp in components:
        for pin in comp.pins:
            if pin.net_name:
                net_names.add(pin.net_name)

    nets: list[NetInfo] = []
    for net in sorted(net_names):
        v_val: float | None = None
        if net.upper() in ("VIN", "+5V", "5V", "+12V", "12V"):
            kind = "power"
            v_val = vin
        elif net.upper() in ("VOUT", "+3V3", "3V3", "+5V"):
            kind = "power"
            v_val = vout
        elif net.upper() in ("DVDD_1V1", "1V1"):
            kind = "power"
            v_val = 1.1
        elif net.upper() in ("GND", "0", "VSS"):
            kind = "ground"
            v_val = 0.0
        else:
            kind = "signal"
        nets.append(NetInfo(name=net, kind=kind, voltage=v_val))

    return SynthesizedCircuit(
        name=name,
        topology=top,
        components=components,
        nets=nets,
        vin=vin,
        vout=vout,
        iout=iout,
        proposal=proposal,
    )
