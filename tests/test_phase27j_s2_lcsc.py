"""Phase 27J Task 2 (S2): LCSC provenance validation and release bundle checklist.

Private renderer calls exercise unqualified output behavior, not release approval.
"""
import csv
from pathlib import Path

import pytest
import yaml

from src.emit.circuit import ComponentInstance, PinConnection, SynthesizedCircuit
from src.emit.pcb import emit_pcb
from src.emit.release import _render_unqualified_fab_bundle, load_verified_lcsc_table
from src.kicad.reader import read_file


@pytest.fixture
def clean_synthesized_circuit() -> SynthesizedCircuit:
    """Fixture providing a known verified circuit."""
    return SynthesizedCircuit(
        name="test_lcsc_board",
        topology="buck",
        vin=12.0,
        vout=3.3,
        iout=1.0,
        components=[
            ComponentInstance(
                ref="U1",
                value="TPS54302",
                mpn="TPS54302DDCR",
                package="SOT-23-6",
                footprint="Package_TO_SOT_SMD:SOT-23-6",
                pins=[
                    PinConnection(pin_number="1", pin_name="GND", net_name="GND"),
                    PinConnection(pin_number="2", pin_name="SW", net_name="SW"),
                    PinConnection(pin_number="3", pin_name="VIN", net_name="VIN"),
                    PinConnection(pin_number="4", pin_name="FB", net_name="FB"),
                    PinConnection(pin_number="5", pin_name="EN", net_name="VIN"),
                    PinConnection(pin_number="6", pin_name="BOOT", net_name="BOOT"),
                ],
                placement_x=20.0,
                placement_y=15.0,
            ),
            ComponentInstance(
                ref="C1",
                value="10uF",
                package="0805",
                footprint="Capacitor_SMD:C_0805_2012Metric",
                pins=[
                    PinConnection(pin_number="1", pin_name="~", net_name="VIN"),
                    PinConnection(pin_number="2", pin_name="~", net_name="GND"),
                ],
                placement_x=12.0,
                placement_y=15.0,
            ),
            ComponentInstance(
                ref="R1",
                value="10k",
                package="0603",
                footprint="Resistor_SMD:R_0603_1608Metric",
                pins=[
                    PinConnection(pin_number="1", pin_name="~", net_name="VOUT"),
                    PinConnection(pin_number="2", pin_name="~", net_name="FB"),
                ],
                placement_x=28.0,
                placement_y=15.0,
            ),
        ],
    )


def test_bom_lcsc_codes_present_in_verified_yaml(tmp_path: Path, clean_synthesized_circuit: SynthesizedCircuit):
    """Assert all emitted BOM LCSC codes are present in data/lcsc_verified.yaml."""
    pcb_path = tmp_path / "board.kicad_pcb"
    emit_pcb(clean_synthesized_circuit, pcb_path)
    board = read_file(pcb_path)

    bundle = _render_unqualified_fab_bundle(
        pcb_path=pcb_path,
        output_dir=tmp_path / "release",
        include_lcsc=True,
    )

    table = load_verified_lcsc_table()
    verified_codes = {entry["lcsc_code"] for entry in table.values()}

    with open(bundle.bom_csv_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        assert "LCSC" in reader.fieldnames, "BOM missing LCSC column"
        for row in reader:
            code = row["LCSC"]
            assert code != "UNVERIFIED", f"Unexpected UNVERIFIED part in clean design: {row}"
            assert code in verified_codes, f"LCSC code '{code}' not found in data/lcsc_verified.yaml"

    assert bundle.checklist_passed is True
    assert bundle.checklist_items.get("all_lcsc_parts_verified") is True


def test_unknown_part_yields_unverified_and_checklist_failure(tmp_path: Path, clean_synthesized_circuit: SynthesizedCircuit):
    """Assert unknown components get UNVERIFIED and fail bundle release checklist."""
    # Inject unknown mystery IC
    clean_synthesized_circuit.components.append(
        ComponentInstance(
            ref="U_UNKNOWN",
            value="MYSTERY_CHIP_9999",
            mpn="MYSTERY_CHIP_9999",
            package="QFN-16",
            footprint="Package_DFN_QFN:QFN-16-1EP_3x3mm_P0.5mm_EP1.8x1.8mm",
            pins=[
                PinConnection(pin_number="1", pin_name="VCC", net_name="VIN"),
                PinConnection(pin_number="2", pin_name="GND", net_name="GND"),
            ],
            placement_x=40.0,
            placement_y=20.0,
        )
    )

    pcb_path = tmp_path / "board.kicad_pcb"
    emit_pcb(clean_synthesized_circuit, pcb_path)
    board = read_file(pcb_path)

    bundle = _render_unqualified_fab_bundle(
        pcb_path=pcb_path,
        output_dir=tmp_path / "release_unknown",
        include_lcsc=True,
    )

    with open(bundle.bom_csv_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        unverified_rows = [row for row in reader if row["LCSC"] == "UNVERIFIED"]
        assert len(unverified_rows) > 0, "Expected at least one UNVERIFIED row in BOM"
        assert any("U_UNKNOWN" in row["Designator"] for row in unverified_rows)

    assert bundle.checklist_passed is False
    assert bundle.checklist_items.get("all_lcsc_parts_verified") is False
    assert len(bundle.unverified_lcsc_rows) > 0
