from .models import DesignProposal, DesignSpec
from src.sourcing.types import PartCandidate

def generate_pareto_frontier(spec: DesignSpec, candidates: list[PartCandidate], top_n: int = 3) -> list[DesignProposal]:
    proposals = []
    for c in candidates:
        cost = c.price_breaks[0].unit_price_usd * 100 if c.price_breaks else 100.0
        eff = 90.0
        avail = 100.0 if c.is_jlcpcb_basic else 50.0
        comp = 10.0
        simp = 10.0
        
        p = DesignProposal(
            topology="auto",
            primary_ic_mpn=c.mpn,
            primary_ic_package=c.package_code or "SOT",
            primary_ic_stock=c.stock,
            primary_ic_price=c.price_breaks[0].unit_price_usd if c.price_breaks else 0.0,
            primary_ic_is_basic=bool(c.is_jlcpcb_basic),
            pareto_scores={"cost": cost, "efficiency": eff, "availability": avail, "compactness": comp, "simplicity": simp}
        )
        proposals.append(p)
        
    weight_vectors = [
        {"cost": -1.0, "efficiency": 0.1, "availability": 0.1, "compactness": 0.1, "simplicity": 0.1},
        {"cost": -0.1, "efficiency": 1.0, "availability": 0.1, "compactness": 0.1, "simplicity": 0.1},
        {"cost": -0.1, "efficiency": 0.1, "availability": 1.0, "compactness": 0.1, "simplicity": 0.1},
    ]
    labels = ["Lowest cost", "Mid-tier cost, JLC basic", "Best availability"]
    
    picked = []
    for wv, label in zip(weight_vectors, labels):
        def score_fn(p: DesignProposal):
            return sum(p.pareto_scores[k] * wv[k] for k in wv)
            
        best = max(proposals, key=score_fn, default=None)
        if best:
            clone = best.model_copy()
            clone.pareto_label = label
            picked.append(clone)
            
    seen = set()
    final = []
    for p in picked:
        if p.primary_ic_mpn not in seen:
            seen.add(p.primary_ic_mpn)
            final.append(p)
            
    def dominates(a: DesignProposal, b: DesignProposal):
        a_c, b_c = -a.pareto_scores["cost"], -b.pareto_scores["cost"]
        a_e, b_e = a.pareto_scores["efficiency"], b.pareto_scores["efficiency"]
        a_a, b_a = a.pareto_scores["availability"], b.pareto_scores["availability"]
        
        ge = a_c >= b_c and a_e >= b_e and a_a >= b_a
        gt = a_c > b_c or a_e > b_e or a_a > b_a
        return ge and gt

    non_dominated = []
    for p in final:
        if not any(dominates(other, p) for other in final):
            non_dominated.append(p)
            
    return non_dominated[:top_n]
