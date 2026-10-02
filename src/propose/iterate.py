from .models import DesignSpec
from src.sourcing.types import PartCandidate
from .models import SpecInfeasibleError

def apply_constraints(candidates: list[PartCandidate], constraints: dict[str, str]) -> tuple[list[PartCandidate], list[str]]:
    filtered = list(candidates)
    binding = []
    
    for k, v in constraints.items():
        old_len = len(filtered)
        if k == "jlcpcb_basic_only" and v.lower() == "true":
            filtered = [c for c in filtered if c.is_jlcpcb_basic]
        elif k == "max_cost_per_unit":
            max_cost = float(v)
            filtered = [c for c in filtered if (c.price_breaks[0].unit_price_usd if c.price_breaks else 1.0) <= max_cost]
        elif k == "max_package":
            filtered = [c for c in filtered if c.package_code == v]
        elif k == "exclude_mpn":
            filtered = [c for c in filtered if c.mpn != v]
        elif k == "min_stock":
            filtered = [c for c in filtered if c.stock >= int(v)]
            
        if len(filtered) < old_len:
            binding.append(k)
            
    if not filtered:
        raise SpecInfeasibleError("Constraints filtered all candidates")
        
    return filtered, binding
