"""Phase 27J Task 1 (S1): RP2040 core supply correctness and rail voltage validation."""
import pytest
from tests.test_phases_22_to_25_ground_truth import POR_DEMO_MAP
from src.emit.por import synthesize_por_circuit, validate_rail_voltages


def test_rp2040_core_supply_and_rail_voltage_validation():
    """Assert demo_16 synthesizes RP2040 with DVDD on net DVDD_1V1 at 1.1V and passes rail validation."""
    por = POR_DEMO_MAP["demo_16_por_rp2040_i2c_uart"]
    circuit = synthesize_por_circuit(por)

    u_mcu = next(c for c in circuit.components if c.ref == "U_MCU")
    dvdd_pins = [p for p in u_mcu.pins if "DVDD" in p.pin_name]
    assert len(dvdd_pins) >= 2, f"Expected at least 2 DVDD pins on RP2040, found {len(dvdd_pins)}"
    for p in dvdd_pins:
        assert p.net_name == "DVDD_1V1", f"Pin {p.pin_name} net is {p.net_name}, expected DVDD_1V1"

    # Assert VREG_VOUT is on net DVDD_1V1
    vreg_vout_pin = next(p for p in u_mcu.pins if p.pin_name == "VREG_VOUT")
    assert vreg_vout_pin.net_name == "DVDD_1V1"

    # Assert net DVDD_1V1 carries nominal voltage 1.1V
    dvdd_net = next(n for n in circuit.nets if getattr(n, "name", n) == "DVDD_1V1")
    assert getattr(dvdd_net, "voltage", None) == 1.1

    # Assert decoupling capacitors are present and connected
    c_dvdd = next(c for c in circuit.components if c.ref == "C_DVDD")
    assert c_dvdd.value == "1uF"
    assert {p.net_name for p in c_dvdd.pins} == {"DVDD_1V1", "GND"}

    c_vreg_vin = next(c for c in circuit.components if c.ref == "C_VREG_VIN")
    assert c_vreg_vin.value == "1uF"
    assert {p.net_name for p in c_vreg_vin.pins} == {"VOUT", "GND"}

    # Assert validate_rail_voltages reports no violations
    violations = validate_rail_voltages(circuit)
    assert violations == [], f"Unexpected rail voltage violations: {violations}"


def test_rp2040_rail_voltage_violation_when_tied_to_3v3():
    """Assert validate_rail_voltages fails when RP2040 DVDD pins are tied to 3.3V."""
    por = POR_DEMO_MAP["demo_16_por_rp2040_i2c_uart"]
    circuit = synthesize_por_circuit(por)

    u_mcu = next(c for c in circuit.components if c.ref == "U_MCU")
    # Deliberately tie DVDD pins to 3V3 / VOUT
    for p in u_mcu.pins:
        if "DVDD" in p.pin_name:
            p.net_name = "VOUT"

    violations = validate_rail_voltages(circuit)
    assert len(violations) > 0, "Expected rail voltage violations, got none"
    assert any("DVDD" in v and "exceeding max allowed 1.21V" in v for v in violations)
