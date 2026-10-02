import pytest
from pathlib import Path
from src.library.extract import DatasheetData
from src.library.footprint_gen import generate_footprint
from src.kicad.reader import read_file
from unittest.mock import patch

def test_generate_footprint_ipc7351(tmp_path):
    data = DatasheetData(extraction_confidence="high")
    out_path = tmp_path / "0402.kicad_mod"
    p, prov = generate_footprint(data, "RES", "0402", out_path)
    
    assert prov == "ipc7351"
    assert out_path.exists()
    
    ast = read_file(out_path)
    assert ast is not None

def test_generate_footprint_skeleton(tmp_path):
    data = DatasheetData(extraction_confidence="none", pin_count=12)
    out_path = tmp_path / "skel.kicad_mod"
    p, prov = generate_footprint(data, "UNKNOWN", "UNKNOWN_PKG", out_path)
    
    assert prov == "skeleton"
    assert out_path.exists()
