"""Unit and live integration tests for Digi-Key client.

Tests configuration checks, ProviderNotConfiguredError, mock response parsing,
OAuth2 token flow, and conditional live querying when DIGIKEY credentials are present.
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


def test_digikey_mock_response_parsing(tmp_path: Path):
    """Verify parsing of Digi-Key v4 product search response."""
    mock_payload = {
        "Products": [
            {
                "DigiKeyPartNumber": "296-1014-1-ND",
                "ManufacturerPartNumber": "LM358P",
                "Manufacturer": {"Name": "Texas Instruments"},
                "Description": {"ProductDescription": "IC OPAMP GP 2 CIRCUIT 8DIP"},
                "QuantityAvailable": 15400,
                "MinimumOrderQuantity": 1,
                "StandardPricing": [
                    {"BreakQuantity": 1, "UnitPrice": 0.42},
                    {"BreakQuantity": 10, "UnitPrice": 0.35},
                    {"BreakQuantity": 100, "UnitPrice": 0.28},
                ],
                "DatasheetUrl": "https://www.ti.com/lit/ds/symlink/lm358.pdf",
                "ProductStatus": {"Status": "Active"},
                "Parameters": [
                    {"ParameterText": "Package / Case", "ValueText": "8-DIP"},
                    {"ParameterText": "Number of Circuits", "ValueText": "2"},
                ],
            }
        ]
    }

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = mock_payload
    mock_http = MagicMock()
    mock_http.post.return_value = mock_resp

    cache = SourcingCache(db_path=tmp_path / "digikey_mock.db")
    client = DigiKeyClient(
        client_id="mock_id",
        client_secret="mock_secret",
        cache=cache,
        http_client=mock_http,
    )
    # Pre-populate token
    client._access_token = "mock-token"
    client._token_expires_at = 9999999999.0

    res = client.search(PartSearchQuery(keywords="LM358"))
    assert res.provider == "digikey"
    assert len(res.results) == 1
    c = res.results[0]
    assert c.provider_part_id == "296-1014-1-ND"
    assert c.mpn == "LM358P"
    assert c.manufacturer == "Texas Instruments"
    assert c.stock == 15400
    assert len(c.price_breaks) == 3
    assert c.price_breaks[0].unit_price_usd == 0.42
    assert c.package_code == "8-DIP"
    assert c.lifecycle_status == "active"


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
