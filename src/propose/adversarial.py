from .models import DesignProposal, AdversarialWarning, DesignSpec

def review_proposal(proposal: DesignProposal, spec: DesignSpec):
    warnings = []
    p_diss = (spec.vin_min - spec.vout) * spec.iout if proposal.topology == "ldo" else 0.5
    t_j = spec.ambient_c + p_diss * 100
    if 100 < t_j < 125:
        warnings.append(AdversarialWarning(severity="warning", message="thermal margin < 25C", mitigation="Increase copper area"))
        
    if proposal.primary_ic_stock < 500:
        warnings.append(AdversarialWarning(severity="warning", message="Stock < 5x required", mitigation="Find alternative IC"))
        
    if not proposal.primary_ic_is_basic:
        warnings.append(AdversarialWarning(severity="info", message="Assembly setup fee applies", mitigation="Use JLCPCB basic part"))
        
    if proposal.topology in ("buck", "boost"):
        duty = spec.vout / spec.vin_min if proposal.topology == "buck" else 1.0 - (spec.vin_min / spec.vout)
        if duty < 0.1 or duty > 0.9:
            warnings.append(AdversarialWarning(severity="warning", message="Duty cycle < 0.1 or > 0.9", mitigation="Change topology"))
            
    has_critical = any(w.severity == "critical" for w in warnings)
    proposal.adversarial_warnings = warnings
    proposal.audit_failed = has_critical
