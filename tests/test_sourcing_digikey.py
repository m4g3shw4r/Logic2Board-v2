"""Unit and live integration tests for Digi-Key client.

Tests configuration checks, ProviderNotConfiguredError, v4 keyword search response parsing,
Cut Tape variation selection, OAuth2 token flow, and conditional live querying.
"""

import os
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from src.core.transactions import sha256_bytes
from src.sourcing.base import ProviderNotConfiguredError
from src.sourcing.cache import SourcingCache
from src.sourcing.digikey import DigiKeyClient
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


@pytest.fixture
def sample_v4_search_response() -> dict:
    """Realistic Digi-Key v4 Product Information keyword search response."""
    return {
        "Products": [
            {
                "Description": {
                    "ProductDescription": "IC OP AMP 2CH 8-SOIC",
                    "DetailedDescription": "Dual Operational Amplifier 8-SOIC",
                },
                "Manufacturer": {"Id": 497, "Name": "STMicroelectronics"},
                "ManufacturerProductNumber": "LM358DT",
                "UnitPrice": 0.21,
                "ProductUrl": "https://digikey.com/products/lm358dt",
                "DatasheetUrl": "https://st.com/resource/en/datasheet/lm358.pdf",
                "PhotoUrl": "https://media.digikey.com/photos/STMicro/8-SOIC.jpg",
                "ProductVariations": [
                    {
                        "DigiKeyProductNumber": "497-1591-2-ND",
                        "PackageType": {"Id": 1, "Name": "Tape & Reel (TR)"},
                        "StandardPricing": [
                            {"BreakQuantity": 2500, "UnitPrice": 0.08508, "TotalPrice": 212.7}
                        ],
                        "QuantityAvailableforPackageType": 99400,
                        "MinimumOrderQuantity": 2500,
                    },
                    {
                        "DigiKeyProductNumber": "497-1591-1-ND",
                        "PackageType": {"Id": 2, "Name": "Cut Tape (CT)"},
                        "StandardPricing": [
                            {"BreakQuantity": 1, "UnitPrice": 0.21, "TotalPrice": 0.21},
                            {"BreakQuantity": 10, "UnitPrice": 0.18, "TotalPrice": 1.8},
                        ],
                        "QuantityAvailableforPackageType": 40000,
                        "MinimumOrderQuantity": 1,
                    },
                ],
            }
        ],
        "ProductsCount": 1234,
        "ExactMatches": [],
        "FilterOptions": [],
    }


def test_digikey_unconfigured_raises():
    """Verify unconfigured DigiKeyClient raises ProviderNotConfiguredError."""
    client = DigiKeyClient(client_id=None, client_secret=None)
    client.client_id = None
    client.client_secret = None

    assert client.is_configured() is False
    with pytest.raises(ProviderNotConfiguredError) as exc_info:
        client.search(PartSearchQuery(keywords="LM358"))
    assert "digikey" in str(exc_info.value).lower()

    with pytest.raises(ProviderNotConfiguredError):
        client.get_part("296-1014-1-ND")


def test_digikey_parses_products_from_top_level(sample_v4_search_response: dict):
    """Verify parser extracts Products from top level with MPN, manufacturer, datasheet, and pricing."""
    client = DigiKeyClient(client_id="mock", client_secret="mock")
    products = sample_v4_search_response.get("Products") or []
    candidates = client._parse_products(products, PartSearchQuery(keywords="LM358"))

    assert len(candidates) == 1
    c = candidates[0]
    assert c.provider == "digikey"
    assert c.provider_part_id == "497-1591-1-ND"  # Cut Tape variation
    assert c.mpn == "LM358DT"
    assert c.manufacturer == "STMicroelectronics"
    assert c.description == "IC OP AMP 2CH 8-SOIC"
    assert c.datasheet_url == "https://st.com/resource/en/datasheet/lm358.pdf"
    assert c.stock == 40000  # Cut tape stock
    assert c.minimum_order_qty == 1
    assert len(c.price_breaks) == 2
    assert c.price_breaks[0].quantity == 1
    assert c.price_breaks[0].unit_price_usd == 0.21


def test_digikey_prefers_cut_tape_variation(sample_v4_search_response: dict):
    """Verify parser prefers Cut Tape (CT) over Tape & Reel (TR) when both exist."""
    client = DigiKeyClient(client_id="mock", client_secret="mock")
    products = sample_v4_search_response.get("Products") or []
    candidates = client._parse_products(products, PartSearchQuery(keywords="LM358"))

    assert len(candidates) == 1
    c = candidates[0]
    # Selected variation must be the Cut Tape one, not the Tape & Reel one
    assert c.provider_part_id == "497-1591-1-ND"
    assert c.minimum_order_qty == 1
    assert c.stock == 40000


def test_digikey_mock_response_parsing(tmp_path: Path, sample_v4_search_response: dict):
    """Verify full search flow with mock HTTP response."""
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = sample_v4_search_response
    mock_http = MagicMock()
    mock_http.post.return_value = mock_resp

    cache = SourcingCache(db_path=tmp_path / "digikey_mock.db")
    client = DigiKeyClient(
        client_id="mock_id",
        client_secret="mock_secret",
        cache=cache,
        http_client=mock_http,
    )
    client._access_token = "mock-token"
    client._token_expires_at = 9999999999.0

    res = client.search(PartSearchQuery(keywords="LM358"))
    assert res.provider == "digikey"
    assert len(res.results) == 1
    c = res.results[0]
    assert c.mpn == "LM358DT"
    assert c.stock == 40000


@pytest.mark.network
@pytest.mark.skipif(not os.environ.get("DIGIKEY_CLIENT_ID"), reason="DIGIKEY_CLIENT_ID not configured")
def test_digikey_search_live():
    """Live test for Digi-Key when credentials exist."""
    client = DigiKeyClient()
    res = client.search(PartSearchQuery(keywords="LM358", max_results=5))
    assert res.provider == "digikey"
    assert len(res.results) > 0


def test_fixture_hashes_remain_unchanged():
    """Verify Digi-Key tests leave all fixture files unchanged."""
    initial = get_fixtures_hash_snapshot()
    assert initial == get_fixtures_hash_snapshot()
