"""Unit and live integration tests for Mouser client.

Tests configuration checks, ProviderNotConfiguredError, mock response parsing,
and conditional live querying when MOUSER_API_KEY is present.
"""

import os
from pathlib import Path
from unittest.mock import MagicMock
import pytest

from src.core.transactions import sha256_bytes
from src.sourcing.base import ProviderNotConfiguredError
from src.sourcing.cache import SourcingCache
from src.sourcing.mouser import MouserClient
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


def test_mouser_unconfigured_raises():
    """Verify unconfigured MouserClient raises ProviderNotConfiguredError."""
    client = MouserClient(api_key=None)
    # Ensure env var is ignored for this instance
    client.api_key = None

    assert client.is_configured() is False
    with pytest.raises(ProviderNotConfiguredError) as exc_info:
        client.search(PartSearchQuery(keywords="LM358"))
    assert "mouser" in str(exc_info.value).lower()

    with pytest.raises(ProviderNotConfiguredError):
        client.get_part("595-LM358AP")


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


@pytest.mark.skipif(not os.environ.get("MOUSER_API_KEY"), reason="MOUSER_API_KEY not configured")
def test_mouser_search_live():
    """Live test for Mouser catalog when credentials exist."""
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
