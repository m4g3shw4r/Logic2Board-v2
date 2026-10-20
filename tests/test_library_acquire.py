from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from src.library.acquire import acquire_component
from src.sourcing.types import PartCandidate, PartSearchResult


@pytest.fixture(autouse=True)
def mock_provider_boundaries(monkeypatch):
    """Keep acquisition tests independent of distributor clients and local caches."""
    client = MagicMock()
    client.search.return_value = PartSearchResult(provider="lcsc", results=[])
    client.get_part.return_value = None
    monkeypatch.setattr("src.library.acquire.LcscClient", lambda: client)
    monkeypatch.setattr("src.library.datasheet.LcscClient", lambda: client)
    monkeypatch.setattr("src.library.datasheet.find_part_by_mpn", lambda _: [])


@patch("src.library.acquire.find_part_by_mpn")
@patch("src.library.acquire.acquire_datasheet")
@patch("src.library.acquire.extract_datasheet_data")
@patch("src.library.acquire.generate_symbol")
@patch("src.library.acquire.generate_footprint")
def test_acquire_component_mpn(mock_gf, mock_gs, mock_edd, mock_ad, mock_find, tmp_path):
    mock_find.return_value = [PartCandidate(mpn="LM317", manufacturer="TI", package_code="SOT-223", package_pin_count=3, provider="test", provider_part_id="123", stock=100, price_breaks=[], is_jlcpcb_basic=False)]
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

@patch("src.library.acquire.find_part_by_mpn")
@patch("src.library.acquire.acquire_datasheet")
@patch("src.sourcing.easyeda.fetch_easyeda_component")
@patch("src.kicad.easyeda_converter.convert_both")
@patch("src.kicad.reader.read_file")
@pytest.mark.network
def test_acquire_mpn_routes_through_easyeda(mock_rf, mock_cb, mock_fec, mock_ad, mock_find, tmp_path):
    mock_find.return_value = [PartCandidate(mpn="LM317", manufacturer="TI", package_code="SOT-223", package_pin_count=3, provider="lcsc", provider_part_id="C347367", stock=100, price_breaks=[], is_jlcpcb_basic=False)]
    mock_ad.return_value = None # No datasheet
    
    mock_fec.return_value = MagicMock()
    mock_res = MagicMock()
    # Create fake files so shutil.move works
    (tmp_path / "sym_tmp.kicad_sym").touch()
    (tmp_path / "fp_tmp.kicad_mod").touch()
    mock_res.symbol_path = tmp_path / "sym_tmp.kicad_sym"
    mock_res.footprint_path = tmp_path / "fp_tmp.kicad_mod"
    mock_cb.return_value = mock_res
    
    # Mock ast to return 4 pins
    mock_node = MagicMock()
    mock_node.is_list = True
    mock_item = MagicMock()
    mock_item.is_atom = True
    mock_item.value = "pin"
    mock_node.items = [mock_item]
    
    mock_ast = MagicMock()
    mock_ast.is_list = True
    mock_ast.items = [mock_node] * 4
    mock_rf.return_value = mock_ast
    
    entry = acquire_component("LM317", tmp_path, force=True)
    
    mock_fec.assert_called_once_with("C347367")
    assert entry.pin_count == 4
    assert entry.provenance == "easyeda"

@patch("src.library.acquire.LcscClient")
@patch("src.sourcing.easyeda.fetch_easyeda_component")
@patch("src.kicad.easyeda_converter.convert_both")
def test_acquire_lcsc_direct(mock_cb, mock_fec, mock_lcsc, tmp_path):
    mock_lcsc.return_value.get_part.return_value = PartCandidate(mpn="RES", manufacturer="UNI-ROYAL", package_code="0603", package_pin_count=2, provider="lcsc", provider_part_id="C25804")
    
    mock_fec.return_value = MagicMock()
    mock_res = MagicMock()
    mock_res.symbol_path = None
    mock_res.footprint_path = None
    mock_cb.return_value = mock_res
    
    entry = acquire_component("C25804", tmp_path, force=True)
    
    mock_fec.assert_called_once_with("C25804")
    assert entry.lcsc_code == "C25804"

@patch("src.library.acquire.find_part_by_mpn")
def test_acquire_mpn_not_found(mock_find, tmp_path):
    mock_find.return_value = []
    
    entry = acquire_component("FAKEMP123", tmp_path, force=True)
    
    assert any("No candidates found" in w for w in entry.warnings)

