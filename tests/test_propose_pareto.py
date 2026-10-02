from src.propose.models import DesignSpec
from src.propose.pareto import generate_pareto_frontier
from src.sourcing.types import PartCandidate, PriceBreak

def test_pareto_frontier():
    spec = DesignSpec(vin_min=5.0, vin_max=5.0, vout=3.3, iout=0.5)
    c1 = PartCandidate(provider="d", provider_part_id="1", mpn="C1", manufacturer="M", stock=1000, price_breaks=[PriceBreak(quantity=1, unit_price_usd=0.5)], is_jlcpcb_basic=True)
    c2 = PartCandidate(provider="d", provider_part_id="2", mpn="C2", manufacturer="M", stock=100, price_breaks=[PriceBreak(quantity=1, unit_price_usd=2.0)], is_jlcpcb_basic=False)
    
    proposals = generate_pareto_frontier(spec, [c1, c2], top_n=3)
    
    assert len(proposals) > 0
    assert hasattr(proposals[0], "pareto_scores")
    assert proposals[0].pareto_label
