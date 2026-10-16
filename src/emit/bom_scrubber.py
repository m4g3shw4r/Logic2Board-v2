"""BOM Scrubber and Design-for-Bring-Up (DFB) Feature Injector.

Implements Bogatin's Chapters 8, 15, 19, 21, and 24 guidelines:
- Consolidates near-identical decoupling capacitors to reduce unique line items and BOM complexity.
- Injects descriptive net-based test points (TP_VIN, TP_VOUT, TP_GND) avoiding ambiguous designators.
- Optionally injects bring-up isolation jumpers (JP1) and power status indicators (D_PWR, R_LED).
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
import re
from typing import Any

from src.emit.circuit import ComponentInstance, NetInfo, PinConnection, SynthesizedCircuit


@dataclass
class EmittedComponent:
    """Component record for BOM scrubbing and reporting."""
    ref: str
    value: str
    package: str
    footprint: str = ""
    mpn: str = ""
    description: str = ""


def _normalize_cap_value(val: str) -> str:
    """Normalize capacitor text representation (e.g. '0.1uF', '100n', '100nF' -> '100nF')."""
    v = (val or "").strip()
    # Normalize 0.1uF / 100nF
    if re.match(r"^0\.1\s*(uF|uf|u|μF|μf)$", v, re.IGNORECASE) or re.match(r"^100\s*(nF|nf|n)$", v, re.IGNORECASE):
        return "100nF"
    if re.match(r"^0\.01\s*(uF|uf|u|μF|μf)$", v, re.IGNORECASE) or re.match(r"^10\s*(nF|nf|n)$", v, re.IGNORECASE):
        return "10nF"
    if re.match(r"^1\s*(uF|uf|u|μF|μf)$", v, re.IGNORECASE) or re.match(r"^1000\s*(nF|nf|n)$", v, re.IGNORECASE):
        return "1uF"
    if re.match(r"^10\s*(uF|uf|u|μF|μf)$", v, re.IGNORECASE):
        return "10uF"
    if re.match(r"^22\s*(uF|uf|u|μF|μf)$", v, re.IGNORECASE):
        return "22uF"
    if re.match(r"^47\s*(uF|uf|u|μF|μf)$", v, re.IGNORECASE):
        return "47uF"
    if re.match(r"^100\s*(uF|uf|u|μF|μf)$", v, re.IGNORECASE):
        return "100uF"
    return v


def scrub_bom_passives(
    components: list[EmittedComponent | ComponentInstance | Any],
) -> tuple[list[Any], dict[str, int]]:
    """Consolidate near-identical passives and compute BOM line-item statistics.

    Follows Bogatin Ch. 8/24 recommendations:
    - Normalizes bypass/decoupling cap values to standard decade values.
    - Standardizes package footprints for consolidated passives.
    - Computes unique_part_count and total_part_count.
    """
    scrubbed: list[Any] = []
    consolidated_count = 0

    for item in components:
        comp = copy.deepcopy(item)
        ref = getattr(comp, "ref", "")
        val = getattr(comp, "value", "")
        pkg = getattr(comp, "package", "")
        fp = getattr(comp, "footprint", "")

        # Capacitor consolidation
        if ref.startswith("C"):
            norm_val = _normalize_cap_value(val)
            if norm_val != val:
                consolidated_count += 1
                comp.value = norm_val
                # Standardize 100nF decoupling capacitors to 0603 footprint if generic
                if norm_val == "100nF" and ("0402" in fp or "0603" in fp or not fp):
                    comp.package = "0603"
                    comp.footprint = "Capacitor_SMD:C_0603_1608Metric"

        scrubbed.append(comp)

    # Compute unique parts based on (value, footprint/package)
    unique_keys = set()
    for c in scrubbed:
        key = (getattr(c, "value", ""), getattr(c, "footprint", "") or getattr(c, "package", ""))
        unique_keys.add(key)

    stats = {
        "unique_part_count": len(unique_keys),
        "total_part_count": len(scrubbed),
        "consolidated_count": consolidated_count,
    }

    return scrubbed, stats


def inject_dfb_features(
    circuit: SynthesizedCircuit,
    enable_isolation_jumper: bool = False,
    enable_power_led: bool = False,
) -> SynthesizedCircuit:
    """Inject Design-for-Bring-Up (DFB) features per Bogatin Ch. 19/21.

    - Renames all test points to descriptive net-based names (TP_VIN, TP_VOUT, TP_GND).
    - Optionally adds 2-pin bring-up isolation jumper JP1 between output and load.
    - Optionally adds status LED D_PWR and resistor R_LED.
    """
    c = copy.deepcopy(circuit)

    # 1. Descriptive test points
    for comp in c.components:
        if comp.ref.startswith("TP"):
            net = comp.pins[0].net_name if comp.pins else ""
            if net in ("VIN", "VOUT", "GND", "SW"):
                comp.ref = f"TP_{net}"
            elif net:
                clean_net = re.sub(r"[^A-Za-z0-9_]", "", net)
                comp.ref = f"TP_{clean_net}"
            comp.description = f"Test Point for {net}"

    # 2. Isolation Jumper JP1
    if enable_isolation_jumper and not any(comp.ref == "JP1" for comp in c.components):
        jumper = ComponentInstance(
            ref="JP1",
            value="Jumper_2_Open",
            footprint="Jumper:SolderJumper-2_P1.3mm_Open_Pad1.0x1.5mm",
            symbol_lib="Jumper:SolderJumper_2_Open",
            pins=[
                PinConnection(pin_number="1", pin_name="1", net_name="VOUT_REG"),
                PinConnection(pin_number="2", pin_name="2", net_name="VOUT"),
            ],
            description="Power Rail Bring-up Isolation Jumper",
        )
        c.components.append(jumper)
        if not any(n.name == "VOUT_REG" for n in c.nets):
            c.nets.append(NetInfo(name="VOUT_REG", kind="power"))

    # 3. Status Power LED (D_PWR + R_LED)
    if enable_power_led and not any(comp.ref == "D_PWR" for comp in c.components):
        led = ComponentInstance(
            ref="D_PWR",
            value="Green",
            footprint="LED_SMD:LED_0805_2012Metric",
            symbol_lib="Device:LED",
            pins=[
                PinConnection(pin_number="1", pin_name="K", net_name="NET_PWR_LED"),
                PinConnection(pin_number="2", pin_name="A", net_name="VOUT"),
            ],
            description="Power Status Indicator LED",
        )
        r_led = ComponentInstance(
            ref="R_LED",
            value="1k",
            footprint="Resistor_SMD:R_0603_1608Metric",
            symbol_lib="Device:R",
            pins=[
                PinConnection(pin_number="1", pin_name="1", net_name="NET_PWR_LED"),
                PinConnection(pin_number="2", pin_name="2", net_name="GND"),
            ],
            description="Current-limiting resistor for D_PWR",
        )
        c.components.extend([led, r_led])
        if not any(n.name == "NET_PWR_LED" for n in c.nets):
            c.nets.append(NetInfo(name="NET_PWR_LED", kind="signal"))

    return c
