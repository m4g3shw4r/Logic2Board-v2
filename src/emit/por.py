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
    package: str = "SOIC-8"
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
        mcu_pkg = normalize_ic_package(mcu.package)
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

        # MCU placed at (10.0, 35.0) in bottom-left clear quadrant
        u_mcu = ComponentInstance(
            ref=mcu.ref,
            value=mcu.mpn,
            footprint=mcu_pkg,
            symbol_lib=f"MCU:{mcu.mpn}",
            pins=mcu_pins,
            package=mcu.package,
            mpn=mcu.mpn,
            description=f"Microcontroller {mcu.mpn}",
            placement_x=10.0,
            placement_y=35.0,
            schematic_x=80.0,
            schematic_y=150.0,
            ref_offset_y=0.0,
        )
        circuit.components.append(u_mcu)

        # MCU local decoupling capacitor placed 3.4mm from MCU (< 3.5mm proximity rule)
        c_mcu = ComponentInstance(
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
            placement_x=10.0,
            placement_y=31.6,
            schematic_x=60.0,
            schematic_y=150.0,
            ref_offset_y=-1.6,
        )
        circuit.components.append(c_mcu)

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
            schematic_x=120.0,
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
            schematic_x=140.0,
            schematic_y=135.0,
        )
        circuit.components.append(r_scl)

    # 4. Add Peripherals and Local Decoupling
    for idx, p in enumerate(por.peripherals):
        p_pkg = normalize_ic_package(p.package)
        if p.interface.upper() == "I2C":
            p_pins = [
                PinConnection(pin_number="1", pin_name="VDD", net_name="VOUT"),
                PinConnection(pin_number="2", pin_name="GND", net_name="GND"),
                PinConnection(pin_number="3", pin_name="SCL", net_name=p.connections.get("SCL", "I2C_SCL")),
                PinConnection(pin_number="4", pin_name="SDA", net_name=p.connections.get("SDA", "I2C_SDA")),
                PinConnection(pin_number="5", pin_name="INT", net_name=p.connections.get("INT", "MCU_IO0")),
                PinConnection(pin_number="6", pin_name="ADDR", net_name=p.connections.get("ADDR", "GND")),
            ]
        elif p.interface.upper() == "UART":
            p_pins = [
                PinConnection(pin_number="1", pin_name="VDD", net_name="VOUT"),
                PinConnection(pin_number="2", pin_name="GND", net_name="GND"),
                PinConnection(pin_number="3", pin_name="TX", net_name=p.connections.get("TX", "UART_RX")),
                PinConnection(pin_number="4", pin_name="RX", net_name=p.connections.get("RX", "UART_TX")),
                PinConnection(pin_number="5", pin_name="RTS", net_name=p.connections.get("RTS", "MCU_IO0")),
                PinConnection(pin_number="6", pin_name="CTS", net_name=p.connections.get("CTS", "MCU_IO1")),
            ]
        else:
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
            package=p.package,
            mpn=p.name,
            description=f"Peripheral {p.name}",
            placement_x=px,
            placement_y=py,
            schematic_x=180.0 + idx * 40.0,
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

    # 5. Collect all nets into circuit.nets
    existing_nets = {n.name for n in circuit.nets}
    for comp in circuit.components:
        for p in comp.pins:
            if p.net_name and p.net_name not in existing_nets:
                circuit.nets.append(NetInfo(name=p.net_name, kind="signal"))
                existing_nets.add(p.net_name)

    return circuit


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

    review_res = generate_review_report(pcb_file, domain="all")

    date_code = datetime.date.today().strftime("%Y%m%d")
    release_name = f"{por.author}_BOARD_{por.project_name}_{date_code}"

    verification = {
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
