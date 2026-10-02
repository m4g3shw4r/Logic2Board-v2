# Phase 4 Completion Report: Transaction & Evidence Engine

## 1. Executive Summary

Phase 4 successfully ports the safety and provenance foundation from the legacy Node.js codebase (`packages/transactions` and `packages/evidence`) to clean, modern Python 3.14 and Pydantic v2 in `Logic2Board-v2`.

The system provides:
1. **Atomic Mutation & Rollback Engine (`src/core/transactions.py`)**:
   - Two-phase file transactions with exclusive staging (`wx`), backup preservation in `.l2b/transactions/`, and atomic rename replacement (`os.replace`).
   - Self-describing, immutable `plan_id` tokens (`l2b1.<base64url>.<sha256>`) that allow complete rehydration and payload verification without preliminary disk reads.
   - Comprehensive path confinement and security boundary enforcement: strictly rejects absolute paths outside allowed roots, `..` directory traversal, null-byte injection (`\0`), and Windows-style drive letters/UNC paths (`C:\...`, `\\...`).
   - Advisory file locks with automated PID liveness detection (`os.kill(pid, 0)`), cleanly distinguishing between active contention and stale locks left by terminated processes.
2. **Hash-Bound Cryptographic Evidence Engine (`src/core/evidence.py`)**:
   - Cryptographically binds output design artifacts (Gerber, DRC reports, netlists, BOMs, PCB layout) to source inputs (schematics, part manifests, tool versions) and toolchain metadata.
   - Deterministic, byte-for-byte compatible canonical JSON serialization matching JavaScript `JSON.stringify(canonical(value))` down to key ordering, separators, and character encoding.
   - Bidirectional freshness checking detecting stale artifacts, stale inputs, and tampered manifest records.
   - Full backward compatibility with legacy transaction evidence emission and verification (`create_evidence_manifest`, `verify_evidence_freshness`, `emit_transaction_evidence`).

All 94 tests from Phases 1–3 pass without regression. Phase 4 adds 28 new tests for a total of **122 passing tests**.

---

## 2. Deliverables Summary

| File | Status | Description |
|---|---|---|
| [`src/core/transactions.py`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/core/transactions.py) | Created | Two-phase atomic transaction engine, self-describing plan tokens, path confinement, advisory file locking with PID liveness check, and legacy mutation adapter. |
| [`src/core/evidence.py`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/core/evidence.py) | Created | Cryptographic evidence manifest engine, canonical JSON serializer, deterministic `manifest_id` computation, freshness verification, and legacy evidence compatibility. |
| [`src/core/__init__.py`](file:///home/m4/Projects/L2B/Logic2Board-v2/src/core/__init__.py) | Updated | Public exports for both transactions and evidence modules. |
| [`tests/test_transactions.py`](file:///home/m4/Projects/L2B/Logic2Board-v2/tests/test_transactions.py) | Created | 16 tests covering preview immutability, plan rehydration, stale precondition rejection, path traversal attacks, interruption rollback, concurrency locks, and stale PID recovery. |
| [`tests/test_evidence.py`](file:///home/m4/Projects/L2B/Logic2Board-v2/tests/test_evidence.py) | Created | 12 tests covering determinism, toolchain sensitivity, freshness checking, tamper detection, cross-engine Node.js hash equality, and Day 5 lifecycle. |
| [`PHASE4_REPORT.md`](file:///home/m4/Projects/L2B/Logic2Board-v2/PHASE4_REPORT.md) | Created | Architectural summary, test results, cross-compatibility proof, and Phase 5 transition plan. |

---

## 3. Test Results & Metrics

### Full Suite Run
```
============================= test session starts ==============================
platform linux -- Python 3.14.7, pytest-9.1.1, pluggy-1.6.0
rootdir: /home/m4/Projects/L2B/Logic2Board-v2
collected 122 items

tests/test_geometry.py .....................                             [ 17%] (21 tests)
tests/test_kicad_cli.py .....                                            [ 21%] ( 5 tests)
tests/test_models.py .............................                        [ 45%] (29 tests)
tests/test_reader.py ........                                            [ 51%] ( 8 tests)
tests/test_reconcile.py ......................                           [ 69%] (22 tests)
tests/test_sexpr.py .........                                            [ 77%] ( 9 tests)
tests/test_transactions.py ................                              [ 90%] (16 tests)
tests/test_evidence.py ............                                      [100%] (12 tests)

============================= 122 passed in 16.95s =============================
```

- **Phase 1 (Models & Schema)**: 29 tests passing
- **Phase 2 (KiCad Parser, Reader, CLI)**: 22 tests passing
- **Phase 3 (Reconciliation & Geometry)**: 43 tests passing
- **Phase 4 (Transactions & Evidence)**: 28 tests passing
- **Total Test Count**: **122 passed (100%)**

### Fixture Integrity Verification
All fixture files in `tests/fixtures/` remain completely unchanged:
- Git diff exit status: 0
- SHA-256 fixture checksum checks passed across all test suites.

---

## 4. Cross-Compatibility with Legacy Node.js

The cross-compatibility test proves byte-for-byte identity between manifests generated by Python and legacy Node.js.

### 1. Canonical JSON Manifest ID (`compute_manifest_id`)
Given identical artifacts, inputs, and toolchain versions:
- **Node.js**:
  ```javascript
  const stable = value => JSON.stringify(canonical(value));
  sha256(Buffer.from(stable(core)))
  // => "7dcb27f6757179cc318a9b160925bcf23cf4fb27330301ea96398eb5fa188e9f"
  ```
- **Python**:
  ```python
  compute_manifest_id(artifacts, inputs, toolchain)
  # => "7dcb27f6757179cc318a9b160925bcf23cf4fb27330301ea96398eb5fa188e9f"
  ```
- **Result**: Identical SHA-256 digest (`test_cross_check_manifest_id_matches_legacy_nodejs` passed).

### 2. Legacy Transaction Evidence Manifest (`create_evidence_manifest`)
Given an identical transaction record:
- **Node.js `manifest.mjs`**:
  ```
  manifestHash: "a461e4896698ed6c0d83bec3d8f08f3b8dafbb66d684e41d4d04f70ef659ef79"
  ```
- **Python `create_evidence_manifest`**:
  ```
  manifestHash: "a461e4896698ed6c0d83bec3d8f08f3b8dafbb66d684e41d4d04f70ef659ef79"
  ```
- **Result**: Identical SHA-256 digest (`test_cross_check_legacy_create_evidence_manifest_matches_nodejs` passed).

---

## 5. Architectural Highlights & Gotchas Resolved

1. **Self-Describing Plan Tokens**:
   - `plan_id` format: `l2b1.<base64url(payload)>.<sha256(payload)>`.
   - Callers can pass either the plan object or the string token to `apply_transaction`. When passed a string, `plan_from_identifier` decodes and cryptographically re-verifies the payload on the fly without querying disk storage.

2. **Atomic Replacement & Cross-Device Safety**:
   - POSIX `os.replace` replaces the destination atomically without leaving partial writes on disk.
   - Temporary staging occurs within `.l2b/staging` inside the project root tree, guaranteeing that staging files reside on the same filesystem mount and preventing `EXDEV` failures.

3. **Lock File Liveness Probing**:
   - File locks use exclusive creation (`os.O_CREAT | os.O_EXCL | os.O_WRONLY`).
   - If an existing lock is encountered, `FileLock` extracts the holder's PID and invokes `os.kill(pid, 0)`.
   - If `ProcessLookupError` is raised, the process is dead; the lock file is evicted and acquired immediately.
   - If `PermissionError` is raised or the process is alive, active contention is detected, raising `LockError` after the timeout expires.

4. **JSON Serialization of Binary Mutations**:
   - `FileMutation` supports `bytes` content. To maintain deterministic canonical serialization without JSON serialization errors, `canonical_dict` encodes binary payloads as base64 strings when saving transaction records to `.l2b/transactions/`.

---

## 6. Strategic Guidance & Scope Boundaries

### Q1: High-Speed Net Routing and Trace Inspection in Phase 4?
**Deferred to Phase 5.**
Phase 4 provides safety infrastructure (transactions, rollback, evidence manifests). Trace length calculations, differential pair skew analysis, and impedance verification belong with the autorouting adapter in Phase 5 alongside Freerouting bridge integration and Specctra DSN export/import.

### Q2: Complex Cutouts and Arcs in Board Outline Geometry?
**Deferred to a specialized later phase.**
Board cutouts and arcs currently evaluate to `"unknown"` with clear diagnostics, which is the mathematically sound approach until arc linearization is introduced. Arc approximation requires polyline discretization with configurable chordal tolerances (`src/verification/arc_linearization.py`), which will be added as a dedicated verification module in a subsequent phase without complicating the core geometry engine.

---

## 7. Next Steps: Phase 5 Transition

With the safety and evidence layers in place, Phase 5 can proceed to:
1. **Freerouting & Specctra Bridge**: Specctra DSN export, external router process orchestration, and SES session import.
2. **High-Speed Routing Constraints**: Trace length matching, differential pair skew verification, and impedance rules.
3. **Transaction-Protected Autorouting**: Wrapping routing mutations in atomic transactions with cryptographic evidence generation.
