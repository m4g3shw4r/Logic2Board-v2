"""Logic2Board Core Infrastructure: Transactions & Evidence.

Exports:
- Atomic Transaction & Rollback Engine (transactions.py)
- Hash-Bound Cryptographic Evidence Manifest Engine (evidence.py)
"""

from src.core.evidence import (
    Artifact,
    EvidenceManifest,
    FreshnessResult,
    Input,
    compute_manifest_id,
    create_evidence_manifest,
    create_manifest,
    emit_transaction_evidence,
    verify_evidence_freshness,
    verify_manifest,
)
from src.core.transactions import (
    ApplyResult,
    FileLock,
    FileMutation,
    LockError,
    PathConfinementError,
    TransactionError,
    TransactionPlan,
    apply_mutation,
    apply_transaction,
    canonical_roots,
    canonical_source,
    plan_from_identifier,
    plan_identifier,
    plan_transaction,
    preview_mutation,
    rollback_mutation,
    rollback_transaction,
    sha256_bytes,
    stable_json,
    transaction_paths,
    validate_path_syntax,
    path_policy,
)

__all__ = [
    # Transactions
    "FileMutation",
    "TransactionPlan",
    "ApplyResult",
    "FileLock",
    "plan_transaction",
    "apply_transaction",
    "rollback_transaction",
    "preview_mutation",
    "apply_mutation",
    "rollback_mutation",
    "plan_identifier",
    "plan_from_identifier",
    "canonical_roots",
    "canonical_source",
    "transaction_paths",
    "validate_path_syntax",
    "path_policy",
    "sha256_bytes",
    "stable_json",
    "PathConfinementError",
    "LockError",
    "TransactionError",
    # Evidence
    "Artifact",
    "Input",
    "EvidenceManifest",
    "FreshnessResult",
    "create_manifest",
    "verify_manifest",
    "compute_manifest_id",
    "create_evidence_manifest",
    "verify_evidence_freshness",
    "emit_transaction_evidence",
]
