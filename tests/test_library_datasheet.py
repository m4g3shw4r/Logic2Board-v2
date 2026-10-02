import pytest
from pathlib import Path
from unittest.mock import patch, MagicMock
from src.library.datasheet import acquire_datasheet

@patch("src.library.datasheet.httpx.Client")
@patch("src.library.datasheet.LcscClient")
def test_acquire_datasheet_success(mock_lcsc, mock_httpx, tmp_path):
    mock_lcsc.return_value.get_part.return_value = MagicMock(datasheet_url="http://example.com/sheet.pdf")
    
    mock_resp = MagicMock()
    mock_resp.content = b"%PDF-1.4 mock content"
    mock_client = MagicMock()
    mock_client.get.return_value = mock_resp
    mock_client.__enter__.return_value = mock_client
    mock_httpx.return_value = mock_client
    
    path = acquire_datasheet("TEST/MPN:1", tmp_path, lcsc_code="C123")
    
    assert path is not None
    assert path.name == "TEST_MPN_1.pdf"
    assert path.exists()

@patch("src.library.datasheet.LcscClient")
def test_acquire_datasheet_404(mock_lcsc, tmp_path):
    mock_lcsc.return_value.get_part.return_value = None
    with patch("src.library.datasheet.find_part_by_mpn", return_value=[]):
        path = acquire_datasheet("NO_URL", tmp_path)
        assert path is None

@patch("src.library.datasheet.httpx.Client")
@patch("src.library.datasheet.LcscClient")
def test_acquire_datasheet_not_pdf(mock_lcsc, mock_httpx, tmp_path):
    mock_lcsc.return_value.get_part.return_value = MagicMock(datasheet_url="http://example.com/bad.pdf")
    
    mock_resp = MagicMock()
    mock_resp.content = b"<html>Not a pdf</html>"
    mock_client = MagicMock()
    mock_client.get.return_value = mock_resp
    mock_client.__enter__.return_value = mock_client
    mock_httpx.return_value = mock_client
    
    path = acquire_datasheet("BAD_PDF", tmp_path, lcsc_code="C456")
    assert path is None
