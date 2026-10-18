"""Plan-of-Record (POR) Multi-Block System Engine.

Parses declarative system architectures (Power rails, MCUs, I2C/UART/SPI Peripherals),
validates electrical rules (power budget headroom, UART crossover, I2C pullups),
and synthesizes multi-block verified KiCad projects.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import datetime
import json
from pathlib import Path
from typing import Any, Literal
import yaml

from pydantic import BaseModel, Field

from src.emit.circuit import (
    ComponentInstance,
    NetInfo,
    PinConnection,
    SynthesizedCircuit,
    normalize_ic_package,
    synthesize_circuit,
)
from src.emit.pcb import emit_pcb
from src.emit.schematic import emit_schematic
from src.fabs.checker import validate_board_against_fab
from src.fabs.db import load_fab
from src.kicad.reader import read_file
from src.models.ir import Circuit
from src.propose.component_profiles import CURATED_PROFILES, resolve_component_profile
from src.reviewer.report import generate_review_report
from src.verification.geometry import validate_outline
from src.verification.reconcile import reconcile


class PowerRailSpec(BaseModel):
    name: str = "3V3"
    vin_v: float = 5.0
    vout_v: float = 3.3
    max_current_a: float = 1.0
    topology: str = "buck"
    regulator_mpn: str | None = None


class McuBlockSpec(BaseModel):
    ref: str = "U_MCU"
    mpn: str = "STM32F103C8T6"
    package: str = "LQFP-48"
    vcc_rail: str = "3V3"
    current_draw_a: float = 0.15


class PeripheralBlockSpec(BaseModel):
    ref: str
    name: str
    interface: str  # "I2C", "UART", "SPI", "GPIO"
    package: str = "SOT-23-6"
    vcc_rail: str = "3V3"
    current_draw_a: float = 0.02
    connections: dict[str, str] = Field(default_factory=dict)


class SystemPOR(BaseModel):
    project_name: str
    author: str = "L2B"
    board_size_mm: tuple[float, float] = (65.0, 45.0)
    target_fab: str = "jlcpcb"
    rails: list[PowerRailSpec] = Field(default_factory=list)
    mcu: McuBlockSpec | None = None
    peripherals: list[PeripheralBlockSpec] = Field(default_factory=list)
    inject_i2c_pullups: bool = True


@dataclass
class EmittedProject:
    name: str
    schematic_path: Path
    pcb_path: Path
    report_path: Path
    por: SystemPOR
    circuit: SynthesizedCircuit
    verification: dict[str, Any]
    release_name: str = ""


REQUIRED_FUNCTIONS: dict[str, dict[str, Any]] = {
    "STM32F103": {
        "SWD_HEADER": {"pins": ["PA13", "PA14"], "component": "J_SWD", "desc": "Programming header 1x04 (3V3, SWDIO, SWCLK, GND)"},
        "NRST": {"pins": ["NRST"], "component": "C_NRST", "desc": "NRST 100 nF to GND"},
        "BOOT0": {"pins": ["BOOT0"], "component": "R_BOOT0", "desc": "BOOT0 10k to GND"},
        "DECOUPLING": {"pins": ["VDDA", "VDD_1", "VDD_2", "VDD_3"], "component": "C_MCU", "desc": "Decoupling caps <= 3.5mm of supplied pads"},
    },
    "RP2040": {
        "CRYSTAL": {"pins": ["XIN", "XOUT"], "component": "Y1", "desc": "12 MHz crystal + 2x15 pF + 1k series"},
        "QSPI_FLASH": {"pins": ["QSPI_SS_N", "QSPI_SCLK", "QSPI_SD0", "QSPI_SD1", "QSPI_SD2", "QSPI_SD3"], "component": "U_FLASH", "desc": "QSPI flash (W25Q-class, 8-pin, wired SS/SCLK/SD0-3)"},
        "USB": {"pins": ["USB_DP", "USB_DM"], "component": "J_USB", "desc": "USB connector or 2-pin header for BOOTSEL/USB_DP/DM with 27 ohm series"},
        "SWD_HEADER": {"pins": ["SWCLK", "SWD"], "component": "J_SWD", "desc": "SWD header"},
        "CORE_SUPPLY": {"pins": ["DVDD_1", "DVDD_2", "VREG_VOUT", "VREG_VIN"], "component": "C_DVDD", "desc": "Core supply decoupling"},
    },
    "ESP32": {
        "EN": {"pins": ["EN"], "component": "R_EN", "desc": "EN pull-up 10k + 1 uF to GND"},
        "IO0": {"pins": ["IO0"], "component": "R_IO0", "desc": "IO0 pull-up 10k + header/button to GND"},
        "UART_HEADER": {"pins": ["TXD0", "RXD0"], "component": "J_UART", "desc": "UART header (TX/RX/GND/3V3)"},
        "STRAPPING": {"pins": ["IO2", "IO12", "IO15"], "component": "R_IO2", "desc": "IO2/IO12/IO15 strap per datasheet"},
        "DECOUPLING": {"pins": ["3V3"], "component": "C_MCU", "desc": "Decoupling cap <= 3.5mm from VDD pad"},
    },
}

ALLOWED_NC: set[str] = {
    # General / dummy NC
    "NC", "~", "RTS", "CTS",
    # STM32 general unassigned GPIOs
    "PA0", "PA1", "PA2", "PA3", "PA4", "PA5", "PA6", "PA7", "PA8", "PA9", "PA10", "PA11", "PA12", "PA15",
    "PB0", "PB1", "PB2", "PB3", "PB4", "PB5", "PB6", "PB7", "PB8", "PB9", "PB10", "PB11", "PB12", "PB13", "PB14", "PB15",
    "PC13", "PC14", "PC15", "OSC_IN", "OSC_OUT",
    # RP2040 general unassigned GPIOs
    "GPIO0", "GPIO1", "GPIO2", "GPIO3", "GPIO4", "GPIO5", "GPIO6", "GPIO7", "GPIO8", "GPIO9", "GPIO10", "GPIO11", "GPIO12", "GPIO13",
    "GPIO14", "GPIO15", "GPIO16", "GPIO17", "GPIO18", "GPIO19", "GPIO20", "GPIO21", "GPIO22", "GPIO23", "GPIO24", "GPIO25",
    "ADC_GPIO26", "ADC_GPIO27", "ADC_GPIO28", "ADC_GPIO29", "RUN",
    # ESP32 general unassigned GPIOs & internal flash lines
    "IO4", "IO5", "IO13", "IO14", "IO16", "IO17", "IO18", "IO19", "IO21", "IO22", "IO23", "IO25", "IO26", "IO27", "IO32", "IO33", "IO34", "IO35",
    "SENSOR_VP", "SENSOR_VN", "SD2", "SD3", "CMD", "CLK", "SD0", "SD1", "TXD0", "RXD0",
}


def get_component_pad_position(comp: ComponentInstance, pin_number: str) -> tuple[float, float]:
    """Compute absolute (x, y) coordinates for a component's pad in mm."""
    import re
    from src.emit.pcb import _footprint_pad_defs

    cx = comp.placement_x if comp.placement_x is not None else 0.0
    cy = comp.placement_y if comp.placement_y is not None else 0.0

    pads = _footprint_pad_defs(comp, {})
    for pad_line in pads:
        m = re.search(r'\(pad\s+"' + re.escape(pin_number) + r'"\s+.*\(at\s+([-0-9.]+)\s+([-0-9.]+)', pad_line)
        if m:
            dx = float(m.group(1))
            dy = float(m.group(2))
            return (round(cx + dx, 3), round(cy + dy, 3))
    return (cx, cy)


def validate_system_por(por: SystemPOR) -> list[str]:
    """Validate electrical budget, UART crossover wiring, and bus pull-ups.

    Returns a list of error strings; empty if POR is completely valid.
    """
    errors: list[str] = []
    rail_map = {r.name: r for r in por.rails}

    # 1. Rail Reference & Power Budget Check (Bogatin Ch. 8 / Power Integrity)
    # Total consumption per rail must not exceed 80% rated capacity
    rail_demand: dict[str, float] = {r.name: 0.0 for r in por.rails}

    if por.mcu:
        if por.mcu.vcc_rail not in rail_map:
            errors.append(f"UNKNOWN_VCC_RAIL: MCU '{por.mcu.ref}' references non-existent rail '{por.mcu.vcc_rail}'")
        else:
            rail_demand[por.mcu.vcc_rail] += por.mcu.current_draw_a

    for p in por.peripherals:
        if p.vcc_rail not in rail_map:
            errors.append(f"UNKNOWN_VCC_RAIL: Peripheral '{p.ref}' references non-existent rail '{p.vcc_rail}'")
        else:
            rail_demand[p.vcc_rail] += p.current_draw_a

    for rail_name, demand in rail_demand.items():
        rail = rail_map[rail_name]
        budget_limit = rail.max_current_a * 0.8
        if demand > budget_limit:
            errors.append(
                f"POWER_BUDGET_OVERLOAD: Rail '{rail_name}' demand {demand:.3f}A exceeds 80% capacity limit "
                f"({budget_limit:.3f}A) of {rail.max_current_a:.3f}A rated regulator"
            )

    # 2. UART Crossover Check
    for p in por.peripherals:
        if p.interface.upper() == "UART":
            for pin_name, net_name in p.connections.items():
                p_up = pin_name.upper()
                n_up = net_name.upper()
                if p_up == "TX" and (n_up.endswith("_TX") or n_up == "TX" or n_up == "MCU_TX"):
                    errors.append(
                        f"UART_TX_RX_SHORT_ERROR: Peripheral '{p.ref}' TX connected directly to TX net '{net_name}'. "
                        f"UART requires crossover: TX connects to RX!"
                    )
                elif p_up == "RX" and (n_up.endswith("_RX") or n_up == "RX" or n_up == "MCU_RX"):
                    errors.append(
                        f"UART_TX_RX_SHORT_ERROR: Peripheral '{p.ref}' RX connected directly to RX net '{net_name}'. "
                        f"UART requires crossover: RX connects to TX!"
                    )

    # 3. I2C Bus Pull-Up Check
    has_i2c = any(p.interface.upper() == "I2C" for p in por.peripherals)
    if has_i2c and not por.inject_i2c_pullups:
        # Check if external pull-up declared
        has_ext_pullup = any(
            any("PULLUP" in k.upper() or "PULLUP" in v.upper() for k, v in p.connections.items())
            for p in por.peripherals
        )
        if not has_ext_pullup:
            errors.append(
                "MISSING_I2C_PULLUPS: I2C peripherals present but inject_i2c_pullups is False and no external pull-ups declared"
            )

    return errors


def synthesize_por_circuit(por: SystemPOR) -> SynthesizedCircuit:
    """Synthesize complete multi-block schematic/PCB circuit from validated SystemPOR."""
    errors = validate_system_por(por)
    if errors:
        raise ValueError(f"SystemPOR validation failed: {'; '.join(errors)}")

    primary_rail = por.rails[0] if por.rails else PowerRailSpec(name="3V3", vin_v=5.0, vout_v=3.3, max_current_a=1.0)
    top = primary_rail.topology.lower()

    # 1. Synthesize base power stage
    proposal_spec = {}
    if primary_rail.regulator_mpn:
        proposal_spec["primary_ic_mpn"] = primary_rail.regulator_mpn

    circuit = synthesize_circuit(
        name=por.project_name,
        topology=top,
        vin=primary_rail.vin_v,
        vout=primary_rail.vout_v,
        iout=primary_rail.max_current_a,
        proposal=proposal_spec or None,
    )

    # 2. Add MCU Block if declared
    if por.mcu:
        mcu = por.mcu
        profile = resolve_component_profile(mcu.mpn, "mcu")
        mpn_up = mcu.mpn.upper()

        bypass_caps: list[ComponentInstance] = []
        ctrl_resistors: list[ComponentInstance] = []
        mcu_warnings: list[str] = []

        if mpn_up.startswith("STM32"):
            mcu_pkg_name = "LQFP-48"
            mcu_pkg = normalize_ic_package(mcu_pkg_name)
            if (mcu.package or "").strip().upper() not in ("", "LQFP-48"):
                mcu_warnings.append(
                    f"U_MCU: supplied package {mcu.package!r} disagrees with MPN {mcu.mpn!r}; resolved to {mcu_pkg_name}"
                )
            mcu_px = 15.0
            mcu_py = 28.0
            mcu_pins = [
                PinConnection(pin_number="1", pin_name="VBAT", net_name="VOUT"),
                PinConnection(pin_number="2", pin_name="PC13", net_name="MCU_PC13"),
                PinConnection(pin_number="3", pin_name="PC14", net_name="MCU_PC14"),
                PinConnection(pin_number="4", pin_name="PC15", net_name="MCU_PC15"),
                PinConnection(pin_number="5", pin_name="OSC_IN", net_name="MCU_OSC_IN"),
                PinConnection(pin_number="6", pin_name="OSC_OUT", net_name="MCU_OSC_OUT"),
                PinConnection(pin_number="7", pin_name="NRST", net_name="MCU_NRST"),
                PinConnection(pin_number="8", pin_name="VSSA", net_name="GND"),
                PinConnection(pin_number="9", pin_name="VDDA", net_name="VOUT"),
                PinConnection(pin_number="10", pin_name="PA0", net_name="MCU_IO0"),
                PinConnection(pin_number="11", pin_name="PA1", net_name="MCU_IO1"),
                PinConnection(pin_number="12", pin_name="PA2", net_name="MCU_PA2"),
                PinConnection(pin_number="13", pin_name="PA3", net_name="MCU_PA3"),
                PinConnection(pin_number="14", pin_name="PA4", net_name="MCU_PA4"),
                PinConnection(pin_number="15", pin_name="PA5", net_name="MCU_PA5"),
                PinConnection(pin_number="16", pin_name="PA6", net_name="MCU_PA6"),
                PinConnection(pin_number="17", pin_name="PA7", net_name="MCU_PA7"),
                PinConnection(pin_number="18", pin_name="PB0", net_name="MCU_PB0"),
                PinConnection(pin_number="19", pin_name="PB1", net_name="MCU_PB1"),
                PinConnection(pin_number="20", pin_name="PB2", net_name="MCU_PB2"),
                PinConnection(pin_number="21", pin_name="PB10", net_name="MCU_PB10"),
                PinConnection(pin_number="22", pin_name="PB11", net_name="MCU_PB11"),
                PinConnection(pin_number="23", pin_name="VSS_1", net_name="GND"),
                PinConnection(pin_number="24", pin_name="VDD_1", net_name="VOUT"),
                PinConnection(pin_number="25", pin_name="PB12", net_name="MCU_PB12"),
                PinConnection(pin_number="26", pin_name="PB13", net_name="MCU_PB13"),
                PinConnection(pin_number="27", pin_name="PB14", net_name="MCU_PB14"),
                PinConnection(pin_number="28", pin_name="PB15", net_name="MCU_PB15"),
                PinConnection(pin_number="29", pin_name="PA8", net_name="MCU_PA8"),
                PinConnection(pin_number="30", pin_name="PA9", net_name="MCU_TX"),
                PinConnection(pin_number="31", pin_name="PA10", net_name="MCU_RX"),
                PinConnection(pin_number="32", pin_name="PA11", net_name="MCU_USB_DM"),
                PinConnection(pin_number="33", pin_name="PA12", net_name="MCU_USB_DP"),
                PinConnection(pin_number="34", pin_name="PA13", net_name="MCU_SWDIO"),
                PinConnection(pin_number="35", pin_name="VSS_2", net_name="GND"),
                PinConnection(pin_number="36", pin_name="VDD_2", net_name="VOUT"),
                PinConnection(pin_number="37", pin_name="PA14", net_name="MCU_SWCLK"),
                PinConnection(pin_number="38", pin_name="PA15", net_name="MCU_PA15"),
                PinConnection(pin_number="39", pin_name="PB3", net_name="MCU_PB3"),
                PinConnection(pin_number="40", pin_name="PB4", net_name="MCU_PB4"),
                PinConnection(pin_number="41", pin_name="PB5", net_name="MCU_PB5"),
                PinConnection(pin_number="42", pin_name="PB6", net_name="I2C_SCL"),
                PinConnection(pin_number="43", pin_name="PB7", net_name="I2C_SDA"),
                PinConnection(pin_number="44", pin_name="BOOT0", net_name="MCU_BOOT0"),
                PinConnection(pin_number="45", pin_name="PB8", net_name="MCU_PB8"),
                PinConnection(pin_number="46", pin_name="PB9", net_name="MCU_PB9"),
                PinConnection(pin_number="47", pin_name="VSS_3", net_name="GND"),
                PinConnection(pin_number="48", pin_name="VDD_3", net_name="VOUT"),
            ]
            u_mcu = ComponentInstance(
                ref=mcu.ref,
                value=mcu.mpn,
                footprint=mcu_pkg,
                symbol_lib=f"MCU:{mcu.mpn}",
                pins=mcu_pins,
                package=mcu_pkg_name,
                mpn=mcu.mpn,
                description=f"Microcontroller {mcu.mpn}",
                placement_x=mcu_px,
                placement_y=mcu_py,
                schematic_x=100.0,
                schematic_y=150.0,
                ref_offset_y=0.0,
            )
            p9 = get_component_pad_position(u_mcu, "9")
            p24 = get_component_pad_position(u_mcu, "24")
            p36 = get_component_pad_position(u_mcu, "36")
            p48 = get_component_pad_position(u_mcu, "48")

            bypass_caps = [
                ComponentInstance(
                    ref="C_MCU",
                    value="100nF",
                    footprint="Capacitor_SMD:C_0603_1608Metric",
                    symbol_lib="Device:C",
                    pins=[PinConnection(pin_number="1", pin_name="~", net_name="VOUT"), PinConnection(pin_number="2", pin_name="~", net_name="GND")],
                    package="0603",
                    description="MCU Local Decoupling VDDA (<=3.5mm)",
                    placement_x=round(p9[0] - 2.0, 3),
                    placement_y=p9[1],
                    decoupling_pad_xy=p9,
                    schematic_x=25.0,
                    schematic_y=150.0,
                    ref_offset_y=-1.6,
                ),
                ComponentInstance(
                    ref="C_MCU2",
                    value="100nF",
                    footprint="Capacitor_SMD:C_0603_1608Metric",
                    symbol_lib="Device:C",
                    pins=[PinConnection(pin_number="1", pin_name="~", net_name="VOUT"), PinConnection(pin_number="2", pin_name="~", net_name="GND")],
                    package="0603",
                    description="MCU Local Decoupling VDD_1 (<=3.5mm)",
                    placement_x=p24[0],
                    placement_y=round(p24[1] + 2.1, 3),
                    decoupling_pad_xy=p24,
                    schematic_x=40.0,
                    schematic_y=150.0,
                    ref_offset_y=-1.6,
                ),
                ComponentInstance(
                    ref="C_MCU3",
                    value="100nF",
                    footprint="Capacitor_SMD:C_0603_1608Metric",
                    symbol_lib="Device:C",
                    pins=[PinConnection(pin_number="1", pin_name="~", net_name="VOUT"), PinConnection(pin_number="2", pin_name="~", net_name="GND")],
                    package="0603",
                    description="MCU Local Decoupling VDD_2 (<=3.5mm)",
                    placement_x=round(p36[0] + 2.0, 3),
                    placement_y=p36[1],
                    decoupling_pad_xy=p36,
                    schematic_x=55.0,
                    schematic_y=150.0,
                    ref_offset_y=-1.6,
                ),
                ComponentInstance(
                    ref="C_MCU4",
                    value="100nF",
                    footprint="Capacitor_SMD:C_0603_1608Metric",
                    symbol_lib="Device:C",
                    pins=[PinConnection(pin_number="1", pin_name="~", net_name="VOUT"), PinConnection(pin_number="2", pin_name="~", net_name="GND")],
                    package="0603",
                    description="MCU Local Decoupling VDD_3 (<=3.5mm)",
                    placement_x=p48[0],
                    placement_y=round(p48[1] - 2.0, 3),
                    decoupling_pad_xy=p48,
                    schematic_x=70.0,
                    schematic_y=150.0,
                    ref_offset_y=-1.6,
                ),
            ]
            ctrl_resistors = [
                ComponentInstance(
                    ref="J_SWD",
                    value="SWD_Header",
                    footprint="Connector_PinHeader_2.54mm:PinHeader_1x04_P2.54mm_Vertical",
                    symbol_lib="Connector_Generic:Conn_01x04",
                    pins=[
                        PinConnection(pin_number="1", pin_name="1", net_name="VOUT"),
                        PinConnection(pin_number="2", pin_name="2", net_name="MCU_SWDIO"),
                        PinConnection(pin_number="3", pin_name="3", net_name="MCU_SWCLK"),
                        PinConnection(pin_number="4", pin_name="4", net_name="GND"),
                    ],
                    package="1x04",
                    description="SWD Programming Header (3V3, SWDIO, SWCLK, GND)",
                    placement_x=35.0,
                    placement_y=10.0,
                    schematic_x=120.0,
                    schematic_y=80.0,
                ),
                ComponentInstance(
                    ref="C_NRST",
                    value="100nF",
                    footprint="Capacitor_SMD:C_0603_1608Metric",
                    symbol_lib="Device:C",
                    pins=[PinConnection(pin_number="1", pin_name="~", net_name="MCU_NRST"), PinConnection(pin_number="2", pin_name="~", net_name="GND")],
                    package="0603",
                    description="NRST Filter Capacitor 100nF",
                    placement_x=24.0,
                    placement_y=21.0,
                    schematic_x=70.0,
                    schematic_y=130.0,
                ),
                ComponentInstance(
                    ref="R_NRST",
                    value="10k",
                    footprint="Resistor_SMD:R_0603_1608Metric",
                    symbol_lib="Device:R",
                    pins=[PinConnection(pin_number="1", pin_name="~", net_name="VOUT"), PinConnection(pin_number="2", pin_name="~", net_name="MCU_NRST")],
                    package="0603",
                    description="NRST Pull-Up Resistor 10k",
                    placement_x=27.0,
                    placement_y=21.0,
                    schematic_x=70.0,
                    schematic_y=120.0,
                ),
                ComponentInstance(
                    ref="R_BOOT0",
                    value="10k",
                    footprint="Resistor_SMD:R_0603_1608Metric",
                    symbol_lib="Device:R",
                    pins=[PinConnection(pin_number="1", pin_name="~", net_name="MCU_BOOT0"), PinConnection(pin_number="2", pin_name="~", net_name="GND")],
                    package="0603",
                    description="BOOT0 Pull-Down Resistor 10k",
                    placement_x=24.0,
                    placement_y=24.0,
                    schematic_x=85.0,
                    schematic_y=130.0,
                ),
            ]
        elif mpn_up.startswith("ESP32"):
            mcu_pkg_name = "ESP32-WROOM-32"
            mcu_pkg = normalize_ic_package(mcu_pkg_name)
            if (mcu.package or "").strip().upper() not in ("", "ESP32-WROOM-32"):
                mcu_warnings.append(
                    f"U_MCU: supplied package {mcu.package!r} disagrees with MPN {mcu.mpn!r}; resolved to {mcu_pkg_name}"
                )
            mcu_px = 15.0
            mcu_py = 23.0
            pin_dict = {}
            for name, num in profile.pin_map.items():
                if num not in pin_dict:
                    net = (
                        "VOUT" if name in ("3V3", "VDD") else
                        "GND" if ("GND" in name) else
                        "MCU_EN" if name == "EN" else
                        "MCU_IO0" if name == "IO0" else
                        "MCU_IO2" if name == "IO2" else
                        "MCU_IO12" if name == "IO12" else
                        "MCU_IO15" if name == "IO15" else
                        "I2C_SDA" if name in ("IO21", "SDA") else
                        "I2C_SCL" if name in ("IO22", "SCL") else
                        "MCU_TX" if name in ("TXD0", "TX") else
                        "MCU_RX" if name in ("RXD0", "RX") else
                        f"MCU_{name}"
                    )
                    pin_dict[num] = PinConnection(pin_number=num, pin_name=name, net_name=net)
            mcu_pins = sorted(pin_dict.values(), key=lambda p: int(p.pin_number) if p.pin_number.isdigit() else 99)
            u_mcu = ComponentInstance(
                ref=mcu.ref,
                value=mcu.mpn,
                footprint=mcu_pkg,
                symbol_lib=f"MCU:{mcu.mpn}",
                pins=mcu_pins,
                package=mcu_pkg_name,
                mpn=mcu.mpn,
                description=f"Microcontroller {mcu.mpn}",
                placement_x=mcu_px,
                placement_y=mcu_py,
                schematic_x=100.0,
                schematic_y=150.0,
                ref_offset_y=0.0,
            )
            p2 = get_component_pad_position(u_mcu, "2")
            bypass_caps = [
                ComponentInstance(
                    ref="C_MCU",
                    value="100nF",
                    footprint="Capacitor_SMD:C_0603_1608Metric",
                    symbol_lib="Device:C",
                    pins=[PinConnection(pin_number="1", pin_name="~", net_name="VOUT"), PinConnection(pin_number="2", pin_name="~", net_name="GND")],
                    package="0603",
                    description="ESP32 3V3 Local Decoupling (<=3.5mm from Pad 2)",
                    placement_x=round(p2[0] - 2.0, 3),
                    placement_y=p2[1],
                    decoupling_pad_xy=p2,
                    schematic_x=40.0,
                    schematic_y=150.0,
                    ref_offset_y=-1.6,
                )
            ]
            ctrl_resistors = [
                ComponentInstance(
                    ref="R_EN",
                    value="10k",
                    footprint="Resistor_SMD:R_0603_1608Metric",
                    symbol_lib="Device:R",
                    pins=[PinConnection(pin_number="1", pin_name="~", net_name="VOUT"), PinConnection(pin_number="2", pin_name="~", net_name="MCU_EN")],
                    package="0603",
                    description="EN Pull-Up Resistor 10k",
                    placement_x=28.0,
                    placement_y=15.0,
                    schematic_x=60.0,
                    schematic_y=120.0,
                ),
                ComponentInstance(
                    ref="C_EN",
                    value="1uF",
                    footprint="Capacitor_SMD:C_0603_1608Metric",
                    symbol_lib="Device:C",
                    pins=[PinConnection(pin_number="1", pin_name="~", net_name="MCU_EN"), PinConnection(pin_number="2", pin_name="~", net_name="GND")],
                    package="0603",
                    description="EN Delay Capacitor 1uF",
                    placement_x=28.0,
                    placement_y=18.0,
                    schematic_x=60.0,
                    schematic_y=130.0,
                ),
                ComponentInstance(
                    ref="R_IO0",
                    value="10k",
                    footprint="Resistor_SMD:R_0603_1608Metric",
                    symbol_lib="Device:R",
                    pins=[PinConnection(pin_number="1", pin_name="~", net_name="VOUT"), PinConnection(pin_number="2", pin_name="~", net_name="MCU_IO0")],
                    package="0603",
                    description="IO0 Boot Pull-Up Resistor 10k",
                    placement_x=28.0,
                    placement_y=21.0,
                    schematic_x=75.0,
                    schematic_y=120.0,
                ),
                ComponentInstance(
                    ref="J_BOOT",
                    value="BOOT_Header",
                    footprint="Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical",
                    symbol_lib="Connector_Generic:Conn_01x02",
                    pins=[PinConnection(pin_number="1", pin_name="1", net_name="MCU_IO0"), PinConnection(pin_number="2", pin_name="2", net_name="GND")],
                    package="1x02",
                    description="BOOT0 Header (IO0, GND)",
                    placement_x=28.0,
                    placement_y=26.0,
                    schematic_x=75.0,
                    schematic_y=130.0,
                ),
                ComponentInstance(
                    ref="J_UART",
                    value="UART_Header",
                    footprint="Connector_PinHeader_2.54mm:PinHeader_1x04_P2.54mm_Vertical",
                    symbol_lib="Connector_Generic:Conn_01x04",
                    pins=[
                        PinConnection(pin_number="1", pin_name="1", net_name="VOUT"),
                        PinConnection(pin_number="2", pin_name="2", net_name="MCU_TX"),
                        PinConnection(pin_number="3", pin_name="3", net_name="MCU_RX"),
                        PinConnection(pin_number="4", pin_name="4", net_name="GND"),
                    ],
                    package="1x04",
                    description="UART Debug Header (3V3, TX, RX, GND)",
                    placement_x=35.0,
                    placement_y=10.0,
                    schematic_x=120.0,
                    schematic_y=80.0,
                ),
                ComponentInstance(
                    ref="R_IO2",
                    value="10k",
                    footprint="Resistor_SMD:R_0603_1608Metric",
                    symbol_lib="Device:R",
                    pins=[PinConnection(pin_number="1", pin_name="~", net_name="MCU_IO2"), PinConnection(pin_number="2", pin_name="~", net_name="GND")],
                    package="0603",
                    description="IO2 Strap Pull-Down 10k",
                    placement_x=28.0,
                    placement_y=30.0,
                    schematic_x=90.0,
                    schematic_y=120.0,
                ),
                ComponentInstance(
                    ref="R_IO12",
                    value="10k",
                    footprint="Resistor_SMD:R_0603_1608Metric",
                    symbol_lib="Device:R",
                    pins=[PinConnection(pin_number="1", pin_name="~", net_name="MCU_IO12"), PinConnection(pin_number="2", pin_name="~", net_name="GND")],
                    package="0603",
                    description="IO12 Strap Pull-Down 10k",
                    placement_x=28.0,
                    placement_y=33.0,
                    schematic_x=90.0,
                    schematic_y=130.0,
                ),
                ComponentInstance(
                    ref="R_IO15",
                    value="10k",
                    footprint="Resistor_SMD:R_0603_1608Metric",
                    symbol_lib="Device:R",
                    pins=[PinConnection(pin_number="1", pin_name="~", net_name="VOUT"), PinConnection(pin_number="2", pin_name="~", net_name="MCU_IO15")],
                    package="0603",
                    description="IO15 Strap Pull-Up 10k",
                    placement_x=28.0,
                    placement_y=36.0,
                    schematic_x=90.0,
                    schematic_y=140.0,
                ),
            ]
        elif mpn_up.startswith("RP2040"):
            mcu_pkg_name = "QFN-56"
            mcu_pkg = normalize_ic_package(mcu_pkg_name)
            if (mcu.package or "").strip().upper() not in ("", "QFN-56", "QFN-56-1EP_7X7MM_P0.4MM_EP3.2X3.2MM"):
                mcu_warnings.append(
                    f"U_MCU: supplied package {mcu.package!r} disagrees with MPN {mcu.mpn!r}; resolved to {mcu_pkg_name}"
                )
            mcu_px = 15.0
            mcu_py = 28.0
            pin_dict = {}
            for name, num in profile.pin_map.items():
                if num not in pin_dict:
                    net = (
                        "DVDD_1V1" if ("DVDD" in name or name == "VREG_VOUT") else
                        "VOUT" if ("IOVDD" in name or "USB_VDD" in name or name in ("ADC_AVDD", "VREG_VIN", "RUN", "NRST", "VDD")) else
                        "GND" if ("GND" in name or name == "TESTEN") else
                        "XIN" if name == "XIN" else
                        "MCU_XOUT" if name == "XOUT" else
                        "QSPI_SS_N" if name == "QSPI_SS_N" else
                        "QSPI_SD1" if name == "QSPI_SD1" else
                        "QSPI_SD2" if name == "QSPI_SD2" else
                        "QSPI_SD0" if name == "QSPI_SD0" else
                        "QSPI_SCLK" if name == "QSPI_SCLK" else
                        "QSPI_SD3" if name == "QSPI_SD3" else
                        "MCU_USB_DP" if name == "USB_DP" else
                        "MCU_USB_DM" if name == "USB_DM" else
                        "MCU_SWCLK" if name == "SWCLK" else
                        "MCU_SWDIO" if name in ("SWD", "SWDIO") else
                        "I2C_SDA" if name in ("GPIO4", "SDA") else
                        "I2C_SCL" if name in ("GPIO5", "SCL") else
                        "MCU_TX" if name in ("GPIO0", "TX") else
                        "MCU_RX" if name in ("GPIO1", "RX") else
                        f"MCU_{name}"
                    )
                    pin_dict[num] = PinConnection(pin_number=num, pin_name=name, net_name=net)
            mcu_pins = sorted(pin_dict.values(), key=lambda p: int(p.pin_number) if p.pin_number.isdigit() else 99)
            u_mcu = ComponentInstance(
                ref=mcu.ref,
                value=mcu.mpn,
                footprint=mcu_pkg,
                symbol_lib=f"MCU:{mcu.mpn}",
                pins=mcu_pins,
                package=mcu_pkg_name,
                mpn=mcu.mpn,
                description=f"Microcontroller {mcu.mpn}",
                placement_x=mcu_px,
                placement_y=mcu_py,
                schematic_x=100.0,
                schematic_y=150.0,
                ref_offset_y=0.0,
            )
            p44 = get_component_pad_position(u_mcu, "44")
            p42 = get_component_pad_position(u_mcu, "42")
            bypass_caps = [
                ComponentInstance(
                    ref="C_DVDD",
                    value="1uF",
                    footprint="Capacitor_SMD:C_0603_1608Metric",
                    symbol_lib="Device:C",
                    pins=[PinConnection(pin_number="1", pin_name="~", net_name="DVDD_1V1"), PinConnection(pin_number="2", pin_name="~", net_name="GND")],
                    package="0603",
                    description="RP2040 VREG_VOUT 1.1V Core Decoupling (1uF within 3.5mm)",
                    placement_x=20.4,
                    placement_y=25.4,
                    decoupling_pad_xy=p42,
                    schematic_x=40.0,
                    schematic_y=140.0,
                    ref_offset_y=-1.6,
                ),
                ComponentInstance(
                    ref="C_DVDD1",
                    value="100nF",
                    footprint="Capacitor_SMD:C_0603_1608Metric",
                    symbol_lib="Device:C",
                    pins=[PinConnection(pin_number="1", pin_name="~", net_name="DVDD_1V1"), PinConnection(pin_number="2", pin_name="~", net_name="GND")],
                    package="0603",
                    description="RP2040 DVDD_1 Decoupling",
                    placement_x=15.6,
                    placement_y=33.5,
                    schematic_x=40.0,
                    schematic_y=145.0,
                    ref_offset_y=-1.6,
                ),
                ComponentInstance(
                    ref="C_DVDD2",
                    value="100nF",
                    footprint="Capacitor_SMD:C_0603_1608Metric",
                    symbol_lib="Device:C",
                    pins=[PinConnection(pin_number="1", pin_name="~", net_name="DVDD_1V1"), PinConnection(pin_number="2", pin_name="~", net_name="GND")],
                    package="0603",
                    description="RP2040 DVDD_2 Decoupling",
                    placement_x=14.8,
                    placement_y=22.5,
                    schematic_x=40.0,
                    schematic_y=150.0,
                    ref_offset_y=-1.6,
                ),
                ComponentInstance(
                    ref="C_VREG_VIN",
                    value="1uF",
                    footprint="Capacitor_SMD:C_0603_1608Metric",
                    symbol_lib="Device:C",
                    pins=[PinConnection(pin_number="1", pin_name="~", net_name="VOUT"), PinConnection(pin_number="2", pin_name="~", net_name="GND")],
                    package="0603",
                    description="RP2040 VREG_VIN Decoupling (1uF)",
                    placement_x=20.4,
                    placement_y=27.2,
                    schematic_x=40.0,
                    schematic_y=155.0,
                    ref_offset_y=-1.6,
                ),
                ComponentInstance(
                    ref="C_MCU",
                    value="100nF",
                    footprint="Capacitor_SMD:C_0603_1608Metric",
                    symbol_lib="Device:C",
                    pins=[PinConnection(pin_number="1", pin_name="~", net_name="VOUT"), PinConnection(pin_number="2", pin_name="~", net_name="GND")],
                    package="0603",
                    description="MCU Local Decoupling (<=3.5mm from Pad 44)",
                    placement_x=17.2,
                    placement_y=22.5,
                    decoupling_pad_xy=p44,
                    schematic_x=40.0,
                    schematic_y=160.0,
                    ref_offset_y=-1.6,
                ),
            ]
            ctrl_resistors = [
                ComponentInstance(
                    ref="Y1",
                    value="12MHz",
                    footprint="Crystal:Crystal_SMD_3225-4Pin_3.2x2.5mm",
                    symbol_lib="Device:Crystal",
                    pins=[PinConnection(pin_number="1", pin_name="1", net_name="XIN"), PinConnection(pin_number="2", pin_name="2", net_name="XOUT")],
                    package="3225",
                    description="12 MHz Crystal Resonator",
                    placement_x=24.0,
                    placement_y=33.0,
                    schematic_x=60.0,
                    schematic_y=120.0,
                ),
                ComponentInstance(
                    ref="R_XOUT",
                    value="1k",
                    footprint="Resistor_SMD:R_0603_1608Metric",
                    symbol_lib="Device:R",
                    pins=[PinConnection(pin_number="1", pin_name="~", net_name="MCU_XOUT"), PinConnection(pin_number="2", pin_name="~", net_name="XOUT")],
                    package="0603",
                    description="Crystal Drive Resistor 1k",
                    placement_x=27.0,
                    placement_y=33.0,
                    schematic_x=65.0,
                    schematic_y=120.0,
                ),
                ComponentInstance(
                    ref="C_XIN",
                    value="15pF",
                    footprint="Capacitor_SMD:C_0603_1608Metric",
                    symbol_lib="Device:C",
                    pins=[PinConnection(pin_number="1", pin_name="~", net_name="XIN"), PinConnection(pin_number="2", pin_name="~", net_name="GND")],
                    package="0603",
                    description="Crystal Load Capacitor 15pF",
                    placement_x=24.0,
                    placement_y=36.5,
                    schematic_x=60.0,
                    schematic_y=130.0,
                ),
                ComponentInstance(
                    ref="C_XOUT",
                    value="15pF",
                    footprint="Capacitor_SMD:C_0603_1608Metric",
                    symbol_lib="Device:C",
                    pins=[PinConnection(pin_number="1", pin_name="~", net_name="XOUT"), PinConnection(pin_number="2", pin_name="~", net_name="GND")],
                    package="0603",
                    description="Crystal Load Capacitor 15pF",
                    placement_x=27.0,
                    placement_y=36.5,
                    schematic_x=65.0,
                    schematic_y=130.0,
                ),
                ComponentInstance(
                    ref="U_FLASH",
                    value="W25Q128JVS",
                    footprint="Package_SO:SOIC-8_3.9x4.9mm_P1.27mm",
                    symbol_lib="Memory_Flash:W25Q128JVS",
                    pins=[
                        PinConnection(pin_number="1", pin_name="~{CS}", net_name="QSPI_SS_N"),
                        PinConnection(pin_number="2", pin_name="DO(IO1)", net_name="QSPI_SD1"),
                        PinConnection(pin_number="3", pin_name="~{WP}(IO2)", net_name="QSPI_SD2"),
                        PinConnection(pin_number="4", pin_name="GND", net_name="GND"),
                        PinConnection(pin_number="5", pin_name="DI(IO0)", net_name="QSPI_SD0"),
                        PinConnection(pin_number="6", pin_name="CLK", net_name="QSPI_SCLK"),
                        PinConnection(pin_number="7", pin_name="~{HOLD}(IO3)", net_name="QSPI_SD3"),
                        PinConnection(pin_number="8", pin_name="VCC", net_name="VOUT"),
                    ],
                    package="SOIC-8",
                    description="128Mb QSPI Nor Flash Memory",
                    placement_x=38.0,
                    placement_y=25.0,
                    schematic_x=120.0,
                    schematic_y=120.0,
                ),
                ComponentInstance(
                    ref="C_FLASH",
                    value="100nF",
                    footprint="Capacitor_SMD:C_0603_1608Metric",
                    symbol_lib="Device:C",
                    pins=[PinConnection(pin_number="1", pin_name="~", net_name="VOUT"), PinConnection(pin_number="2", pin_name="~", net_name="GND")],
                    package="0603",
                    description="Flash Decoupling Capacitor 100nF",
                    placement_x=38.0,
                    placement_y=19.0,
                    schematic_x=120.0,
                    schematic_y=110.0,
                ),
                ComponentInstance(
                    ref="R_USBDM",
                    value="27R",
                    footprint="Resistor_SMD:R_0603_1608Metric",
                    symbol_lib="Device:R",
                    pins=[PinConnection(pin_number="1", pin_name="~", net_name="MCU_USB_DM"), PinConnection(pin_number="2", pin_name="~", net_name="USB_DM")],
                    package="0603",
                    description="USB D- Termination Resistor 27R",
                    placement_x=25.0,
                    placement_y=16.0,
                    schematic_x=80.0,
                    schematic_y=90.0,
                ),
                ComponentInstance(
                    ref="R_USBDP",
                    value="27R",
                    footprint="Resistor_SMD:R_0603_1608Metric",
                    symbol_lib="Device:R",
                    pins=[PinConnection(pin_number="1", pin_name="~", net_name="MCU_USB_DP"), PinConnection(pin_number="2", pin_name="~", net_name="USB_DP")],
                    package="0603",
                    description="USB D+ Termination Resistor 27R",
                    placement_x=25.0,
                    placement_y=18.5,
                    schematic_x=80.0,
                    schematic_y=100.0,
                ),
                ComponentInstance(
                    ref="J_USB",
                    value="USB_Header",
                    footprint="Connector_PinHeader_2.54mm:PinHeader_1x04_P2.54mm_Vertical",
                    symbol_lib="Connector_Generic:Conn_01x04",
                    pins=[
                        PinConnection(pin_number="1", pin_name="1", net_name="VIN"),
                        PinConnection(pin_number="2", pin_name="2", net_name="USB_DM"),
                        PinConnection(pin_number="3", pin_name="3", net_name="USB_DP"),
                        PinConnection(pin_number="4", pin_name="4", net_name="GND"),
                    ],
                    package="1x04",
                    description="USB Header (VBUS, D-, D+, GND)",
                    placement_x=35.0,
                    placement_y=10.0,
                    schematic_x=120.0,
                    schematic_y=80.0,
                ),
                ComponentInstance(
                    ref="J_SWD",
                    value="SWD_Header",
                    footprint="Connector_PinHeader_2.54mm:PinHeader_1x04_P2.54mm_Vertical",
                    symbol_lib="Connector_Generic:Conn_01x04",
                    pins=[
                        PinConnection(pin_number="1", pin_name="1", net_name="VOUT"),
                        PinConnection(pin_number="2", pin_name="2", net_name="MCU_SWDIO"),
                        PinConnection(pin_number="3", pin_name="3", net_name="MCU_SWCLK"),
                        PinConnection(pin_number="4", pin_name="4", net_name="GND"),
                    ],
                    package="1x04",
                    description="SWD Debug Header (3V3, SWDIO, SWCLK, GND)",
                    placement_x=45.0,
                    placement_y=10.0,
                    schematic_x=140.0,
                    schematic_y=80.0,
                ),
            ]
        else:
            mcu_pins = [
                PinConnection(pin_number="1", pin_name="VDD", net_name="VOUT"),
                PinConnection(pin_number="2", pin_name="PA0", net_name="MCU_IO0"),
                PinConnection(pin_number="3", pin_name="PA1", net_name="MCU_IO1"),
                PinConnection(pin_number="4", pin_name="VSS", net_name="GND"),
                PinConnection(pin_number="5", pin_name="PB6", net_name="I2C_SCL"),
                PinConnection(pin_number="6", pin_name="PB7", net_name="I2C_SDA"),
                PinConnection(pin_number="7", pin_name="TX", net_name="MCU_TX"),
                PinConnection(pin_number="8", pin_name="RX", net_name="MCU_RX"),
            ]
            bypass_caps = [
                ComponentInstance(
                    ref="C_MCU",
                    value="100nF",
                    footprint="Capacitor_SMD:C_0603_1608Metric",
                    symbol_lib="Device:C",
                    pins=[
                        PinConnection(pin_number="1", pin_name="~", net_name="VOUT"),
                        PinConnection(pin_number="2", pin_name="~", net_name="GND"),
                    ],
                    package="0603",
                    description="MCU Local Decoupling Capacitor",
                    placement_x=15.0,
                    placement_y=24.6,
                    schematic_x=40.0,
                    schematic_y=150.0,
                    ref_offset_y=-1.6,
                )
            ]
            ctrl_resistors = []
            mcu_pkg_name = profile.package if profile.package else "SOIC-8"
            mcu_pkg = normalize_ic_package(mcu_pkg_name)
            mcu_px = 15.0
            mcu_py = 28.0
            u_mcu = ComponentInstance(
                ref=mcu.ref,
                value=mcu.mpn,
                footprint=mcu_pkg,
                symbol_lib=f"MCU:{mcu.mpn}",
                pins=mcu_pins,
                package=mcu_pkg_name,
                mpn=mcu.mpn,
                description=f"Microcontroller {mcu.mpn}",
                placement_x=mcu_px,
                placement_y=mcu_py,
                schematic_x=100.0,
                schematic_y=150.0,
                ref_offset_y=0.0,
            )

        circuit.components.append(u_mcu)
        circuit.components.extend(bypass_caps)
        circuit.components.extend(ctrl_resistors)
        circuit.warnings.extend(mcu_warnings)

    # 3. Add I2C Pullup Resistors
    has_i2c = any(p.interface.upper() == "I2C" for p in por.peripherals)
    if has_i2c and por.inject_i2c_pullups:
        r_sda = ComponentInstance(
            ref="R_SDA",
            value="4.7k",
            footprint="Resistor_SMD:R_0603_1608Metric",
            symbol_lib="Device:R",
            pins=[
                PinConnection(pin_number="1", pin_name="~", net_name="VOUT"),
                PinConnection(pin_number="2", pin_name="~", net_name="I2C_SDA"),
            ],
            package="0603",
            description="I2C SDA Pull-Up Resistor",
            placement_x=24.0,
            placement_y=38.0,
            schematic_x=150.0,
            schematic_y=135.0,
        )
        circuit.components.append(r_sda)

        r_scl = ComponentInstance(
            ref="R_SCL",
            value="4.7k",
            footprint="Resistor_SMD:R_0603_1608Metric",
            symbol_lib="Device:R",
            pins=[
                PinConnection(pin_number="1", pin_name="~", net_name="VOUT"),
                PinConnection(pin_number="2", pin_name="~", net_name="I2C_SCL"),
            ],
            package="0603",
            description="I2C SCL Pull-Up Resistor",
            placement_x=28.0,
            placement_y=38.0,
            schematic_x=165.0,
            schematic_y=135.0,
        )
        circuit.components.append(r_scl)

    # 4. Add Peripherals and Local Decoupling
    for idx, p in enumerate(por.peripherals):
        p_name_up = p.name.upper()
        if p_name_up == "BME280" or p.package.upper() in ("LGA-8", "LGA8"):
            p_pkg = normalize_ic_package("LGA-8")
            p_package = "LGA-8"
            p_pins = [
                PinConnection(pin_number="1", pin_name="GND", net_name="GND"),
                PinConnection(pin_number="2", pin_name="CSB", net_name="VOUT"),
                PinConnection(pin_number="3", pin_name="SDI", net_name=p.connections.get("SDA", "I2C_SDA")),
                PinConnection(pin_number="4", pin_name="SCK", net_name=p.connections.get("SCL", "I2C_SCL")),
                PinConnection(pin_number="5", pin_name="SDO", net_name=p.connections.get("ADDR", "GND")),
                PinConnection(pin_number="6", pin_name="VDDIO", net_name="VOUT"),
                PinConnection(pin_number="7", pin_name="GND", net_name="GND"),
                PinConnection(pin_number="8", pin_name="VDD", net_name="VOUT"),
            ]
        elif p.interface.upper() == "I2C":
            p_pkg = normalize_ic_package(p.package)
            p_package = p.package
            p_pins = [
                PinConnection(pin_number="1", pin_name="VDD", net_name="VOUT"),
                PinConnection(pin_number="2", pin_name="GND", net_name="GND"),
                PinConnection(pin_number="3", pin_name="SCL", net_name=p.connections.get("SCL", "I2C_SCL")),
                PinConnection(pin_number="4", pin_name="SDA", net_name=p.connections.get("SDA", "I2C_SDA")),
                PinConnection(pin_number="5", pin_name="INT", net_name=p.connections.get("INT", "MCU_IO0")),
                PinConnection(pin_number="6", pin_name="ADDR", net_name=p.connections.get("ADDR", "GND")),
            ]
        elif p.interface.upper() == "UART":
            p_pkg = normalize_ic_package(p.package)
            p_package = p.package
            p_pins = [
                PinConnection(pin_number="1", pin_name="VDD", net_name="VOUT"),
                PinConnection(pin_number="2", pin_name="GND", net_name="GND"),
                PinConnection(pin_number="3", pin_name="TX", net_name=p.connections.get("TX", "UART_RX")),
                PinConnection(pin_number="4", pin_name="RX", net_name=p.connections.get("RX", "UART_TX")),
                PinConnection(pin_number="5", pin_name="RTS", net_name=p.connections.get("RTS", "MCU_IO0")),
                PinConnection(pin_number="6", pin_name="CTS", net_name=p.connections.get("CTS", "MCU_IO1")),
            ]
        else:
            p_pkg = normalize_ic_package(p.package)
            p_package = p.package
            p_pins = [
                PinConnection(pin_number="1", pin_name="VDD", net_name="VOUT"),
                PinConnection(pin_number="2", pin_name="GND", net_name="GND"),
                PinConnection(pin_number="3", pin_name="IO0", net_name="MCU_IO0"),
                PinConnection(pin_number="4", pin_name="IO1", net_name="MCU_IO1"),
                PinConnection(pin_number="5", pin_name="IO2", net_name="GND"),
                PinConnection(pin_number="6", pin_name="IO3", net_name="GND"),
            ]

        # Place peripheral in bottom-right quadrant
        px = 55.0 - idx * 8.0
        py = 35.0

        p_comp = ComponentInstance(
            ref=p.ref,
            value=p.name,
            footprint=p_pkg,
            symbol_lib=f"Peripheral:{p.name}",
            pins=p_pins,
            package=p_package,
            mpn=p.name,
            description=f"Peripheral {p.name}",
            placement_x=px,
            placement_y=py,
            schematic_x=200.0 + idx * 40.0,
            schematic_y=150.0,
            ref_offset_y=0.0,
        )
        circuit.components.append(p_comp)

        # Peripheral local decoupling cap placed 3.4mm from IC (< 3.5mm proximity rule, >= 3.4mm courtyard clearance)
        cap_ref = f"C_{p.ref.replace('U_', '')}"
        c_periph = ComponentInstance(
            ref=cap_ref,
            value="100nF",
            footprint="Capacitor_SMD:C_0603_1608Metric",
            symbol_lib="Device:C",
            pins=[
                PinConnection(pin_number="1", pin_name="~", net_name="VOUT"),
                PinConnection(pin_number="2", pin_name="~", net_name="GND"),
            ],
            package="0603",
            description=f"Decoupling for {p.ref}",
            placement_x=px,
            placement_y=py - 3.4,
            schematic_x=160.0 + idx * 40.0,
            schematic_y=150.0,
            ref_offset_y=-1.6,
        )
        circuit.components.append(c_periph)

    # 5. Prune single-pin floating nets and collect only multi-pin nets into circuit.nets
    pin_counts: dict[str, int] = {}
    for comp in circuit.components:
        for p in comp.pins:
            if p.net_name:
                pin_counts[p.net_name] = pin_counts.get(p.net_name, 0) + 1

    for comp in circuit.components:
        for p in comp.pins:
            if p.net_name and pin_counts.get(p.net_name, 0) < 2:
                p.net_name = ""

    active_nets = {p.net_name for comp in circuit.components for p in comp.pins if p.net_name}
    circuit.nets = [n for n in circuit.nets if getattr(n, "name", "") in active_nets]
    existing_nets = {getattr(n, "name", ""): n for n in circuit.nets}
    for net in sorted(active_nets):
        v_val: float | None = None
        if net.upper() in ("VIN", "+5V", "5V", "+12V", "12V"):
            kind = "power"
            v_val = getattr(circuit, "vin", 5.0)
        elif net.upper() in ("VOUT", "+3V3", "3V3"):
            kind = "power"
            v_val = getattr(circuit, "vout", 3.3)
        elif net.upper() in ("DVDD_1V1", "1V1"):
            kind = "power"
            v_val = 1.1
        elif net.upper() in ("GND", "0", "VSS"):
            kind = "ground"
            v_val = 0.0
        else:
            kind = "signal"

        if net not in existing_nets:
            net_obj = NetInfo(name=net, kind=kind, voltage=v_val)
            circuit.nets.append(net_obj)
            existing_nets[net] = net_obj
        else:
            net_obj = existing_nets[net]
            if getattr(net_obj, "voltage", None) is None:
                net_obj.voltage = v_val

    return circuit


def validate_rail_voltages(circuit: SynthesizedCircuit) -> list[str]:
    """Validate that nominal voltages on connected nets do not exceed component pin voltage ratings."""
    net_voltages: dict[str, float] = {}
    for n in circuit.nets:
        name = getattr(n, "name", "") if hasattr(n, "name") else str(n)
        v = getattr(n, "voltage", None)
        if v is not None:
            net_voltages[name] = v

    for net_name in ("GND", "0", "VSS"):
        net_voltages.setdefault(net_name, 0.0)
    net_voltages.setdefault("DVDD_1V1", 1.1)
    net_voltages.setdefault("1V1", 1.1)
    net_voltages.setdefault("3V3", getattr(circuit, "vout", 3.3))
    net_voltages.setdefault("VOUT", getattr(circuit, "vout", 3.3))
    net_voltages.setdefault("VIN", getattr(circuit, "vin", 5.0))

    violations: list[str] = []
    for comp in circuit.components:
        mpn = comp.mpn or comp.value or ""
        profile = None
        for key in (mpn, comp.value, comp.ref):
            if key in CURATED_PROFILES:
                profile = CURATED_PROFILES[key]
                break
        if not profile and mpn:
            try:
                profile = resolve_component_profile(mpn)
            except Exception:
                profile = None

        if not profile or not profile.pin_vmax:
            continue

        for pin in comp.pins:
            if not pin.net_name or pin.net_name not in net_voltages:
                continue
            v_net = net_voltages[pin.net_name]
            vmax = profile.pin_vmax.get(pin.pin_name)
            if vmax is None:
                for k, lim in profile.pin_vmax.items():
                    if pin.pin_name.startswith(k):
                        vmax = lim
                        break
            if vmax is not None and v_net > vmax + 1e-4:
                violations.append(
                    f"Rail voltage violation on {comp.ref}.{pin.pin_number} ({pin.pin_name}): "
                    f"connected to '{pin.net_name}' at {v_net:.2f}V, exceeding max allowed {vmax:.2f}V"
                )

    return sorted(violations)


def validate_net_degrees(circuit: SynthesizedCircuit) -> list[str]:
    """Confirm that every named net in circuit.nets has >= 2 connected pins,
    all required MCU pins are connected (no_connect is a failure),
    and no_connect is allowed only for pins in ALLOWED_NC."""
    counts: dict[str, int] = {}
    for comp in circuit.components:
        for p in comp.pins:
            if p.net_name:
                counts[p.net_name] = counts.get(p.net_name, 0) + 1

    violations: list[str] = []
    for net in circuit.nets:
        name = getattr(net, "name", "") if hasattr(net, "name") else str(net)
        cnt = counts.get(name, 0)
        if cnt < 2:
            violations.append(f"Net '{name}' in circuit.nets has degree {cnt} (< 2)")

    for net_name, cnt in counts.items():
        if cnt < 2:
            msg = f"Connected net '{net_name}' has degree {cnt} (< 2)"
            if msg not in violations:
                violations.append(msg)

    # Required pin lint & NC check
    for comp in circuit.components:
        mpn_up = (comp.mpn or comp.value or "").upper()
        mcu_key = None
        for k in REQUIRED_FUNCTIONS:
            if k in mpn_up:
                mcu_key = k
                break

        req_pins: set[str] = set()
        if mcu_key:
            for func_info in REQUIRED_FUNCTIONS[mcu_key].values():
                for p_req in func_info["pins"]:
                    req_pins.add(p_req)

        for p in comp.pins:
            p_connected = bool(p.net_name and p.net_name.strip() and p.net_name != "NC")
            is_required = (p.pin_name in req_pins)
            if is_required:
                if not p_connected:
                    violations.append(
                        f"Required pin {comp.ref}.{p.pin_number} ({p.pin_name}) on {mcu_key} has no connection (no_connect)"
                    )
            elif not p_connected:
                if p.pin_name not in ALLOWED_NC:
                    violations.append(
                        f"Unconnected pin {comp.ref}.{p.pin_number} ({p.pin_name}) is not in ALLOWED_NC"
                    )

    return sorted(violations)


def build_from_por_file(por_path: Path | str, output_dir: Path | str) -> EmittedProject:
    """Load SystemPOR from YAML or JSON, validate, emit KiCad artifacts, and run verification."""
    p_path = Path(por_path)
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    text = p_path.read_text(encoding="utf-8")
    if p_path.suffix.lower() in (".yaml", ".yml"):
        data = yaml.safe_load(text)
    else:
        data = json.loads(text)

    por = SystemPOR(**data)

    errors = validate_system_por(por)
    if errors:
        raise ValueError(f"SystemPOR validation failed: {'; '.join(errors)}")

    circuit = synthesize_por_circuit(por)

    sch_file = out_dir / f"{por.project_name}.kicad_sch"
    pcb_file = out_dir / f"{por.project_name}.kicad_pcb"

    emit_schematic(circuit, sch_file)
    emit_pcb(circuit, pcb_file, board_size=por.board_size_mm)

    # Verification Pipeline
    c_pcb = read_file(pcb_file)
    c_sch = read_file(sch_file)

    outline_res = validate_outline(c_pcb)

    combined = Circuit(
        ir_version="1.0.0",
        units=c_pcb.units,
        sources=c_pcb.sources + c_sch.sources,
        schematic=c_sch.schematic,
        board=c_pcb.board,
        findings=[f for f in c_pcb.findings + c_sch.findings if f.code != "missing_design_side"],
    )
    reconcile_res = reconcile(combined)

    fab_obj = load_fab(por.target_fab)
    fab_res = validate_board_against_fab(pcb_file, fab_obj)

    from src.verification.gates import run_all_gates
    gate_report = run_all_gates(
        pcb_path=pcb_file,
        sch_path=sch_file,
        circuit=combined,
        fab_name=por.target_fab,
        route_if_unrouted=True,
    )

    review_res = generate_review_report(pcb_file, domain="all")
    mismatch_warnings = list(getattr(circuit, "warnings", []))
    review_res.warnings.extend(mismatch_warnings)

    date_code = datetime.date.today().strftime("%Y%m%d")
    release_name = f"{por.author}_BOARD_{por.project_name}_{date_code}"

    verification = {
        "all_passed": gate_report["all_passed"],
        "gates": gate_report["gates"],
        "outline": {
            "status": outline_res.status,
            "valid": outline_res.valid,
        },
        "reconcile": {
            "status": reconcile_res.status,
            "matches": len(reconcile_res.matches),
            "errors": reconcile_res.summary.get("errors", 0),
        },
        "fab_check": {
            "fab": por.target_fab,
            "passed": fab_res.passed,
            "violations": len(fab_res.violations),
            "cost_usd": fab_res.cost_usd,
            "lead_time_days": fab_res.lead_time_days,
        },
        "review": {
            "status": review_res.status,
            "passed": review_res.passed_count,
            "failed": review_res.failed_count,
            "unknown": review_res.unknown_count,
            "warnings": review_res.warnings,
            "failed_ids": [r.fact_id for r in review_res.results if not r.passed],
            "failed_descriptions": [r.description for r in review_res.results if not r.passed],
        },
    }

    report_file = out_dir / f"{por.project_name}_por_report.json"
    report_data = {
        "release_name": release_name,
        "project_name": por.project_name,
        "author": por.author,
        "date_code": date_code,
        "target_fab": por.target_fab,
        "board_size_mm": list(por.board_size_mm),
        "verification": verification,
        "components_count": len(circuit.components),
        "nets_count": len(circuit.nets),
    }
    report_file.write_text(json.dumps(report_data, indent=2), encoding="utf-8")

    return EmittedProject(
        name=por.project_name,
        schematic_path=sch_file,
        pcb_path=pcb_file,
        report_path=report_file,
        por=por,
        circuit=circuit,
        verification=verification,
        release_name=release_name,
    )
