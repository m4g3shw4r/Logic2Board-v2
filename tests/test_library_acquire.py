import pytest
from pathlib import Path
from unittest.mock import patch, MagicMock
from src.library.acquire import acquire_component
from src.sourcing.types import PartCandidate

@patch("src.library.acquire.find_part_by_mpn")
@patch("src.library.acquire.acquire_datasheet")
@patch("src.library.acquire.extract_datasheet_data")
@patch("src.library.acquire.generate_symbol")
@patch("src.library.acquire.generate_footprint")
def test_acquire_component_mpn(mock_gf, mock_gs, mock_edd, mock_ad, mock_find, tmp_path):
    mock_find.return_value = [PartCandidate(mpn="LM317", manufacturer="TI", provider="test", provider_part_id="123", stock=100, price_breaks=[], is_jlcpcb_basic=False)]
    mock_ad.return_value = tmp_path / "datasheet.pdf"
    
    data = MagicMock()
    data.pin_count = 3
    data.package = "SOT-223"
    data.extraction_notes = []
    data.model_dump_json.return_value = "{}"
    mock_edd.return_value = data
    
    mock_gs.return_value = (tmp_path / "sym.kicad_sym", "datasheet_parsed")
    mock_gf.return_value = (tmp_path / "fp.kicad_mod", "ipc7351")
    
    entry = acquire_component("LM317", tmp_path, force=True, no_easyeda=True)
    
    assert entry.mpn == "LM317"
    assert entry.manufacturer == "TI"
    assert entry.package == "SOT-223"
    assert entry.provenance == "mixed" # datasheet_parsed != ipc7351
    assert entry.pin_count == 3
