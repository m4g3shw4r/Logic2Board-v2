"""Tests for unqualified bundle rendering and LCSC footprint provenance checks.

Private renderer calls exercise unqualified output behavior, not release approval.
"""
import csv
from pathlib import Path

import pytest
import yaml

from src.bom.generator import _normalize_package
from src.emit.circuit import ComponentInstance, PinConnection, SynthesizedCircuit
from src.emit.pcb import emit_pcb
from src.emit.release import _render_unqualified_fab_bundle, load_verified_lcsc_table, resolve_lcsc_code


@pytest.fixture
def clean_circuit() -> SynthesizedCircuit:
    """Fixture providing a clean circuit with known verified components."""
    return SynthesizedCircuit(
        name="test_clean_board",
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
            ComponentInstance(
                ref="R2",
                value="1k",
                package="0603",
                footprint="Resistor_SMD:R_0603_1608Metric",
                pins=[
                    PinConnection(pin_number="1", pin_name="~", net_name="FB"),
                    PinConnection(pin_number="2", pin_name="~", net_name="GND"),
                ],
                placement_x=28.0,
                placement_y=18.0,
            ),
        ],
    )


def test_every_bom_row_lcsc_code_resolves_to_matching_package(tmp_path: Path, clean_circuit: SynthesizedCircuit):
    """Test 1: Every BOM row's lcsc_code must resolve to a record whose returned_package matches the row's footprint."""
    pcb_path = tmp_path / "board.kicad_pcb"
    emit_pcb(clean_circuit, pcb_path)

    bundle = _render_unqualified_fab_bundle(
        pcb_path=pcb_path,
        output_dir=tmp_path / "release",
        include_lcsc=True,
    )

    table = load_verified_lcsc_table()
    assert len(table) > 0, "LCSC verified table is empty"

    with open(bundle.bom_csv_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            code = row["LCSC"]
            fp = row["Footprint"]
            assert code != "UNVERIFIED", f"BOM row has UNVERIFIED code: {row}"

            # Find matching record in table
            matched_record = None
            for entry in table.values():
                if entry.get("lcsc_code") == code:
                    matched_record = entry
                    break

            assert matched_record is not None, f"LCSC code {code} not found in verified table"
            ret_pkg = matched_record.get("returned_package", "")
            norm_fp = _normalize_package(fp) or fp
            norm_ret = _normalize_package(ret_pkg) or ret_pkg

            # Match criteria: returned_package contains footprint string, or normalized package matches
            matches = (
                norm_fp.lower() in ret_pkg.lower()
                or norm_ret.lower() in fp.lower()
                or (norm_fp and norm_ret and norm_fp.lower() == norm_ret.lower())
            )
            assert matches, (
                f"Package mismatch for BOM row {row['Comment']} ({fp}): "
                f"LCSC {code} returned package '{ret_pkg}'"
            )


def test_deliberately_wrong_footprint_returns_unverified_and_refuses(tmp_path: Path):
    """Test 2: A deliberately wrong footprint in the YAML (e.g. 22uH|L_7.3x7.3_H4.5 pointing at ANR3015T220M)
    must return UNVERIFIED and the BOM emitter must refuse.
    """
    # Create temporary YAML with deliberately mismatched footprint
    bad_yaml_content = [
        {
            "key": "22uH|L_7.3x7.3_H4.5",
            "lcsc_code": "C6364792",
            "returned_mpn": "ANR3015T220M",
            "returned_package": "3.0x1.5mm",  # Wrong! Does not match 7.3x7.3 mm
            "stock": 120000,
            "source_url": "https://www.lcsc.com/product-detail/C6364792.html",
        }
    ]
    bad_yaml = tmp_path / "bad_lcsc.yaml"
    bad_yaml.write_text(yaml.dump(bad_yaml_content), encoding="utf-8")

    # 1. Loader must reject the entry and mark it UNVERIFIED
    bad_table = load_verified_lcsc_table(bad_yaml)
    assert bad_table["22uH|L_7.3x7.3_H4.5"]["lcsc_code"] == "UNVERIFIED"
    assert bad_table["22uH|L_7.3x7.3_H4.5"].get("rejected") is True

    # 2. Resolver must return UNVERIFIED
    resolved = resolve_lcsc_code(
        val="22uH",
        pkg="Inductor_SMD:L_7.3x7.3_H4.5",
        mpn="ANR3015T220M",
        table=bad_table,
    )
    assert resolved == "UNVERIFIED"

    # 3. Emitter must refuse to emit BOM with strict_lcsc=True
    circuit = SynthesizedCircuit(
        name="test_bad_board",
        topology="buck",
        vin=12.0,
        vout=3.3,
        iout=1.0,
        components=[
            ComponentInstance(
                ref="L1",
                value="22uH",
                mpn="ANR3015T220M",
                package="L_7.3x7.3_H4.5",
                footprint="Inductor_SMD:L_7.3x7.3_H4.5",
                pins=[
                    PinConnection(pin_number="1", pin_name="1", net_name="SW"),
                    PinConnection(pin_number="2", pin_name="2", net_name="VOUT"),
                ],
                placement_x=20.0,
                placement_y=15.0,
            )
        ],
    )
    pcb_path = tmp_path / "bad_board.kicad_pcb"
    emit_pcb(circuit, pcb_path)

    # In strict mode, _render_unqualified_fab_bundle must refuse to emit
    with pytest.raises(ValueError, match="BOM emission refused: unverified LCSC part"):
        _render_unqualified_fab_bundle(
            pcb_path=pcb_path,
            output_dir=tmp_path / "bad_release",
            include_lcsc=True,
            strict_lcsc=True,
        )
