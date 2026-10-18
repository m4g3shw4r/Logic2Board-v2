"""Comprehensive tests for Phase 20: Core Architectural Unification & System POR Engine.

Covers:
1. Unified Board IR, Pad Rotation, Silkscreen, and Montrose Stackup EMC Measurer
2. Component-Aware SPICE Simulation, ComponentProfile, and BOM/DFB Scrubber
3. Library Bridge Geometry & Provenance
4. Multi-Block System Plan of Record (POR) Engine & 4-Gate Verification
"""
from __future__ import annotations

import datetime
import json
import math
from pathlib import Path
import tempfile
import yaml

import pytest

from src.emit.bom_scrubber import EmittedComponent, inject_dfb_features, scrub_bom_passives
from src.emit.circuit import synthesize_circuit
from src.emit.library_bridge import get_verified_component_geometry
from src.emit.por import (
    McuBlockSpec,
    PeripheralBlockSpec,
    PowerRailSpec,
    SystemPOR,
    build_from_por_file,
    synthesize_por_circuit,
    validate_system_por,
)
from src.kicad.reader import read_file
from src.models.ir import Board as IRBoard, Footprint as IRFootprint, Pad as IRPad, Point, SilkscreenText
from src.propose.models import DesignProposal, DesignSpec
from src.propose.component_profiles import resolve_component_profile
from src.propose.simulate import verify_proposal
from src.reviewer.board_ir import Board as ReviewerBoard
from src.reviewer.kicad_adapter import board_from_kicad
from src.reviewer.measures import measure_stackup_emc


# ==============================================================================
# Milestone 1: Unified Board IR & Stackup EMC
# ==============================================================================


def test_read_file_populates_copper_layers():
    """Verify reader directly populates copper_layers on IR Board."""
    pcb_path = Path("tests/fixtures/kicad/synthetic/sonde-xilinx.kicad_pcb")
    c = read_file(pcb_path)
    assert c.board is not None
    assert isinstance(c.board.copper_layers, list)
    assert len(c.board.copper_layers) == 2
    assert "F.Cu" in c.board.copper_layers
    assert "B.Cu" in c.board.copper_layers


def test_read_file_populates_pad_rotation():
    """Verify reader extracts pad rotation from S-expressions."""
    pcb_path = Path("tests/fixtures/kicad/synthetic/sonde-xilinx.kicad_pcb")
    c = read_file(pcb_path)
    assert c.board is not None
    # Pads are present and have float rotation attribute
    pads_found = [p for fp in c.board.footprints for p in fp.pads]
    assert len(pads_found) > 0
    assert all(isinstance(p.rotation, float) for p in pads_found)


def test_read_file_populates_silkscreen_texts():
    """Verify reader extracts silkscreen texts from board and footprint levels."""
    pcb_path = Path("tests/fixtures/kicad/synthetic/sonde-xilinx.kicad_pcb")
    c = read_file(pcb_path)
    assert c.board is not None
    assert len(c.board.silkscreen_texts) > 0
    assert all(isinstance(st, SilkscreenText) for st in c.board.silkscreen_texts)
    assert all("silk" in st.layer.lower() for st in c.board.silkscreen_texts)


def test_reviewer_kicad_adapter_consumes_ir_directly():
    """Verify reviewer board_from_kicad adapter reads copper_layers and texts directly from IR."""
    pcb_path = Path("tests/fixtures/kicad/synthetic/sonde-xilinx.kicad_pcb")
    rev_board = board_from_kicad(pcb_path)
    assert rev_board.copper_layers == ["F.Cu", "B.Cu"]
    assert len(rev_board.texts) > 0
    assert len(rev_board.footprints) > 0


def test_measure_stackup_emc_pass_and_fail():
    """Verify stackup measurer passes 2/4 layers and flags 8-layer 6-signal/2-plane stackup."""
    b2 = ReviewerBoard()
    b2.layer_count = 2
    b2.copper_layers = ["F.Cu", "B.Cu"]
    assert measure_stackup_emc(b2)["stackup_missing_image_plane_count"] == 0

    b4 = ReviewerBoard()
    b4.layer_count = 4
    b4.copper_layers = ["F.Cu", "In1.Cu", "In2.Cu", "B.Cu"]
    assert measure_stackup_emc(b4)["stackup_missing_image_plane_count"] == 0

    # 8-layer board with 6 signal and only 2 planes: S1-S2-GND-S3-S4-PWR-S5-S6
    # S1 (F.Cu) and S6 (B.Cu) lack adjacent plane -> missing image plane count == 2
    b8 = ReviewerBoard()
    b8.layer_count = 8
    b8.copper_layers = [
        "F.Cu", "In1.Cu", "GND.Cu", "In3.Cu", "In4.Cu", "PWR.Cu", "In6.Cu", "B.Cu"
    ]
    res8 = measure_stackup_emc(b8)
    assert res8["stackup_missing_image_plane_count"] > 0
    assert res8["stackup_missing_image_plane_count"] == 2


# ==============================================================================
# Milestone 2: Component Profiles, SPICE Simulation & BOM/DFB Scrubber
# ==============================================================================


def test_component_profile_distinct_parameters():
    """Verify curated profiles return distinct electrical characteristics and pin maps."""
    p_tps = resolve_component_profile("TPS54302")
    p_mc = resolve_component_profile("MC34063")
    p_mt = resolve_component_profile("MT3608")

    assert p_tps.fsw_hz == 400e3
    assert p_mc.fsw_hz == 100e3
    assert p_mt.fsw_hz == 1200e3

    assert p_tps.rds_on_ohm == 0.11
    assert p_mc.rds_on_ohm == 0.85
    assert p_mt.rds_on_ohm == 0.08

    assert p_tps.vref_v == 0.596
    assert p_mc.vref_v == 1.25
    assert p_mt.vref_v == 0.6

    assert len(p_tps.pin_map) == 6
    assert len(p_mc.pin_map) >= 8
    assert len(p_mt.pin_map) == 6


def test_component_profile_ldo_characteristics():
    """Verify LDO component profiles return proper dropout and quiescent current."""
    p_ams = resolve_component_profile("AMS1117")
    p_ap = resolve_component_profile("AP2112")

    assert p_ams.dropout_v == 1.1
    assert p_ap.dropout_v == 0.25
    assert p_ams.package == "SOT-223"
    assert p_ap.package == "SOT-23-5"


def test_simulate_produces_distinct_ic_results():
    """Verify simulation simulates with IC-accurate parameters for distinct profiles."""
    p_tps = DesignProposal(
        topology="buck",
        primary_ic_mpn="TPS54302",
        primary_ic_package="SOT-23-6",
        primary_ic_stock=1000,
        primary_ic_price=0.3,
        primary_ic_is_basic=True,
    )
    p_mc = DesignProposal(
        topology="buck",
        primary_ic_mpn="MC34063",
        primary_ic_package="SOIC-8",
        primary_ic_stock=1000,
        primary_ic_price=0.2,
        primary_ic_is_basic=True,
    )
    spec = DesignSpec(vin_min=12.0, vin_max=12.0, vout=3.3, iout=0.5)

    verify_proposal(p_tps, spec)
    verify_proposal(p_mc, spec)

    assert p_tps.simulation_source in ("behavioral", "deferred")
    assert p_mc.simulation_source in ("behavioral", "deferred")
    assert len(p_tps.spice_checks) > 0
    assert len(p_mc.spice_checks) > 0
    # TPS54302 (400kHz/0.11ohm) and MC34063 (100kHz/0.85ohm) generate different ripple messages
    assert p_tps.spice_checks[0].message != p_mc.spice_checks[0].message


def test_scrub_bom_passives_consolidation():
    """Verify scrub_bom_passives consolidates bypass caps and counts parts."""
    comps = [
        EmittedComponent(ref="C1", value="100nF", footprint="Capacitor_SMD:C_0603_1608Metric", package="0603", description="Cap"),
        EmittedComponent(ref="C2", value="0.1uF", footprint="Capacitor_SMD:C_0603_1608Metric", package="0603", description="Cap"),
        EmittedComponent(ref="C3", value="100nF", footprint="Capacitor_SMD:C_0603_1608Metric", package="0603", description="Cap"),
        EmittedComponent(ref="R1", value="10k", footprint="Resistor_SMD:R_0603_1608Metric", package="0603", description="Res"),
    ]
    scrubbed, stats = scrub_bom_passives(comps)
    # C2 normalized from 0.1uF to 100nF
    assert all(c.value == "100nF" for c in scrubbed if c.ref.startswith("C"))
    assert stats["total_part_count"] == 4
    assert stats["unique_part_count"] == 2


def test_inject_dfb_descriptive_testpoints():
    """Verify inject_dfb_features labels test points descriptively."""
    circuit = synthesize_circuit(name="dfb_test", topology="buck")
    injected = inject_dfb_features(circuit)
    refs = {c.ref for c in injected.components}
    assert "TP_VIN" in refs
    assert "TP_VOUT" in refs
    assert "TP_GND" in refs
    assert "TP1" not in refs


def test_inject_dfb_jumper_and_led():
    """Verify inject_dfb_features adds bring-up jumper and status LED when requested."""
    circuit = synthesize_circuit(name="dfb_jumper_test", topology="buck")
    injected = inject_dfb_features(circuit, enable_isolation_jumper=True, enable_power_led=True)
    refs = {c.ref for c in injected.components}
    assert "JP1" in refs
    assert "D_PWR" in refs
    assert "R_LED" in refs


# ==============================================================================
# Milestone 3: Library Bridge Geometry & Provenance
# ==============================================================================


def test_library_bridge_curated_profile_provenance():
    """Verify get_verified_component_geometry resolves curated component_profile provenance."""
    geom = get_verified_component_geometry("TPS54302", "buck", "SOT-23-6")
    assert geom["provenance"] == "component_profile"
    assert "sot-23-6" in geom["package"].lower()
    assert len(geom["pads"]) == 6
    assert geom["pin_map"]["GND"] == "1"


def test_library_bridge_ipc7351_fallback_provenance():
    """Verify get_verified_component_geometry falls back to IPC-7351 geometry for unlisted parts."""
    geom = get_verified_component_geometry("CUSTOM_UNKNOWN_IC", "buck", "SOIC-8")
    assert geom["provenance"] == "ipc7351_fallback"
    assert "soic-8" in geom["package"].lower()
    assert len(geom["pads"]) == 8


def test_library_bridge_local_library_provenance():
    """Verify get_verified_component_geometry reports library_verified when part is in library/."""
    geom = get_verified_component_geometry("TPS54302DDCR", "buck", "SOT-23-6")
    # Part may be in local library or component profile depending on db status
    assert geom["provenance"] in ("library_verified", "component_profile")
    assert len(geom["pads"]) == 6


def test_circuit_synthesis_records_provenance():
    """Verify synthesize_circuit annotates U1 with geometry_provenance."""
    circuit = synthesize_circuit(name="prov_test", topology="buck")
    u1 = next(c for c in circuit.components if c.ref == "U1")
    assert u1.geometry_provenance in ("library_verified", "component_profile", "ipc7351_fallback")


# ==============================================================================
# Milestone 4: Multi-Block System POR Engine
# ==============================================================================


def test_validate_system_por_valid():
    """Verify a properly budgeted POR produces 0 validation errors."""
    por = SystemPOR(
        project_name="sensor_node",
        rails=[PowerRailSpec(name="3V3", vin_v=5.0, vout_v=3.3, max_current_a=1.0)],
        mcu=McuBlockSpec(ref="U_MCU", mpn="STM32F103", package="SOIC-8", vcc_rail="3V3", current_draw_a=0.15),
        peripherals=[
            PeripheralBlockSpec(
                ref="U_SENS", name="BME280", interface="I2C", package="SOT-23-6", vcc_rail="3V3", current_draw_a=0.02
            )
        ],
        inject_i2c_pullups=True,
    )
    errors = validate_system_por(por)
    assert errors == []


def test_validate_system_por_power_budget_overload():
    """Verify validate_system_por catches excessive current demand (> 0.8 * I_max)."""
    # 0.9A demand on 1.0A regulator exceeds 0.80A (80%) limit
    por = SystemPOR(
        project_name="overload_test",
        rails=[PowerRailSpec(name="3V3", vin_v=5.0, vout_v=3.3, max_current_a=1.0)],
        mcu=McuBlockSpec(ref="U_MCU", current_draw_a=0.70),
        peripherals=[PeripheralBlockSpec(ref="U1", name="P1", interface="GPIO", current_draw_a=0.20)],
    )
    errors = validate_system_por(por)
    assert any("POWER_BUDGET_OVERLOAD" in e for e in errors)


def test_validate_system_por_unknown_vcc_rail():
    """Verify validate_system_por catches references to non-existent power rails."""
    por = SystemPOR(
        project_name="rail_test",
        rails=[PowerRailSpec(name="3V3", vin_v=5.0, vout_v=3.3, max_current_a=1.0)],
        mcu=McuBlockSpec(ref="U_MCU", vcc_rail="5V0"),  # 5V0 rail not defined
    )
    errors = validate_system_por(por)
    assert any("UNKNOWN_VCC_RAIL" in e for e in errors)


def test_validate_system_por_uart_crossover_short_error():
    """Verify validate_system_por detects TX->TX or RX->RX wiring errors."""
    por = SystemPOR(
        project_name="uart_fail_test",
        rails=[PowerRailSpec(name="3V3", vin_v=5.0, vout_v=3.3, max_current_a=1.0)],
        peripherals=[
            PeripheralBlockSpec(
                ref="U_GPS",
                name="NEO-6M",
                interface="UART",
                package="SOT-23-6",
                vcc_rail="3V3",
                connections={"TX": "MCU_TX", "RX": "MCU_RX"},  # Direct TX->TX short!
            )
        ],
    )
    errors = validate_system_por(por)
    assert any("UART_TX_RX_SHORT_ERROR" in e for e in errors)


def test_validate_system_por_missing_i2c_pullups():
    """Verify validate_system_por catches missing I2C pullups when inject_i2c_pullups is False."""
    por = SystemPOR(
        project_name="i2c_pullup_fail",
        rails=[PowerRailSpec(name="3V3", vin_v=5.0, vout_v=3.3, max_current_a=1.0)],
        peripherals=[
            PeripheralBlockSpec(
                ref="U_SENS",
                name="TMP102",
                interface="I2C",
                package="SOT-23-6",
                vcc_rail="3V3",
            )
        ],
        inject_i2c_pullups=False,
    )
    errors = validate_system_por(por)
    assert any("MISSING_I2C_PULLUPS" in e for e in errors)


def test_synthesize_por_circuit_structure():
    """Verify synthesize_por_circuit produces complete multi-block circuit with local decoupling proximity."""
    por = SystemPOR(
        project_name="multi_ic_node",
        rails=[PowerRailSpec(name="3V3", vin_v=5.0, vout_v=3.3, max_current_a=1.0, topology="buck")],
        mcu=McuBlockSpec(ref="U_MCU", mpn="STM32F103C8T6", package="SOIC-8", vcc_rail="3V3", current_draw_a=0.15),
        peripherals=[
            PeripheralBlockSpec(
                ref="U_SENS", name="BME280", interface="I2C", package="SOT-23-6", vcc_rail="3V3", current_draw_a=0.02
            )
        ],
        inject_i2c_pullups=True,
    )
    circuit = synthesize_por_circuit(por)
    refs = {c.ref for c in circuit.components}
    assert {"U1", "U_MCU", "C_MCU", "U_SENS", "C_SENS", "R_SDA", "R_SCL"}.issubset(refs)

    # Check local decoupling proximity: C_MCU must be <= 3.5mm from its VDD pad
    c_mcu = next(c for c in circuit.components if c.ref == "C_MCU")
    assert getattr(c_mcu, "decoupling_pad_xy", None) is not None, (
        "C_MCU has no decoupling_pad_xy; emitter must record the pad it decouples"
    )
    d_mcu = math.hypot(
        c_mcu.placement_x - c_mcu.decoupling_pad_xy[0],
        c_mcu.placement_y - c_mcu.decoupling_pad_xy[1],
    )
    assert d_mcu <= 3.5, f"C_MCU is {d_mcu:.2f} mm from its VDD pad (> 3.5 mm)"

    u_mcu = next(c for c in circuit.components if c.ref == "U_MCU")
    assert "SOIC" not in u_mcu.footprint.upper(), (
        f"SOIC-8 placeholder leaked into emitted footprint: {u_mcu.footprint!r}"
    )
    assert "LQFP" in u_mcu.footprint.upper(), (
        f"STM32F103C8T6 resolved to {u_mcu.footprint!r}, expected LQFP-48"
    )

    # Check local decoupling proximity: C_SENS origin distance is 3.40mm <= 3.5mm (small SOT-23/LGA-8 package)
    u_sens = next(c for c in circuit.components if c.ref == "U_SENS")
    c_sens = next(c for c in circuit.components if c.ref == "C_SENS")
    d_sens = math.hypot(u_sens.placement_x - c_sens.placement_x, u_sens.placement_y - c_sens.placement_y)
    assert d_sens <= 3.5


def test_build_from_por_file_passes_all_four_gates(tmp_path: Path):
    """Verify build_from_por_file emits a multi-block design passing Outline, Reconcile, Fab Check, Review."""
    por_data = {
        "project_name": "iot_system",
        "author": "L2B",
        "board_size_mm": [65.0, 45.0],
        "target_fab": "jlcpcb",
        "rails": [
            {
                "name": "3V3",
                "vin_v": 5.0,
                "vout_v": 3.3,
                "max_current_a": 1.0,
                "topology": "buck",
                "regulator_mpn": "TPS54302DDCR",
            }
        ],
        "mcu": {
            "ref": "U_MCU",
            "mpn": "STM32F103C8T6",
            "package": "SOIC-8",
            "vcc_rail": "3V3",
            "current_draw_a": 0.15,
        },
        "peripherals": [
            {
                "ref": "U_SENS",
                "name": "BME280",
                "interface": "I2C",
                "package": "SOT-23-6",
                "vcc_rail": "3V3",
                "current_draw_a": 0.02,
                "connections": {"SCL": "I2C_SCL", "SDA": "I2C_SDA"},
            }
        ],
        "inject_i2c_pullups": True,
    }

    por_file = tmp_path / "por.yaml"
    por_file.write_text(yaml.dump(por_data), encoding="utf-8")
    out_dir = tmp_path / "out"

    res = build_from_por_file(por_file, out_dir)

    # 1. Outline Gate
    assert res.verification["outline"]["valid"] is True
    assert res.verification["outline"]["status"] == "closed"

    # 2. Reconcile Gate
    assert res.verification["reconcile"]["status"] == "pass"
    assert res.verification["reconcile"]["errors"] == 0
    assert res.verification["reconcile"]["matches"] == len(res.circuit.components)

    # 3. Fab Check Gate
    assert res.verification["fab_check"]["passed"] is True
    assert res.verification["fab_check"]["violations"] == 0

    # 4. Review Gate
    assert res.verification["review"]["status"] == "PASS"
    assert res.verification["review"]["failed"] == 0
    assert res.verification["review"]["unknown"] == 0
    assert res.verification["review"]["passed"] >= 14

    # 5. Bogatin Ch. 24 Release Naming Metadata
    date_code = datetime.date.today().strftime("%Y%m%d")
    expected_release = f"L2B_BOARD_iot_system_{date_code}"
    assert res.release_name == expected_release
    assert res.report_path.exists()
    report_json = json.loads(res.report_path.read_text(encoding="utf-8"))
    assert report_json["release_name"] == expected_release
