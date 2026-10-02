"""Unit tests for sourcing data models (Pydantic v2).

Tests validation, default factories, serialization round-trips, and constraints.
Requires no network access.
"""

import json
import pytest
from pydantic import ValidationError

from src.sourcing.types import (
    EasyedaComponent,
    PartAttribute,
    PartCandidate,
    PartDetail,
    PartSearchQuery,
    PartSearchResult,
    PriceBreak,
)


def test_price_break_validation():
    """Verify PriceBreak field validation and constraints."""
    pb = PriceBreak(quantity=10, unit_price_usd=0.15)
    assert pb.quantity == 10
    assert pb.unit_price_usd == 0.15

    # Quantity must be >= 1
    with pytest.raises(ValidationError):
        PriceBreak(quantity=0, unit_price_usd=0.10)

    # Unit price must be >= 0.0
    with pytest.raises(ValidationError):
        PriceBreak(quantity=1, unit_price_usd=-0.05)


def test_part_attribute_validation():
    """Verify PartAttribute model with and without measurement units."""
    attr1 = PartAttribute(name="Resistance", value="10k", unit="Ω")
    assert attr1.name == "Resistance"
    assert attr1.value == "10k"
    assert attr1.unit == "Ω"

    attr2 = PartAttribute(name="RoHS", value="Yes")
    assert attr2.unit is None


def test_part_search_query_defaults():
    """Verify PartSearchQuery default parameters and constraints."""
    q = PartSearchQuery(keywords="10k 0805")
    assert q.keywords == "10k 0805"
    assert q.category is None
    assert q.package is None
    assert q.min_stock == 0
    assert q.max_results == 20
    assert q.parameters == {}

    # Invalid max_results
    with pytest.raises(ValidationError):
        PartSearchQuery(keywords="test", max_results=0)


def test_part_candidate_serialization_roundtrip():
    """Verify PartCandidate model dump and JSON rehydration."""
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
        parameters={"resistance": "10kΩ", "tolerance": "±1%"},
        is_jlcpcb_basic=True,
    )

    dumped = candidate.model_dump()
    json_str = candidate.model_dump_json()

    rehydrated = PartCandidate.model_validate_json(json_str)
    assert rehydrated.provider == "lcsc"
    assert rehydrated.provider_part_id == "C25804"
    assert rehydrated.mpn == "0603WAF1002T5E"
    assert rehydrated.stock == 50000
    assert len(rehydrated.price_breaks) == 2
    assert rehydrated.price_breaks[0].quantity == 100
    assert rehydrated.price_breaks[0].unit_price_usd == 0.0019
    assert rehydrated.is_jlcpcb_basic is True


def test_part_detail_inheritance():
    """Verify PartDetail properly extends PartCandidate with attributes, image, and compliance."""
    detail = PartDetail(
        provider="mouser",
        provider_part_id="595-LM358AP",
        mpn="LM358AP",
        manufacturer="Texas Instruments",
        description="Dual Operational Amplifier",
        package_code="DIP-8",
        package_pin_count=8,
        stock=1200,
        minimum_order_qty=1,
        price_breaks=[PriceBreak(quantity=1, unit_price_usd=0.45)],
        attributes=[
            PartAttribute(name="Channels", value="2"),
            PartAttribute(name="Supply Voltage", value="32V", unit="V"),
        ],
        image_url="https://mouser.com/images/ti.jpg",
        compliance=["RoHS", "REACH"],
    )

    assert isinstance(detail, PartCandidate)
    assert len(detail.attributes) == 2
    assert detail.image_url == "https://mouser.com/images/ti.jpg"
    assert "RoHS" in detail.compliance
    assert detail.package_pin_count == 8


def test_part_search_result_envelope():
    """Verify PartSearchResult wrapper."""
    candidate = PartCandidate(
        provider="lcsc",
        provider_part_id="C1000",
        mpn="TEST-MPN",
        manufacturer="TestMfr",
        stock=10,
    )
    res = PartSearchResult(
        provider="lcsc",
        results=[candidate],
        query_time_ms=145,
    )
    assert res.provider == "lcsc"
    assert len(res.results) == 1
    assert res.query_time_ms == 145


def test_easyeda_component_validation():
    """Verify EasyedaComponent JSON fields and serialization."""
    comp = EasyedaComponent(
        lcsc_code="C25804",
        symbol_json={"head": {"c_para": {"pre": "R?"}}},
        footprint_json={"head": {"c_para": {"package": "0603"}}},
        model_3d_url="https://easyeda.com/models/r0603.step",
    )
    assert comp.lcsc_code == "C25804"
    assert comp.symbol_json["head"]["c_para"]["pre"] == "R?"
    assert comp.footprint_json["head"]["c_para"]["package"] == "0603"
    assert comp.model_3d_url == "https://easyeda.com/models/r0603.step"
