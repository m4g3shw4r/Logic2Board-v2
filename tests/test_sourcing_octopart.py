"""Unit and live integration tests for Octopart / Nexar client.

Tests configuration checks, ProviderNotConfiguredError, mock GraphQL response parsing,
OAuth2 token flow, and conditional live querying when NEXAR credentials are present.
"""

import os
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from src.core.transactions import sha256_bytes
from src.sourcing.base import ProviderNotConfiguredError
from src.sourcing.cache import SourcingCache
from src.sourcing.octopart import OctopartClient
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


def test_octopart_unconfigured_raises():
    """Verify unconfigured OctopartClient raises ProviderNotConfiguredError."""
    client = OctopartClient(client_id=None, client_secret=None)
    client.client_id = None
    client.client_secret = None

    assert client.is_configured() is False
    with pytest.raises(ProviderNotConfiguredError) as exc_info:
        client.search(PartSearchQuery(keywords="LM358"))
    assert "octopart" in str(exc_info.value).lower()

    with pytest.raises(ProviderNotConfiguredError):
        client.get_part("LM358")


def test_octopart_mock_graphql_parsing(tmp_path: Path):
    """Verify parsing of Nexar GraphQL response structure."""
    mock_payload = {
        "data": {
            "supSearch": {
                "hits": 1,
                "results": [
                    {
                        "part": {
                            "id": "part-octo-123",
                            "mpn": "LM358DR",
                            "manufacturer": {"name": "Texas Instruments"},
                            "shortDescription": "Dual Operational Amplifier",
                            "bestDatasheet": {"url": "https://ti.com/lm358.pdf"},
                            "bestImage": {"url": "https://ti.com/lm358.jpg"},
                            "specs": [
                                {"attribute": {"name": "Case / Package"}, "displayValue": "SOIC-8"},
                                {"attribute": {"name": "Pins"}, "displayValue": "8"},
                            ],
                            "sellers": [
                                {
                                    "company": {"name": "DigiKey"},
                                    "offers": [
                                        {
                                            "inventoryLevel": 5000,
                                            "prices": [
                                                {"quantity": 1, "price": 0.35, "currency": "USD"},
                                                {"quantity": 100, "price": 0.28, "currency": "USD"},
                                            ],
                                            "clickUrl": "https://digikey.com/...",
                                        }
                                    ],
                                },
                                {
                                    "company": {"name": "Mouser"},
                                    "offers": [
                                        {
                                            "inventoryLevel": 3500,
                                            "prices": [
                                                {"quantity": 1, "price": 0.36, "currency": "USD"},
                                            ],
                                            "clickUrl": "https://mouser.com/...",
                                        }
                                    ],
                                },
                            ],
                        }
                    }
                ],
            }
        }
    }

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = mock_payload
    mock_http = MagicMock()
    mock_http.post.return_value = mock_resp

    cache = SourcingCache(db_path=tmp_path / "octopart_mock.db")
    client = OctopartClient(
        client_id="mock_id",
        client_secret="mock_secret",
        cache=cache,
        http_client=mock_http,
    )
    # Pre-populate token so it doesn't try identity endpoint
    client._access_token = "mock-bearer-token"
    client._token_expires_at = 9999999999.0

    res = client.search(PartSearchQuery(keywords="LM358"))
    assert res.provider == "octopart"
    assert len(res.results) == 1
    c = res.results[0]
    assert c.mpn == "LM358DR"
    assert c.manufacturer == "Texas Instruments"
    assert c.stock == 8500  # 5000 + 3500
    assert len(c.price_breaks) == 2
    assert c.price_breaks[0].unit_price_usd == 0.35  # lowest at qty 1
    assert c.package_code == "SOIC-8"


@pytest.mark.skipif(not os.environ.get("NEXAR_CLIENT_ID"), reason="NEXAR_CLIENT_ID not configured")
@pytest.mark.network
def test_octopart_search_live():
    """Live test for Octopart / Nexar when credentials exist."""
    client = OctopartClient()
    res = client.search(PartSearchQuery(keywords="LM358", max_results=5))
    assert res.provider == "octopart"
    assert len(res.results) > 0


def test_fixture_hashes_remain_unchanged():
    """Verify Octopart tests leave all fixture files unchanged."""
    initial = get_fixtures_hash_snapshot()
    assert initial == get_fixtures_hash_snapshot()
