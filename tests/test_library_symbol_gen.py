import pytest
from pathlib import Path
from src.library.extract import DatasheetData, PinDef
from src.library.symbol_gen import generate_symbol
from src.kicad.reader import read_file

def test_generate_symbol_with_data(tmp_path):
    data = DatasheetData(
        extraction_confidence="high",
        pin_count=8,
        package="SOIC-8",
        pin_table=[
            PinDef(number="1", name="VIN", type="power"),
            PinDef(number="2", name="GND", type="ground"),
            PinDef(number="3", name="EN", type="input"),
            PinDef(number="4", name="NC", type="no_connect"),
            PinDef(number="5", name="SW", type="output"),
            PinDef(number="6", name="FB", type="input"),
            PinDef(number="7", name="COMP", type="input"),
            PinDef(number="8", name="VOUT", type="power"),
        ]
    )
    
    out_path = tmp_path / "test.kicad_sym"
    p, prov = generate_symbol(data, "TEST_PART", "TEST_MFR", out_path)
    
    assert prov == "datasheet_parsed"
    assert out_path.exists()
    
    ast = read_file(out_path)
    # Just basic check if it parsed successfully as a symbol lib
    assert ast is not None

def test_generate_symbol_skeleton(tmp_path):
    data = DatasheetData(extraction_confidence="none", pin_count=14)
    out_path = tmp_path / "skel.kicad_sym"
    
    p, prov = generate_symbol(data, "SKEL_PART", None, out_path)
    assert prov == "skeleton"
    assert out_path.exists()
