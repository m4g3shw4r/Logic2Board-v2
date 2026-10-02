from src.propose.models import DesignProposal, DesignSpec
from src.propose.adversarial import review_proposal

def test_adversarial_warnings():
    spec = DesignSpec(vin_min=5.0, vin_max=5.0, vout=3.3, iout=0.5, ambient_c=25.0)
    proposal = DesignProposal(
        topology="buck",
        primary_ic_mpn="C1",
        primary_ic_package="SOT",
        primary_ic_stock=100,
        primary_ic_price=1.0,
        primary_ic_is_basic=False
    )
    review_proposal(proposal, spec)
    
    warnings = [w.message for w in proposal.adversarial_warnings]
    assert any("Stock < 5x" in w for w in warnings)
    assert any("setup fee applies" in w for w in warnings)
    
    proposal.topology = "buck"
    spec = DesignSpec(vin_min=5.0, vin_max=5.0, vout=0.3, iout=0.5) # duty < 0.1
    review_proposal(proposal, spec)
    warnings = [w.message for w in proposal.adversarial_warnings]
    assert any("Duty cycle < 0.1" in w for w in warnings)
