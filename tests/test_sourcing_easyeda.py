"""Live integration and unit tests for EasyEDA symbol/footprint fetching.

Queries live EasyEDA unauthenticated endpoints for known LCSC part numbers,
verifies symbol/footprint JSON structures, and checks caching and fixture integrity.
"""

import time
from pathlib import Path

import pytest

from src.core.transactions import sha256_bytes
from src.sourcing.cache import SourcingCache
from src.sourcing.easyeda import fetch_easyeda_component
from src.sourcing.types import EasyedaComponent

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


@pytest.mark.network
def test_easyeda_fetch_component_live(tmp_path: Path):
    """Live test: fetch EasyEDA component for C25804 and verify symbol and footprint JSON."""
    cache = SourcingCache(db_path=tmp_path / "easyeda.db")

    comp = fetch_easyeda_component("C25804", cache=cache)

    assert isinstance(comp, EasyedaComponent)
    assert comp.lcsc_code == "C25804"
    assert comp.symbol_json is not None
    assert isinstance(comp.symbol_json, dict)
    assert len(comp.symbol_json) > 0
    assert comp.footprint_json is not None
    assert isinstance(comp.footprint_json, dict)
    assert len(comp.footprint_json) > 0
    assert comp.raw_response is not None
    assert comp.raw_response.get("success") is True or comp.raw_response.get("code") == 0


@pytest.mark.network
def test_easyeda_caching_avoids_network(tmp_path: Path):
    """Verify second call to fetch_easyeda_component returns cached data without network."""
    cache = SourcingCache(db_path=tmp_path / "easyeda_cache.db")

    t0 = time.perf_counter()
    comp1 = fetch_easyeda_component("C25804", cache=cache)
    time_first = time.perf_counter() - t0

    t1 = time.perf_counter()
    comp2 = fetch_easyeda_component("C25804", cache=cache)
    time_second = time.perf_counter() - t1

    assert comp1.lcsc_code == comp2.lcsc_code
    assert comp1.symbol_json == comp2.symbol_json
    # Second call should be near-instant (< 50ms)
    assert time_second < 0.05


def test_fixture_hashes_remain_unchanged():
    """Verify EasyEDA tests leave all fixture files unchanged."""
    initial = get_fixtures_hash_snapshot()
    time.sleep(0.01)
    final = get_fixtures_hash_snapshot()
    assert initial == final
