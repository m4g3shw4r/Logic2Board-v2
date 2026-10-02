import pytest
from unittest.mock import patch
from src.propose.models import DesignSpec, SpecAmbiguousError, SpecInfeasibleError
from src.propose.engine import select_topology, propose_designs
from src.sourcing.types import PartCandidate, PriceBreak, PartSearchResult

def test_topology_auto_buck():
    spec = DesignSpec(vin_min=5.0, vin_max=5.0, vout=3.3, iout=0.5)
    top, rationale = select_topology(spec)
    assert top == "buck"
    assert "LDO thermal check failed" in rationale

def test_topology_auto_ldo():
    spec = DesignSpec(vin_min=5.0, vin_max=5.0, vout=3.3, iout=0.05)
    top, rationale = select_topology(spec)
    assert top == "ldo"
    assert "under 125C" in rationale

def test_topology_auto_boost():
    spec = DesignSpec(vin_min=3.3, vin_max=3.3, vout=5.0, iout=0.2)
    top, rationale = select_topology(spec)
    assert top == "boost"

def test_topology_ambiguous():
    spec = DesignSpec(vin_min=3.3, vin_max=4.2, vout=4.0, iout=0.1)
    with pytest.raises(SpecAmbiguousError):
        select_topology(spec)

def test_topology_explicit():
    spec = DesignSpec(vin_min=5.0, vin_max=5.0, vout=3.3, iout=0.5, topology="ldo")
    top, rationale = select_topology(spec)
    assert top == "ldo"

def test_empty_sourcing_raises_infeasible():
    spec = DesignSpec(vin_min=5.0, vin_max=5.0, vout=3.3, iout=0.5)
    with patch("src.sourcing.aggregator.PartAggregator.search_all", return_value={"lcsc": PartSearchResult(provider="lcsc", results=[])}):
        with pytest.raises(SpecInfeasibleError):
            propose_designs(spec)

def test_propose_flow_with_mocked_sourcing():
    spec = DesignSpec(vin_min=5.0, vin_max=5.0, vout=3.3, iout=0.5)
    mock_candidates = [
        PartCandidate(
            provider="lcsc",
            provider_part_id="C1",
            mpn="TEST_BUCK_1",
            manufacturer="TI",
            description="Buck converter switching regulator adjustable 3A",
            stock=1000,
            package_code="SOIC-8",
            price_breaks=[PriceBreak(quantity=1, unit_price_usd=0.25)],
            is_jlcpcb_basic=True,
            parameters={"Output Current": "3A", "Operating Voltage": "4.5V~20V", "Topology": "Buck"},
        ),
        PartCandidate(
            provider="lcsc",
            provider_part_id="C2",
            mpn="TEST_BUCK_2",
            manufacturer="TI",
            description="Buck converter switching regulator adjustable 2A",
            stock=500,
            package_code="SOT-23",
            price_breaks=[PriceBreak(quantity=1, unit_price_usd=0.15)],
            is_jlcpcb_basic=False,
            parameters={"Output Current": "2A", "Operating Voltage": "4.5V~18V", "Topology": "Buck"},
        )
    ]
    with patch("src.sourcing.aggregator.PartAggregator.search_all", return_value={"lcsc": PartSearchResult(provider="lcsc", results=mock_candidates)}):
        res = propose_designs(spec, no_simulate=True, no_rules=True)
        assert len(res["proposals"]) > 0
        assert res["proposals"][0].topology == "buck"
        assert res["candidate_count"] == 2
