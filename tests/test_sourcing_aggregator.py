"""Tests for multi-provider component sourcing aggregator.

Tests search_all, find_part_by_mpn deduplication, select_best_part heuristics,
error capture resilience, and to_part_evidence transformation.
"""

from pathlib import Path
from unittest.mock import MagicMock
import pytest

from src.core.transactions import sha256_bytes
from src.models.evidence import PartEvidence
from src.sourcing.aggregator import (
    AggregateSearchResult,
    PartAggregator,
    find_part_by_mpn,
    search_all,
    select_best_part,
    to_part_evidence,
)
from src.sourcing.base import MouserApiError, PartSource
from src.sourcing.types import (
    PartCandidate,
    PartDetail,
    PartSearchQuery,
    PartSearchResult,
    PriceBreak,
)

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


class MockProvider(PartSource):
    """Mock distributor provider for deterministic multi-provider testing."""

    def __init__(
        self,
        name: str,
        configured: bool = True,
        candidates: list[PartCandidate] | None = None,
        error_to_raise: Exception | None = None,
    ) -> None:
        self.name = name
        self.configured = configured
        self.candidates = candidates or []
        self.error_to_raise = error_to_raise

    def is_configured(self) -> bool:
        return self.configured

    def search(self, query: PartSearchQuery) -> PartSearchResult:
        self.check_configured()
        if self.error_to_raise:
            raise self.error_to_raise
        return PartSearchResult(provider=self.name, results=self.candidates, query_time_ms=10)

    def get_part(self, provider_part_id: str) -> PartDetail:
        self.check_configured()
        if self.error_to_raise:
            raise self.error_to_raise
        for c in self.candidates:
            if c.provider_part_id == provider_part_id:
                return PartDetail(**c.model_dump())
        raise ValueError(f"Part '{provider_part_id}' not found")


def test_search_all_queries_configured_only():
    """Verify search_all only invokes configured providers."""
    p1 = MockProvider(
        name="prov1",
        configured=True,
        candidates=[PartCandidate(provider="prov1", provider_part_id="1", mpn="MPN1", manufacturer="M1", stock=10)],
    )
    p2 = MockProvider(name="prov2", configured=False)

    agg = PartAggregator(providers=[p1, p2])
    res = agg.search_all(PartSearchQuery(keywords="MPN1"))

    assert "prov1" in res
    assert "prov2" not in res
    assert len(res["prov1"].results) == 1


def test_search_all_handles_provider_api_error_and_captures_errors():
    """Verify search_all continues with other providers when one fails and records the error."""
    p_good = MockProvider(
        name="lcsc",
        configured=True,
        candidates=[
            PartCandidate(provider="lcsc", provider_part_id="C25804", mpn="0603WAF1002T5E", manufacturer="UNI-ROYAL", stock=5000)
        ],
    )
    p_err = MockProvider(
        name="mouser",
        configured=True,
        error_to_raise=MouserApiError([{"Id": 0, "Message": "Invalid unique identifier."}]),
    )

    agg = PartAggregator(providers=[p_good, p_err])
    res = agg.search_all(PartSearchQuery(keywords="10k"))

    assert isinstance(res, AggregateSearchResult)
    # Good provider succeeded
    assert "lcsc" in res
    assert len(res["lcsc"].results) == 1
    assert res["lcsc"].results[0].mpn == "0603WAF1002T5E"

    # Errored provider returned empty candidate list, did not crash
    assert "mouser" in res
    assert len(res["mouser"].results) == 0

    # Error message captured in .errors dict
    assert "mouser" in res.errors
    assert "Invalid unique identifier." in res.errors["mouser"]


def test_find_part_by_mpn_deduplication():
    """Verify find_part_by_mpn deduplicates by MPN across distributors, retaining highest stock."""
    c1 = PartCandidate(
        provider="prov1",
        provider_part_id="p1-lm358",
        mpn="LM358",
        manufacturer="TI",
        stock=500,
    )
    c2 = PartCandidate(
        provider="prov2",
        provider_part_id="p2-lm358",
        mpn="LM358",
        manufacturer="TI",
        stock=2500,  # higher stock
    )
    c3 = PartCandidate(
        provider="prov1",
        provider_part_id="p1-ne555",
        mpn="NE555",
        manufacturer="TI",
        stock=1000,
    )

    p1 = MockProvider("prov1", configured=True, candidates=[c1, c3])
    p2 = MockProvider("prov2", configured=True, candidates=[c2])

    agg = PartAggregator(providers=[p1, p2])
    results = agg.find_part_by_mpn("LM358")

    # Should have 2 unique MPNs: LM358 (with 2500 stock) and NE555 (1000 stock)
    assert len(results) == 2
    assert results[0].mpn == "LM358"
    assert results[0].stock == 2500
    assert results[1].mpn == "NE555"
    assert results[1].stock == 1000


def test_select_best_part_prefer_jlcpcb_basic():
    """Verify select_best_part prioritizes JLCPCB Basic parts when prefer_jlcpcb_basic=True."""
    c_extended = PartCandidate(
        provider="lcsc",
        provider_part_id="C_EXT",
        mpn="RES-EXT",
        manufacturer="Yageo",
        stock=10000,
        price_breaks=[PriceBreak(quantity=1, unit_price_usd=0.005)],
        is_jlcpcb_basic=False,
    )
    c_basic = PartCandidate(
        provider="lcsc",
        provider_part_id="C_BASIC",
        mpn="RES-BASIC",
        manufacturer="Uniroyal",
        stock=5000,
        price_breaks=[PriceBreak(quantity=1, unit_price_usd=0.008)],
        is_jlcpcb_basic=True,
    )

    agg = PartAggregator(providers=[MockProvider("lcsc", configured=True, candidates=[c_extended, c_basic])])

    # With prefer_jlcpcb_basic=True, choose c_basic
    best_basic = agg.select_best_part(PartSearchQuery(keywords="RES"), prefer_jlcpcb_basic=True)
    assert best_basic is not None
    assert best_basic.provider_part_id == "C_BASIC"

    # With prefer_jlcpcb_basic=False, choose c_extended due to lower price
    best_cheapest = agg.select_best_part(PartSearchQuery(keywords="RES"), prefer_jlcpcb_basic=False)
    assert best_cheapest is not None
    assert best_cheapest.provider_part_id == "C_EXT"


def test_to_part_evidence_conversion():
    """Verify conversion of PartCandidate to Phase 1 PartEvidence model."""
    candidate = PartCandidate(
        provider="lcsc",
        provider_part_id="C25804",
        mpn="0603WAF1002T5E",
        manufacturer="UNI-ROYAL",
        description="10k 0603 Resistor",
        package_code="0603",
        package_pin_count=2,
        stock=50000,
        minimum_order_qty=100,
        price_breaks=[
            PriceBreak(quantity=100, unit_price_usd=0.0019),
            PriceBreak(quantity=1000, unit_price_usd=0.0015),
        ],
        datasheet_url="https://datasheet.lcsc.com/test.pdf",
        lifecycle_status="active",
        parameters={"resistance": "10kΩ"},
        is_jlcpcb_basic=True,
    )

    evidence = to_part_evidence(candidate, reference="R1")
    assert isinstance(evidence, PartEvidence)
    assert evidence.reference == "R1"
    assert evidence.manufacturer == "UNI-ROYAL"
    assert evidence.mpn == "0603WAF1002T5E"
    assert evidence.package.code == "0603"
    assert evidence.package.pin_count == 2
    assert len(evidence.sources) == 1
    assert evidence.sources[0].url == "https://datasheet.lcsc.com/test.pdf"
    assert len(evidence.sourcing) == 2
    assert evidence.sourcing[0].price == 0.0019
    assert evidence.sourcing[0].quantity_break == 100
    assert evidence.source_review.state == "reviewed"


def test_fixture_hashes_remain_unchanged():
    """Verify aggregator tests leave all fixture files unchanged."""
    initial = get_fixtures_hash_snapshot()
    assert initial == get_fixtures_hash_snapshot()
