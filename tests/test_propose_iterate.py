import pytest
from src.sourcing.types import PartCandidate, PriceBreak
from src.propose.iterate import apply_constraints, SpecInfeasibleError

def test_apply_constraints():
    c1 = PartCandidate(provider="d", provider_part_id="1", mpn="C1", manufacturer="M", stock=1000, price_breaks=[PriceBreak(quantity=1, unit_price_usd=0.5)], is_jlcpcb_basic=True)
    c2 = PartCandidate(provider="d", provider_part_id="2", mpn="C2", manufacturer="M", stock=100, price_breaks=[PriceBreak(quantity=1, unit_price_usd=2.0)], is_jlcpcb_basic=False)
    
    res, binding = apply_constraints([c1, c2], {"jlcpcb_basic_only": "true"})
    assert len(res) == 1
    assert res[0].mpn == "C1"
    assert "jlcpcb_basic_only" in binding
    
    res, binding = apply_constraints([c1, c2], {"max_cost_per_unit": "1.00"})
    assert len(res) == 1
    assert res[0].mpn == "C1"
    
    with pytest.raises(SpecInfeasibleError):
        apply_constraints([c1, c2], {"max_cost_per_unit": "0.1"})
