"""Test for Phase 27J Task 3 (S3, S4): Functional minimum systems and honest net-degree lint."""
import math
from pathlib import Path
import pytest

from src.emit.por import (
    ALLOWED_NC,
    REQUIRED_FUNCTIONS,
    get_component_pad_position,
    synthesize_por_circuit,
    validate_net_degrees,
)
from src.verification.gates import DEMO_SPECS_20
from tests.test_phases_22_to_25_ground_truth import POR_DEMO_MAP


def test_demos_12_to_16_functional_minimum_systems():
    """Verify demos 12-16 have all required functions present and decoupling caps within 3.5mm."""
    demos = [
        "demo_12_por_stm32_i2c",
        "demo_13_por_stm32_uart",
        "demo_14_por_stm32_i2c_uart",
        "demo_15_por_esp32_i2c",
        "demo_16_por_rp2040_i2c_uart",
    ]

    print("\n" + "=" * 80)
    print("PHASE 27J TASK 3 (S3, S4) EXIT VERIFICATION: FUNCTIONAL MINIMUM SYSTEMS")
    print("=" * 80)

    for demo_name in demos:
        por = POR_DEMO_MAP[demo_name]
        circuit = synthesize_por_circuit(por)

        # 1. Assert validate_net_degrees passes
        violations = validate_net_degrees(circuit)
        assert violations == [], f"{demo_name} had net degree violations: {violations}"

        # Find MCU
        u_mcu = next((c for c in circuit.components if c.ref == "U_MCU"), None)
        assert u_mcu is not None, f"U_MCU missing in {demo_name}"
        mpn_up = (u_mcu.mpn or u_mcu.value or "").upper()

        mcu_key = None
        for k in REQUIRED_FUNCTIONS:
            if k in mpn_up:
                mcu_key = k
                break
        assert mcu_key is not None, f"MCU {mpn_up} not in REQUIRED_FUNCTIONS"

        reqs = REQUIRED_FUNCTIONS[mcu_key]

        print(f"\n--- {demo_name} ({mcu_key}) ---")
        print(f"{'Pin':<12} | {'Function':<16} | {'Connected Component':<30} | {'Status'}")
        print("-" * 75)

        for func_name, info in reqs.items():
            expected_ref = info["component"]
            comp_found = any(c.ref.startswith(expected_ref) or c.ref == expected_ref for c in circuit.components)
            assert comp_found, f"{demo_name} missing required component {expected_ref} for function {func_name}"

            for p_name in info["pins"]:
                pin = next((p for p in u_mcu.pins if p.pin_name == p_name), None)
                assert pin is not None, f"Pin {p_name} missing on {u_mcu.ref}"
                assert pin.net_name != "", f"Pin {p_name} is no_connect on {u_mcu.ref}"

                # Find connected components on this net
                connected = [c.ref for c in circuit.components if c.ref != u_mcu.ref and any(cp.net_name == pin.net_name for cp in c.pins)]
                conn_str = ", ".join(connected) if connected else "<none>"
                print(f"{pin.pin_name:<12} | {func_name:<16} | {conn_str:<30} | PRESENT")

        # 2. Assert decoupling caps <= 3.5mm of supplied pads
        print("\nDecoupling Proximity Verification (<= 3.5 mm):")
        decoupling_map = {
            "STM32F103": [
                ("C_MCU", "9", "VDDA"),
                ("C_MCU2", "24", "VDD_1"),
                ("C_MCU3", "36", "VDD_2"),
                ("C_MCU4", "48", "VDD_3"),
            ],
            "ESP32": [
                ("C_MCU", "2", "3V3"),
            ],
            "RP2040": [
                ("C_DVDD", "42", "VREG_VOUT"),
                ("C_DVDD1", "23", "DVDD_1"),
                ("C_DVDD2", "50", "DVDD_2"),
                ("C_VREG_VIN", "41", "VREG_VIN"),
                ("C_MCU", "44", "IOVDD_5"),
            ],
        }

        for cap_ref, pin_num, pin_desc in decoupling_map[mcu_key]:
            cap = next((c for c in circuit.components if c.ref == cap_ref), None)
            assert cap is not None, f"Decoupling capacitor {cap_ref} missing in {demo_name}"

            mcu_pad = get_component_pad_position(u_mcu, pin_num)
            cap_pad = get_component_pad_position(cap, "1")
            dist_center = math.hypot(cap.placement_x - mcu_pad[0], cap.placement_y - mcu_pad[1])
            dist_pad = math.hypot(cap_pad[0] - mcu_pad[0], cap_pad[1] - mcu_pad[1])

            print(f"  {cap_ref} -> {u_mcu.ref}.{pin_num} ({pin_desc}): pad_dist = {dist_pad:.2f} mm, center_dist = {dist_center:.2f} mm")
            assert dist_center <= 3.5, f"{cap_ref} center too far from pad {pin_num}: {dist_center:.2f} mm > 3.5 mm"
            assert dist_pad <= 3.5, f"{cap_ref} pad 1 too far from pad {pin_num}: {dist_pad:.2f} mm > 3.5 mm"


def test_validate_net_degrees_negative_cases():
    """Verify validate_net_degrees rejects disconnected required pins and unallowed NC pins."""
    por = POR_DEMO_MAP["demo_12_por_stm32_i2c"]
    circuit = synthesize_por_circuit(por)

    u_mcu = next(c for c in circuit.components if c.ref == "U_MCU")
    # Disconnect required pin PA13 (SWDIO)
    pa13 = next(p for p in u_mcu.pins if p.pin_name == "PA13")
    pa13.net_name = ""

    violations = validate_net_degrees(circuit)
    assert any("Required pin U_MCU.34 (PA13) on STM32F103 has no connection" in v for v in violations), violations

    # Test unallowed NC pin
    pa13.net_name = "MCU_SWDIO"  # restore
    # Fabricate an unallowed pin
    from src.emit.circuit import PinConnection
    u_mcu.pins.append(PinConnection(pin_number="99", pin_name="MYSTERIOUS_PIN", net_name=""))
    violations2 = validate_net_degrees(circuit)
    assert any("Unconnected pin U_MCU.99 (MYSTERIOUS_PIN) is not in ALLOWED_NC" in v for v in violations2), violations2
