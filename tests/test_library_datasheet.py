from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from src.library.datasheet import acquire_datasheet
from src.sourcing.types import PartCandidate


@pytest.fixture(autouse=True)
def mock_exact_lookup(monkeypatch):
    """Keep downloader tests isolated from catalog providers and existing caches."""
    monkeypatch.setattr("src.library.datasheet.find_part_by_mpn", lambda _: [])


def synthetic_part(mpn, url):
    """Supply explicit synthetic identity metadata for the downloader behavior."""
    return PartCandidate(mpn=mpn, provider="lcsc", provider_part_id="synthetic",
                         manufacturer="Synthetic Maker", package_code="Synthetic Package", datasheet_url=url)


@patch("src.library.datasheet.httpx.Client")
@patch("src.library.datasheet.LcscClient")
def test_acquire_datasheet_success(mock_lcsc, mock_httpx, tmp_path):
    mock_lcsc.return_value.get_part.return_value = synthetic_part("TEST/MPN:1", "http://example.com/sheet.pdf")
    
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
    
    # Check that at least one call to Client had the User-Agent header
    calls = mock_httpx.call_args_list
    has_headers = False
    for c in calls:
        if "headers" in c.kwargs and "User-Agent" in c.kwargs["headers"]:
            has_headers = True
            break
    assert has_headers

@patch("src.library.datasheet.LcscClient")
def test_acquire_datasheet_404(mock_lcsc, tmp_path):
    mock_lcsc.return_value.get_part.return_value = None
    with patch("src.library.datasheet.find_part_by_mpn", return_value=[]):
        path = acquire_datasheet("NO_URL", tmp_path)
        assert path is None

@patch("src.library.datasheet.httpx.Client")
@patch("src.library.datasheet.LcscClient")
def test_acquire_datasheet_not_pdf(mock_lcsc, mock_httpx, tmp_path):
    mock_lcsc.return_value.get_part.return_value = synthetic_part("BAD_PDF", "http://example.com/bad.pdf")
    
    mock_resp = MagicMock()
    mock_resp.content = b"<html>Not a pdf</html>"
    mock_resp.status_code = 200
    mock_resp.headers = {"content-type": "text/html"}
    mock_client = MagicMock()
    mock_client.get.return_value = mock_resp
    mock_client.__enter__.return_value = mock_client
    mock_httpx.return_value = mock_client
    
    with patch("src.library.datasheet.logging.warning") as mock_warn:
        path = acquire_datasheet("BAD_PDF", tmp_path, lcsc_code="C456")
        assert path is None
        mock_warn.assert_called_once()
        assert "Non-PDF response" in mock_warn.call_args[0][0]

@patch("src.library.datasheet.httpx.Client")
@patch("src.library.datasheet.LcscClient")
def test_acquire_datasheet_exception(mock_lcsc, mock_httpx, tmp_path):
    mock_lcsc.return_value.get_part.return_value = synthetic_part("ERROR_PDF", "http://example.com/error.pdf")
    mock_client = MagicMock()
    import httpx
    mock_client.get.side_effect = httpx.TimeoutException("timeout")
    mock_client.__enter__.return_value = mock_client
    mock_httpx.return_value = mock_client
    
    with patch("src.library.datasheet.logging.warning") as mock_warn:
        path = acquire_datasheet("ERROR_PDF", tmp_path, lcsc_code="C789")
        assert path is None
        mock_warn.assert_called_once()
        assert "Datasheet download failed" in mock_warn.call_args[0][0]
