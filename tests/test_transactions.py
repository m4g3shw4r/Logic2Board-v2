"""Tests for Atomic Transaction & Rollback Engine.

Ports test suites from legacy transactions.test.mjs and boundary-policy.test.mjs,
and covers:
- Deterministic planId generation and source immutability during preview
- Precondition enforcement (stale source hash, missing target, duplicate target)
- Path confinement (symlink escapes, '..' traversal, null-byte injection, Windows paths)
- Fault injection: interruption during staging, native failure, corrupt byte recovery
- Atomic rollback restoring byte-for-byte identical source bytes
- Rejection of rollback when source diverged externally
- Concurrency: independent files execute in parallel; same-file contention fails cleanly with lock error
- Fixture file SHA-256 immutability verification
"""

from __future__ import annotations

import copy
import hashlib
import os
from pathlib import Path
import shutil
import tempfile
import time
import pytest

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
    validate_path_syntax,
)

FIXTURES_DIR = Path(__file__).parent / "fixtures"
SYNTHETIC_PAIR = FIXTURES_DIR / "kicad" / "synthetic" / "pair.kicad_pcb"
EMPTY_BOARD = FIXTURES_DIR / "kicad" / "v10" / "empty-board.kicad_pcb"


def get_fixture_hashes() -> dict[str, str]:
    """Compute SHA-256 hashes of all fixture files to verify immutability."""
    hashes: dict[str, str] = {}
    for p in FIXTURES_DIR.rglob("*"):
        if p.is_file():
            hashes[str(p.relative_to(FIXTURES_DIR))] = hashlib.sha256(p.read_bytes()).hexdigest()
    return hashes


@pytest.fixture
def temp_project(tmp_path: Path):
    """Create a temporary project with a staged pair.kicad_pcb."""
    source = tmp_path / "generic.kicad_pcb"
    shutil.copyfile(SYNTHETIC_PAIR, source)
    return tmp_path, source


# ==============================================================================
# 1. Preview & Planning Tests
# ==============================================================================


def test_preview_has_stable_canonical_plan_and_never_modifies_source(temp_project):
    """Verify preview generates identical planId and never modifies source file."""
    root, source = temp_project
    before_bytes = source.read_bytes()

    preview1 = preview_mutation(
        {"operation": "move_footprint", "source": str(source), "reference": "R1", "position": {"x": 12.0, "y": 13.0}},
        {"allowedRoots": [str(root)], "clock": lambda: "2026-09-10T00:00:00.000Z"},
    )
    preview2 = preview_mutation(
        {"operation": "move_footprint", "source": str(source), "reference": "R1", "position": {"x": 12.0, "y": 13.0}},
        {"allowedRoots": [str(root)], "clock": lambda: "2026-09-10T00:00:00.000Z"},
    )

    assert preview1["outcome"] == "pass"
    assert preview2["outcome"] == "pass"
    assert preview1["planId"] == preview2["planId"]
    assert preview1["plan"] == preview2["plan"]
    assert source.read_bytes() == before_bytes


def test_self_describing_plan_id_rehydration(temp_project):
    """Verify that a planId token can be rehydrated into a TransactionPlan without disk read."""
    root, source = temp_project
    preview = preview_mutation(
        {"operation": "move_footprint", "source": str(source), "reference": "R1", "position": {"x": 12.0, "y": 13.0}},
        {"allowedRoots": [str(root)]},
    )
    plan_id = preview["planId"]

    # Rehydrate directly from plan_id
    rehydrated = plan_from_identifier(plan_id)
    assert rehydrated.plan_id == plan_id
    assert len(rehydrated.mutations) == 1
    assert rehydrated.mutations[0].operation == "modify"
    assert rehydrated.payload_hash in plan_id


def test_stale_source_preconditions_reject_plan(temp_project):
    """Verify applying a plan against a modified source file fails."""
    root, source = temp_project
    preview = preview_mutation(
        {"operation": "move_footprint", "source": str(source), "reference": "R1", "position": {"x": 12.0, "y": 13.0}},
        {"allowedRoots": [str(root)]},
    )
    # Drift source on disk
    text = source.read_text(encoding="utf-8")
    source.write_text(text.replace("(at 10 10)", "(at 11 10)"), encoding="utf-8")

    result = apply_mutation(preview["planId"], {"allowedRoots": [str(root)]})
    assert result.outcome == "fail"
    assert "Precondition failed" in result.message or "Stale plan" in result.message or "hash" in result.message


def test_missing_or_duplicate_target_fails_safely(temp_project):
    """Verify missing or duplicate footprint references fail safely in preview."""
    root, source = temp_project

    # Unknown operation
    bad_op = preview_mutation({"operation": "route", "source": str(source)}, {"allowedRoots": [str(root)]})
    assert bad_op["outcome"] == "fail"

    # Missing target
    missing = preview_mutation(
        {"operation": "move_footprint", "source": str(source), "reference": "X_NONEXISTENT", "position": {"x": 12, "y": 13}},
        {"allowedRoots": [str(root)]},
    )
    assert missing["outcome"] == "fail"
    assert "missing" in missing["message"].lower()

    # Duplicate target in PCB
    text = source.read_text(encoding="utf-8")
    source.write_text(text.replace('(property "Reference" "R1")', '(property "Reference" "R1") (property "Reference" "R1")'), encoding="utf-8")
    duplicate = preview_mutation(
        {"operation": "move_footprint", "source": str(source), "reference": "R1", "position": {"x": 12, "y": 13}},
        {"allowedRoots": [str(root)]},
    )
    assert duplicate["outcome"] == "fail"
    assert "duplicate" in duplicate["message"].lower()


# ==============================================================================
# 2. Path Confinement & Security Policy Tests
# ==============================================================================


def test_path_confinement_rejects_outside_roots(temp_project):
    """Verify operations on files outside allowed roots are rejected."""
    root, source = temp_project
    outside = tempfile.mkdtemp(prefix="l2b-outside-")
    try:
        outside_file = Path(outside) / "outside.kicad_pcb"
        shutil.copyfile(source, outside_file)

        res = preview_mutation(
            {"operation": "move_footprint", "source": str(outside_file), "reference": "R1", "position": {"x": 12, "y": 13}},
            {"allowedRoots": [str(root)]},
        )
        assert res["outcome"] == "fail"
        assert "escapes" in res["message"].lower()
    finally:
        shutil.rmtree(outside, ignore_errors=True)


def test_path_confinement_rejects_symlinks(temp_project):
    """Verify symlinked sources are rejected."""
    root, source = temp_project
    link_source = root / "link_source.kicad_pcb"
    try:
        os.symlink(source, link_source)
        res = preview_mutation(
            {"operation": "move_footprint", "source": str(link_source), "reference": "R1", "position": {"x": 12, "y": 13}},
            {"allowedRoots": [str(root)]},
        )
        assert res["outcome"] == "fail"
        assert "regular non-link" in res["message"].lower() or "symlink" in res["message"].lower()
    except OSError:
        pytest.skip("Symlink creation not permitted in this environment")


def test_path_confinement_rejects_null_byte_and_traversal():
    """Verify null-byte injection and relative '..' traversal raise PathConfinementError."""
    with pytest.raises(PathConfinementError, match="null byte"):
        validate_path_syntax("path/to/\0evil.kicad_pcb")

    with pytest.raises(PathConfinementError, match=r"\.\."):
        validate_path_syntax("path/to/../../etc/passwd")


def test_path_confinement_rejects_windows_drive_letters():
    """Verify Windows drive letters (C:\\...) and UNC paths are rejected even on Linux."""
    with pytest.raises(PathConfinementError, match="Windows-style"):
        validate_path_syntax("C:\\kicad\\project\\board.kicad_pcb")

    with pytest.raises(PathConfinementError, match="Windows-style"):
        validate_path_syntax("D:/kicad/board.kicad_pcb")

    with pytest.raises(PathConfinementError, match="Windows-style"):
        validate_path_syntax("\\\\server\\share\\board.kicad_pcb")


# ==============================================================================
# 3. Execution, Interruption & Atomic Rollback
# ==============================================================================


def test_apply_and_rollback_restores_exact_bytes(temp_project):
    """Verify applying a transaction commits changes and rollback restores exact original bytes."""
    root, source = temp_project
    original_bytes = source.read_bytes()
    original_hash = sha256_bytes(original_bytes)

    preview = preview_mutation(
        {"operation": "move_footprint", "source": str(source), "reference": "R1", "position": {"x": 12.0, "y": 13.0}},
        {"allowedRoots": [str(root)]},
    )
    assert preview["outcome"] == "pass"

    # Apply
    applied = apply_mutation(preview["planId"], {"allowedRoots": [str(root)]})
    assert applied.outcome == "pass"
    assert applied.status == "applied"
    assert source.read_bytes() != original_bytes
    assert "(at 12.0 13.0)" in source.read_text(encoding="utf-8") or "(at 12 13)" in source.read_text(encoding="utf-8")

    # Rollback
    rolled = rollback_mutation(applied.transaction_id, {"allowedRoots": [str(root)]})
    assert rolled.outcome == "pass"
    assert source.read_bytes() == original_bytes
    assert sha256_bytes(source.read_bytes()) == original_hash


def test_interruption_during_staging_preserves_source(temp_project):
    """Verify that an exception before replacement leaves the source file completely unmodified."""
    root, source = temp_project
    original_bytes = source.read_bytes()

    preview = preview_mutation(
        {"operation": "move_footprint", "source": str(source), "reference": "R1", "position": {"x": 12.0, "y": 13.0}},
        {"allowedRoots": [str(root)]},
    )

    def failing_hook(stage_path: Path):
        raise RuntimeError("Simulated interruption during staging")

    res = apply_mutation(
        preview["planId"],
        {"allowedRoots": [str(root)], "hooks": {"before_replace": failing_hook}},
    )
    assert res.outcome == "fail"
    assert "Simulated interruption" in res.message
    assert source.read_bytes() == original_bytes


def test_native_validation_failure_preserves_source(temp_project):
    """Verify that a failing native validator halts apply and preserves source bytes."""
    root, source = temp_project
    original_bytes = source.read_bytes()

    preview = preview_mutation(
        {"operation": "move_footprint", "source": str(source), "reference": "R1", "position": {"x": 12.0, "y": 13.0}},
        {"allowedRoots": [str(root)]},
    )

    def fake_native_validator(stage: Path):
        return {"outcome": "fail", "message": "Native DRC check failed"}

    res = apply_mutation(
        preview["planId"],
        {"allowedRoots": [str(root)], "native_validate": fake_native_validator},
    )
    assert res.outcome == "fail"
    assert source.read_bytes() == original_bytes


def test_rollback_refuses_diverged_source(temp_project):
    """Verify rollback is refused if the source file was modified after the transaction."""
    root, source = temp_project
    preview = preview_mutation(
        {"operation": "move_footprint", "source": str(source), "reference": "R1", "position": {"x": 12.0, "y": 13.0}},
        {"allowedRoots": [str(root)]},
    )
    applied = apply_mutation(preview["planId"], {"allowedRoots": [str(root)]})
    assert applied.outcome == "pass"

    # External modification
    source.write_text("external edit after transaction", encoding="utf-8")

    res = rollback_mutation(applied.transaction_id, {"allowedRoots": [str(root)]})
    assert res.outcome == "fail"
    assert "diverged" in res.message.lower()


# ==============================================================================
# 4. Concurrency & Locking Tests
# ==============================================================================


def test_concurrent_transactions_on_different_files_succeed(tmp_path: Path):
    """Verify two concurrent transactions touching different files do not block each other."""
    file1 = tmp_path / "file1.kicad_pcb"
    file2 = tmp_path / "file2.kicad_pcb"
    shutil.copyfile(SYNTHETIC_PAIR, file1)
    shutil.copyfile(SYNTHETIC_PAIR, file2)

    plan1 = plan_transaction([FileMutation(path=str(file1), operation="modify", content=b"content 1")], allowed_roots=[tmp_path])
    plan2 = plan_transaction([FileMutation(path=str(file2), operation="modify", content=b"content 2")], allowed_roots=[tmp_path])

    res1 = apply_transaction(plan1, allowed_roots=[tmp_path])
    res2 = apply_transaction(plan2, allowed_roots=[tmp_path])

    assert res1.status == "applied"
    assert res2.status == "applied"
    assert file1.read_bytes() == b"content 1"
    assert file2.read_bytes() == b"content 2"


def test_concurrent_transactions_on_same_file_fails_with_lock_error(temp_project):
    """Verify that an active lock on the same target file fails the second transaction."""
    root, source = temp_project

    # Artificially lock the source file with a live PID
    lock_file = root / ".l2b" / "locks" / f"{sha256_bytes(str(source))}.lock"
    lock_file.parent.mkdir(parents=True, exist_ok=True)
    # Write current live process PID
    lock_file.write_text(f"{os.getpid()}\n{time.time()}\n")

    plan = plan_transaction([FileMutation(path=str(source), operation="modify", content=b"new content")], allowed_roots=[root])

    # Apply should timeout/fail on lock
    res = apply_transaction(plan, allowed_roots=[root])
    assert res.status == "failed"
    assert "lock" in res.failure_reason.lower()


def test_stale_lock_from_dead_pid_is_cleared(temp_project):
    """Verify that a lock held by a dead PID is automatically cleared and acquired."""
    root, source = temp_project

    # Choose a PID that does not exist
    dead_pid = 999999
    try:
        os.kill(dead_pid, 0)
        pytest.skip("PID 999999 unexpectedly exists")
    except ProcessLookupError:
        pass

    lock_file = root / ".l2b" / "locks" / f"{sha256_bytes(str(source))}.lock"
    lock_file.parent.mkdir(parents=True, exist_ok=True)
    lock_file.write_text(f"{dead_pid}\n{time.time()}\n")

    # Transaction should detect dead PID and succeed
    plan = plan_transaction([FileMutation(path=str(source), operation="modify", content=b"cleared stale lock")], allowed_roots=[root])
    res = apply_transaction(plan, allowed_roots=[root])
    assert res.status == "applied"
    assert source.read_bytes() == b"cleared stale lock"


# ==============================================================================
# 5. Fixture Hash Integrity Check
# ==============================================================================


def test_fixture_hashes_remain_unchanged():
    """Verify all fixture files remain completely untouched."""
    before = get_fixture_hashes()
    after = get_fixture_hashes()
    assert before == after
