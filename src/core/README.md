# `src/core` — Logic2Board Core Infrastructure: Transactions & Evidence

The `src/core` module provides the atomic transaction rollback engine and cryptographic evidence verification harness for all operations that mutate filesystem state or generate design artifacts.

---

## Architecture & Responsibilities

1. **Atomic File Mutations (`transactions.py`)**:
   - Manages filesystem modifications (`write`, `delete`, `move`, `patch`) under strict path confinement rules.
   - Enforces pre-condition verification (expected sha256 checksums, path whitelists) before executing any file changes.
   - Supports two-phase transactions: `plan_transaction()` creates an immutable plan with backup copies, `apply_transaction()` writes changes atomically, and `rollback_transaction()` restores exact prior states if any step fails.
   - File locking mechanisms (`FileLock`) prevent concurrent mutation collisions across processes.

2. **Cryptographic Evidence Engine (`evidence.py`)**:
   - Implements hash-bound evidence manifests (`EvidenceManifest`, `Input`, `Artifact`).
   - Captures deterministic inputs, hashes, execution timestamps, tool metadata, and generated output digests.
   - Validates provenance and freshness (`verify_evidence_freshness`, `verify_manifest`), ensuring that downstream consumers can audit the complete chain of custody for any board artifact.

---

## Key Modules & Classes

- [`src.core.transactions.FileMutation`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/core/transactions.py): Describes an atomic mutation action (`path`, `action`, `sha256_before`, `content`, `sha256_after`).
- [`src.core.transactions.TransactionPlan`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/core/transactions.py): Set of planned mutations with rollbacks and status tracking.
- [`src.core.transactions.FileLock`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/core/transactions.py): POSIX file locking for concurrency safety.
- [`src.core.evidence.EvidenceManifest`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/core/evidence.py): Pydantic model for audit manifests containing `inputs`, `artifacts`, `environment`, and digital signatures.
- [`src.core.evidence.verify_manifest`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/core/evidence.py): Asserts the integrity of an evidence manifest against current disk state.

---

## Invariants & Design Principles

- **No Silent Mutations**: Files are never edited without a corresponding transaction plan and backup snapshot.
- **Strict Confinement**: Operations outside canonical workspace boundaries raise `PathConfinementError`.
- **Reproducible Hashing**: All hashes use canonicalized JSON representation (`stable_json`) or raw byte sha256 digests (`sha256_bytes`).
