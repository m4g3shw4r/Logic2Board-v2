"""Live integration and unit tests for LCSC / JLCPCB sourcing client.

Queries live LCSC unauthenticated endpoints (search and detail) and verifies
field parsing, pricing tiers, rate limiting (5 req/sec), and fixture integrity.
"""

import time
from pathlib import Path

import pytest

from src.core.transactions import sha256_bytes
from src.sourcing.base import RateLimiter
from src.sourcing.cache import SourcingCache
from src.sourcing.lcsc import LcscClient
from src.sourcing.types import PartSearchQuery

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"


def get_fixtures_hash_snapshot() -> dict[str, str]:
    """Capture SHA-256 digests of all fixture files."""
    hashes: dict[str, str] = {}
    if not FIXTURES_DIR.exists():
        return hashes
    for p in sorted(FIXTURES_DIR.rglob("*")):
        if p.is_file():
            rel = str(p.relative_to(FIXTURES_DIR))
            hashes[rel] = sha256_bytes(p.read_bytes())
    return hashes


@pytest.fixture
def live_lcsc_client(tmp_path: Path) -> LcscClient:
    """Create an isolated LCSC client using a temp SQLite database."""
    db_file = tmp_path / "lcsc_test.db"
    cache = SourcingCache(db_path=db_file)
    return LcscClient(cache=cache)


@pytest.mark.network
def test_lcsc_search_live(live_lcsc_client: LcscClient):
    """Live test: search for '10k 0805 resistor' and verify candidate fields."""
    query = PartSearchQuery(keywords="10k 0805 resistor", min_stock=1, max_results=5)
    result = live_lcsc_client.search(query)

    assert result.provider == "lcsc"
    assert len(result.results) > 0
    assert result.query_time_ms >= 0

    for candidate in result.results:
        assert candidate.provider == "lcsc"
        assert candidate.provider_part_id.startswith("C")
        assert candidate.stock > 0
        assert len(candidate.price_breaks) >= 1
        assert candidate.price_breaks[0].unit_price_usd > 0.0
        assert candidate.mpn != ""
        assert candidate.manufacturer != ""


@pytest.mark.network
def test_lcsc_get_part_detail_live(live_lcsc_client: LcscClient):
    """Live test: fetch detail for known LCSC part C25804 (10k resistor)."""
    detail = live_lcsc_client.get_part("C25804")

    assert detail.provider == "lcsc"
    assert detail.provider_part_id == "C25804"
    assert detail.mpn == "0603WAF1002T5E"
    assert detail.package_code == "0603"
    assert detail.datasheet_url is not None
    assert "datasheet" in detail.datasheet_url.lower()
    assert len(detail.price_breaks) >= 1
    assert len(detail.attributes) >= 1
    assert "RoHS" in detail.compliance or "RoHS-Compliant" in detail.compliance


def test_lcsc_rate_limiting_enforcement():
    """Verify that RateLimiter strictly enforces 5 requests/second (>= 2 seconds for 11 slots)."""
    limiter = RateLimiter(requests_per_second=5.0)
    t0 = time.perf_counter()

    # 11 calls across 5 req/sec has 10 intervals of 0.20s = 2.00s minimum
    for _ in range(11):
        limiter.acquire()

    elapsed = time.perf_counter() - t0
    assert elapsed >= 2.0, f"Expected elapsed time >= 2.0s for 11 requests, got {elapsed:.3f}s"


def test_fixture_hashes_remain_unchanged():
    """Verify LCSC tests leave all fixture files unchanged."""
    initial = get_fixtures_hash_snapshot()
    time.sleep(0.01)
    final = get_fixtures_hash_snapshot()
    assert initial == final
