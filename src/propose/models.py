from typing import Literal, Any
from pydantic import BaseModel, Field

class ComponentSpec(BaseModel):
    ref: str
    value: str
    mpn: str | None = None
    package: str | None = None
    stock: int | None = None
    unit_price: float | None = None
    is_basic: bool = False
    rationale: str | None = None

class AdversarialWarning(BaseModel):
    severity: Literal["info", "warning", "critical"]
    message: str
    mitigation: str | None = None

class RuleCheck(BaseModel):
    status: Literal["PASS", "FAIL", "WARN", "N/A", "DEFERRED"]
    description: str
    citation: str | None = None

class SpiceResult(BaseModel):
    status: Literal["PASS", "FAIL", "DEFERRED"]
    message: str

class DesignProposal(BaseModel):
    model_config = {'extra': 'allow'}
    pareto_scores: dict[str, float] = {}
    pareto_label: str = ""
    topology: str = ""
    rationale: str = ""
    topology_rationale: str = ""
    evidence_hash: str = ""
    primary_ic_mpn: str
    primary_ic_package: str
    primary_ic_stock: int
    primary_ic_price: float
    primary_ic_is_basic: bool
    externals: list[ComponentSpec] = []
    adversarial_warnings: list[AdversarialWarning] = []
    audit_failed: bool = False
    rule_checks: list[RuleCheck] = []
    spice_checks: list[SpiceResult] = []
    simulation_verified: bool = True
    simulation_source: str | None = None
    notes: list[str] = Field(default_factory=list)
    target_fab: str | None = None
    fab_violations: list[str] = Field(default_factory=list)
    fab_cost_usd: float | None = None
    fab_lead_time_days: float | None = None

class DesignSpec(BaseModel):
    vin_min: float
    vin_max: float
    vout: float
    iout: float
    topology: Literal["auto", "ldo", "buck", "boost"] = "auto"
    ambient_c: float = 25.0

class SpecAmbiguousError(Exception): pass
class SpecInfeasibleError(Exception): pass
