"""Maturity models and lifecycle state transitions for Logic2Board-v2.

Ports and extends maturity logic from legacy Logic2Board:
- MaturityLevel enum: DRAFT -> SIMULATED -> VERIFIED -> MANUFACTURABLE
- Allowed transition rules and validation
- Legacy MaturityState and DesignStage enums
- aggregate_state() and classify_maturity()
"""

from __future__ import annotations

from enum import Enum
from typing import Any, Optional


class MaturityLevel(str, Enum):
    """Core design maturity lifecycle stages."""

    DRAFT = "DRAFT"
    SIMULATED = "SIMULATED"
    VERIFIED = "VERIFIED"
    MANUFACTURABLE = "MANUFACTURABLE"


class MaturityState(str, Enum):
    """Fine-grained observation and finding confidence states (from IR schema)."""

    VERIFIED = "verified"
    PROVISIONAL = "provisional"
    UNKNOWN = "unknown"
    CONFLICTING = "conflicting"
    STALE = "stale"
    BLOCKED = "blocked"


class DesignStage(str, Enum):
    """Physical and logical implementation progression stages."""

    SCHEMATIC_ONLY = "schematic_only"
    FOOTPRINTS_IMPORTED = "footprints_imported"
    PLACEMENT_IN_PROGRESS = "placement_in_progress"
    ROUTING_IN_PROGRESS = "routing_in_progress"
    ELECTRICALLY_CLOSED = "electrically_closed"
    FABRICATION_CANDIDATE = "fabrication_candidate"


MATURITY_STATES: list[str] = [s.value for s in MaturityState]
DESIGN_STAGES: list[str] = [s.value for s in DesignStage]


class MaturityTransitionError(ValueError):
    """Raised when an illegal maturity level transition is attempted."""

    pass


# Allowed direct forward and regression transitions
ALLOWED_TRANSITIONS: dict[MaturityLevel, set[MaturityLevel]] = {
    MaturityLevel.DRAFT: {
        MaturityLevel.DRAFT,
        MaturityLevel.SIMULATED,
    },
    MaturityLevel.SIMULATED: {
        MaturityLevel.DRAFT,  # regression
        MaturityLevel.SIMULATED,
        MaturityLevel.VERIFIED,  # forward
    },
    MaturityLevel.VERIFIED: {
        MaturityLevel.DRAFT,  # regression
        MaturityLevel.SIMULATED,  # regression
        MaturityLevel.VERIFIED,
        MaturityLevel.MANUFACTURABLE,  # forward
    },
    MaturityLevel.MANUFACTURABLE: {
        MaturityLevel.DRAFT,  # regression
        MaturityLevel.SIMULATED,  # regression
        MaturityLevel.VERIFIED,  # regression
        MaturityLevel.MANUFACTURABLE,
    },
}


def can_transition(
    current: MaturityLevel | str,
    target: MaturityLevel | str,
) -> bool:
    """Return True if transitioning from current to target level is allowed."""
    curr = MaturityLevel(current) if isinstance(current, str) else current
    tgt = MaturityLevel(target) if isinstance(target, str) else target
    return tgt in ALLOWED_TRANSITIONS.get(curr, set())


def validate_transition(
    current: MaturityLevel | str,
    target: MaturityLevel | str,
    prerequisites: Optional[dict[str, Any]] = None,
) -> None:
    """Validate whether a transition from current to target level is valid.

    Args:
        current: The starting MaturityLevel.
        target: The desired target MaturityLevel.
        prerequisites: Optional dictionary of validation checks:
            - For SIMULATED: {"simulation_passed": bool, "erc_errors": int}
            - For VERIFIED: {"drc_errors": int, "parity_verified": bool}
            - For MANUFACTURABLE: {"evidence_fresh": bool, "drc_errors": int, "unconnected_items": int}

    Raises:
        MaturityTransitionError: If the transition is disallowed or prerequisites fail.
    """
    curr = MaturityLevel(current) if isinstance(current, str) else current
    tgt = MaturityLevel(target) if isinstance(target, str) else target

    if not can_transition(curr, tgt):
        raise MaturityTransitionError(
            f"Illegal maturity transition from '{curr.value}' to '{tgt.value}'. "
            f"Cannot skip intermediate stages."
        )

    if prerequisites:
        if tgt == MaturityLevel.SIMULATED and curr == MaturityLevel.DRAFT:
            if prerequisites.get("simulation_passed") is False:
                raise MaturityTransitionError(
                    "Cannot transition to SIMULATED: simulation failed."
                )
            if prerequisites.get("erc_errors", 0) > 0:
                raise MaturityTransitionError(
                    f"Cannot transition to SIMULATED: {prerequisites['erc_errors']} ERC errors present."
                )

        elif tgt == MaturityLevel.VERIFIED and curr == MaturityLevel.SIMULATED:
            if prerequisites.get("drc_errors", 0) > 0:
                raise MaturityTransitionError(
                    f"Cannot transition to VERIFIED: {prerequisites['drc_errors']} DRC errors present."
                )
            if prerequisites.get("parity_verified") is False:
                raise MaturityTransitionError(
                    "Cannot transition to VERIFIED: pin-to-pad parity is not verified."
                )

        elif tgt == MaturityLevel.MANUFACTURABLE and curr == MaturityLevel.VERIFIED:
            if prerequisites.get("evidence_fresh") is False:
                raise MaturityTransitionError(
                    "Cannot transition to MANUFACTURABLE: part evidence is stale or missing."
                )
            if prerequisites.get("drc_errors", 0) > 0:
                raise MaturityTransitionError(
                    f"Cannot transition to MANUFACTURABLE: {prerequisites['drc_errors']} DRC errors present."
                )
            if prerequisites.get("unconnected_items", 0) > 0:
                raise MaturityTransitionError(
                    f"Cannot transition to MANUFACTURABLE: {prerequisites['unconnected_items']} unconnected items present."
                )


def aggregate_state(states: list[MaturityState | str]) -> MaturityState:
    """Aggregate a list of maturity states conservatively.

    Priority order: blocked > conflicting > stale > unknown > provisional > verified.
    """
    raw_states = [s.value if isinstance(s, MaturityState) else str(s) for s in states]
    for check in ["blocked", "conflicting", "stale", "unknown", "provisional", "verified"]:
        if check in raw_states:
            return MaturityState(check)
    return MaturityState.UNKNOWN


def classify_maturity(
    design: Any,
    reconciliation: Any,
    inspection: Any,
) -> dict[str, Any]:
    """Port of legacy classifyMaturity logic."""
    findings = []
    if hasattr(design, "findings") and design.findings:
        findings.extend(design.findings)
    if hasattr(reconciliation, "findings") and reconciliation.findings:
        findings.extend(reconciliation.findings)
    if hasattr(inspection, "findings") and inspection.findings:
        findings.extend(inspection.findings)

    schematic = getattr(design, "schematic", None)
    board = getattr(design, "board", None)

    symbols_count = len(getattr(schematic, "symbols", []) or []) if schematic else 0
    footprints_count = len(getattr(board, "footprints", []) or []) if board else 0

    stage: Optional[str] = "schematic_only" if symbols_count > 0 else None

    rec_status = getattr(reconciliation, "status", None)
    rec_matches = getattr(reconciliation, "matches", []) or []

    if symbols_count and footprints_count and rec_status != "fail" and rec_matches:
        stage = "footprints_imported"
        insp_placement = getattr(inspection, "placement", None)
        if insp_placement and getattr(insp_placement, "positionRecorded", getattr(insp_placement, "position_recorded", False)):
            stage = "placement_in_progress"
        tracks_count = len(getattr(board, "tracks", []) or []) if board else 0
        vias_count = len(getattr(board, "vias", []) or []) if board else 0
        if tracks_count + vias_count > 0:
            stage = "routing_in_progress"

    findings.append({
        "code": "native_checks_not_run",
        "state": "unknown",
        "message": "Structural validation does not run ERC/DRC or prove connectivity closure",
        "action": "Run hash-bound native ERC/DRC and unconnected-item checks through a verified adapter.",
    })
    findings.append({
        "code": "readiness_unproven",
        "state": "blocked",
        "message": "Electrical closure and fabrication readiness are not established by Day 3 inspection",
        "action": "Supply fresh native checks, rule/profile evidence, completed placement and required reviews.",
    })

    agg = aggregate_state([f.get("state", "unknown") if isinstance(f, dict) else getattr(f, "state", "unknown") for f in findings if (f.get("code") if isinstance(f, dict) else getattr(f, "code", "")) != "readiness_unproven"])

    return {
        "state": agg.value,
        "designProgress": {"value": stage, "state": "provisional" if stage else "unknown"},
        "stages": DESIGN_STAGES,
        "manufacturingReady": {"value": False, "state": "blocked"},
        "findings": findings,
    }
