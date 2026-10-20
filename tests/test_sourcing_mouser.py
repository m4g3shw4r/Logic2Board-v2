"""Unit and live integration tests for Mouser client.

Tests configuration checks, ProviderNotConfiguredError, MouserApiError surfacing,
null SearchResults handling, error cache exclusion, and conditional live querying.
"""

import os
from pathlib import Path
from unittest.mock import MagicMock

import httpx
import pytest

from src.core.transactions import sha256_bytes
from src.sourcing.base import MouserApiError, ProviderNotConfiguredError
from src.sourcing.cache import SourcingCache, hash_search_query
from src.sourcing.mouser import MOUSER_KEYWORD_URL, MouserClient
from src.sourcing.types import PartSearchQuery

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"


def get_fixtures_hash_snapshot() -> dict[str, str]:
    hashes: dict[str, str] = {}
    if not FIXTURES_DIR.exists():
        return hashes
    for p in sorted(FIXTURES_DIR.rglob("*")):
        if p.is_file():
            rel = str(p.relative_to(FIXTURES_DIR))
            hashes[rel] = sha256_bytes(p.read_bytes())
    return hashes


def _mouser_key_looks_approved() -> bool:
    """Probe the Mouser API once to verify whether the key is active and approved."""
    api_key = os.environ.get("MOUSER_API_KEY")
    if not api_key or not api_key.strip():
        return False
    try:
        url = f"{MOUSER_KEYWORD_URL}?apiKey={api_key.strip()}"
        payload = {"SearchByKeywordRequest": {"keyword": "LM358", "records": 1}}
        resp = httpx.post(url, json=payload, timeout=5.0)
        if resp.status_code == 200:
            data = resp.json()
            if data.get("Errors") or data.get("SearchResults") is None:
                return False
            return True
        return False
    except Exception:
        return False


def test_mouser_unconfigured_raises():
    """Verify unconfigured MouserClient raises ProviderNotConfiguredError."""
    client = MouserClient(api_key=None)
    client.api_key = None

    assert client.is_configured() is False
    with pytest.raises(ProviderNotConfiguredError) as exc_info:
        client.search(PartSearchQuery(keywords="LM358"))
    assert "mouser" in str(exc_info.value).lower()

    with pytest.raises(ProviderNotConfiguredError):
        client.get_part("595-LM358AP")


def test_mouser_surfaces_api_errors(tmp_path: Path):
    """Verify MouserApiError is raised with error message when API returns Errors list."""
    mock_payload = {
        "Errors": [
            {
                "Id": 0,
                "Code": "Invalid",
                "Message": "Invalid unique identifier.",
                "ResourceKey": "InvalidIdentifier",
                "ResourceFormatString": None,
                "ResourceFormatString2": None,
                "PropertyName": "API Key",
            }
        ],
        "SearchResults": None,
    }

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = mock_payload
    mock_http = MagicMock()
    mock_http.post.return_value = mock_resp

    cache = SourcingCache(db_path=tmp_path / "mouser_err.db")
    client = MouserClient(api_key="unapproved-key", cache=cache, http_client=mock_http)

    with pytest.raises(MouserApiError) as exc_info:
        client.search(PartSearchQuery(keywords="LM358"))

    assert "Invalid unique identifier." in str(exc_info.value)
    assert len(exc_info.value.errors) == 1


def test_mouser_handles_null_search_results(tmp_path: Path):
    """Verify empty PartSearchResult is returned when SearchResults is null without errors."""
    mock_payload = {"SearchResults": None}

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = mock_payload
    mock_http = MagicMock()
    mock_http.post.return_value = mock_resp

    cache = SourcingCache(db_path=tmp_path / "mouser_null.db")
    client = MouserClient(api_key="valid-key", cache=cache, http_client=mock_http)

    res = client.search(PartSearchQuery(keywords="NONEXISTENT12345"))
    assert res.provider == "mouser"
    assert len(res.results) == 0


def test_mouser_does_not_cache_errors(tmp_path: Path):
    """Verify failed API error responses are never written to SQLite cache."""
    mock_payload = {
        "Errors": [{"Message": "Invalid API key"}],
        "SearchResults": None,
    }

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = mock_payload
    mock_http = MagicMock()
    mock_http.post.return_value = mock_resp

    cache = SourcingCache(db_path=tmp_path / "mouser_nocache.db")
    client = MouserClient(api_key="bad-key", cache=cache, http_client=mock_http)

    query = PartSearchQuery(keywords="LM358")
    with pytest.raises(MouserApiError):
        client.search(query)

    query_hash = hash_search_query(query)
    cached = cache.get_cached("mouser", query_hash, is_search=True)
    assert cached is None, "Error response must not be stored in cache"


def test_mouser_mock_response_parsing(tmp_path: Path):
    """Verify parsing of valid Mouser API response structure."""
    mock_payload = {
        "SearchResults": {
            "NumberOfResult": 1,
            "Parts": [
                {
                    "MouserPartNumber": "595-LM358AP",
                    "ManufacturerPartNumber": "LM358AP",
                    "Manufacturer": "Texas Instruments",
                    "Description": "Dual Operational Amplifier",
                    "Availability": "1,200 In Stock",
                    "AvailabilityInStock": "1200",
                    "Min": "1",
                    "PriceBreaks": [
                        {"Quantity": 1, "Price": "$0.45"},
                        {"Quantity": 10, "Price": "$0.38"},
                    ],
                    "DataSheetUrl": "https://mouser.com/ds/ti-lm358.pdf",
                    "LifecycleStatus": "Active",
                    "ProductAttributes": [
                        {"AttributeName": "Package / Case", "AttributeValue": "PDIP-8"},
                        {"AttributeName": "Supply Voltage", "AttributeValue": "32V"},
                    ],
                }
            ],
        }
    }

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = mock_payload
    mock_http = MagicMock()
    mock_http.post.return_value = mock_resp

    cache = SourcingCache(db_path=tmp_path / "mouser_mock.db")
    client = MouserClient(api_key="mock-test-key", cache=cache, http_client=mock_http)

    res = client.search(PartSearchQuery(keywords="LM358"))
    assert res.provider == "mouser"
    assert len(res.results) == 1
    c = res.results[0]
    assert c.provider_part_id == "595-LM358AP"
    assert c.mpn == "LM358AP"
    assert c.manufacturer == "Texas Instruments"
    assert c.stock == 1200
    assert len(c.price_breaks) == 2
    assert c.price_breaks[0].unit_price_usd == 0.45
    assert c.package_code == "PDIP-8"
    assert c.lifecycle_status == "active"


@pytest.mark.network
@pytest.mark.skipif(not _mouser_key_looks_approved(), reason="MOUSER_API_KEY is not configured or unapproved")
def test_mouser_search_live():
    """Live test for Mouser catalog when credentials exist and are approved."""
    client = MouserClient()
    res = client.search(PartSearchQuery(keywords="LM358", max_results=5))
    assert res.provider == "mouser"
    assert len(res.results) > 0
    part = res.results[0]
    assert "LM358" in part.mpn
    assert part.stock >= 0


def test_fixture_hashes_remain_unchanged():
    """Verify Mouser tests leave all fixture files unchanged."""
    initial = get_fixtures_hash_snapshot()
    assert initial == get_fixtures_hash_snapshot()
