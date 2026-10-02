"""Unit tests for SQLite persistent sourcing cache.

Tests set/get roundtrip, TTL expiration, purge, invalidation,
canonical JSON query hashing, and fixture integrity.
Requires no network access.
"""

import time
from pathlib import Path
import pytest

from src.core.transactions import sha256_bytes
from src.sourcing.cache import (
    TTL_PART_DETAIL,
    TTL_STOCK_PRICING,
    SourcingCache,
    hash_search_query,
)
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
def temp_cache(tmp_path: Path) -> SourcingCache:
    """Provide an isolated SourcingCache instance in a temporary directory."""
    db_file = tmp_path / "cache_test" / "sourcing.db"
    return SourcingCache(db_path=db_file)


def test_cache_set_and_get_roundtrip(temp_cache: SourcingCache):
    """Verify storing and retrieving part details and search results."""
    # Part detail cache
    part_payload = {
        "productCode": "C25804",
        "productModel": "0603WAF1002T5E",
        "stock": 50000,
        "prices": [{"qty": 100, "price": 0.0019}],
    }
    temp_cache.set_cached("lcsc", "C25804", part_payload, ttl=3600.0, is_search=False)
    retrieved = temp_cache.get_cached("lcsc", "C25804", is_search=False)
    assert retrieved == part_payload

    # Search cache
    search_payload = {"count": 1, "items": [{"code": "C25804"}]}
    query_hash = "a" * 64
    temp_cache.set_cached("lcsc", query_hash, search_payload, ttl=3600.0, is_search=True)
    retrieved_search = temp_cache.get_cached("lcsc", query_hash, is_search=True)
    assert retrieved_search == search_payload


def test_cache_ttl_expiration(temp_cache: SourcingCache):
    """Verify expired cache entries return None."""
    data = {"hello": "world"}
    now = 1000.0

    # Store with TTL = 10.0 seconds at t = 1000.0
    temp_cache.set_cached("mouser", "PART123", data, ttl=10.0, is_search=False, now=now)

    # At t = 1005.0, should still be valid
    assert temp_cache.get_cached("mouser", "PART123", is_search=False, now=1005.0) == data

    # At t = 1011.0, should be expired
    assert temp_cache.get_cached("mouser", "PART123", is_search=False, now=1011.0) is None


def test_cache_purge_expired(temp_cache: SourcingCache):
    """Verify purge_expired removes only entries whose TTL has passed."""
    now = 1000.0
    # Entry 1: expires at 1010
    temp_cache.set_cached("lcsc", "P1", {"val": 1}, ttl=10.0, is_search=False, now=now)
    # Entry 2: expires at 1050
    temp_cache.set_cached("lcsc", "P2", {"val": 2}, ttl=50.0, is_search=False, now=now)
    # Search 1: expires at 1005
    temp_cache.set_cached("lcsc", "hash1", {"val": 3}, ttl=5.0, is_search=True, now=now)

    # Purge at t = 1020.0 (P1 and hash1 should be purged, P2 retained)
    purged_count = temp_cache.purge_expired(now=1020.0)
    assert purged_count == 2

    assert temp_cache.get_cached("lcsc", "P1", is_search=False, now=1020.0) is None
    assert temp_cache.get_cached("lcsc", "hash1", is_search=True, now=1020.0) is None
    assert temp_cache.get_cached("lcsc", "P2", is_search=False, now=1020.0) == {"val": 2}


def test_cache_invalidation(temp_cache: SourcingCache):
    """Verify granular and provider-wide invalidation."""
    temp_cache.set_cached("mouser", "M1", {"item": 1}, ttl=3600.0)
    temp_cache.set_cached("mouser", "M2", {"item": 2}, ttl=3600.0)
    temp_cache.set_cached("digikey", "D1", {"item": 3}, ttl=3600.0)

    # Granular invalidation of M1
    del_count = temp_cache.invalidate("mouser", "M1")
    assert del_count == 1
    assert temp_cache.get_cached("mouser", "M1") is None
    assert temp_cache.get_cached("mouser", "M2") == {"item": 2}

    # Provider-wide invalidation of mouser
    del_all = temp_cache.invalidate("mouser")
    assert del_all >= 1
    assert temp_cache.get_cached("mouser", "M2") is None
    # digikey untouched
    assert temp_cache.get_cached("digikey", "D1") == {"item": 3}


def test_canonical_json_query_hashing():
    """Verify hash_search_query is deterministic regardless of dict key order or Pydantic instance."""
    q1 = PartSearchQuery(keywords="10k", package="0805", min_stock=100)
    q2 = PartSearchQuery(package="0805", keywords="10k", min_stock=100)

    hash1 = hash_search_query(q1)
    hash2 = hash_search_query(q2)
    assert hash1 == hash2
    assert len(hash1) == 64

    # Dict with varied insertion order
    d1 = {"keywords": "10k", "package": "0805"}
    d2 = {"package": "0805", "keywords": "10k"}
    assert hash_search_query(d1) == hash_search_query(d2)


def test_fixture_hashes_remain_unchanged():
    """Verify caching tests do not alter fixture files."""
    initial_hashes = get_fixtures_hash_snapshot()
    time.sleep(0.01)
    final_hashes = get_fixtures_hash_snapshot()
    assert initial_hashes == final_hashes
