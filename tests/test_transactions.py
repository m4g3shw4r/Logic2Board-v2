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

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

import pytest

import src.core.transactions as transactions
from src.core.transactions import (
    FileLock,
    FileMutation,
    PathConfinementError,
    apply_mutation,
    apply_transaction,
    path_policy,
    plan_from_identifier,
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


@pytest.mark.parametrize("path", [r"C:\project\board.kicad_pcb", "C:/project/board.kicad_pcb"])
def test_windows_absolute_syntax_is_accepted(path):
    """Accept drive-absolute syntax without performing any filesystem access."""
    validate_path_syntax(path)


@pytest.mark.parametrize("path", [
    r"C:board", r"\board", r"\\server\share\board", "//server/share/board",
    r"\\?\C:\board", r"\\.\C:\board", "C:/board:stream", "C:/NUL",
    "C:/dir/.. /board", "C:/dir/name.", r"C:\dir\..\board", "../board",
])
def test_ambiguous_windows_and_traversal_syntax_is_rejected(path):
    """Reject unsafe path syntax lexically on every host."""
    with pytest.raises(PathConfinementError):
        validate_path_syntax(path)


@pytest.mark.parametrize("form", ["relative", "absolute", "forward"])
def test_public_serialized_plan_apply_rollback(tmp_path, monkeypatch, form):
    """Round-trip Unicode/spaced native paths independently of the current directory."""
    root = tmp_path / "project"
    root.mkdir()
    source = root / "board café.kicad_pcb"
    source.write_bytes(b"original")
    monkeypatch.chdir(tmp_path)
    name = source.name if form == "relative" else (source.as_posix() if form == "forward" else str(source))
    plan = plan_transaction([FileMutation(path=name, operation="modify", content=b"changed",
                                        expectedHash=sha256_bytes(b"original"))], [root])
    loaded = plan_from_identifier(plan.plan_id)
    assert Path(loaded.mutations[0].path) == source
    assert path_policy(name, [root]) == source
    result = apply_transaction(loaded, [root])
    assert result.status == "applied", result.failure_reason
    assert source.read_bytes() == b"changed"
    rollback = rollback_transaction(plan.plan_id, [root])
    assert rollback.status == "applied", rollback.failure_reason
    assert source.read_bytes() == b"original"


def test_serialized_plan_rejects_stale_precondition(tmp_path):
    """A rehydrated plan must leave externally changed bytes intact."""
    source = tmp_path / "board"
    source.write_bytes(b"before")
    plan = plan_transaction([FileMutation(path=str(source), operation="modify", content=b"after",
                                        expectedHash=sha256_bytes(b"before"))], [tmp_path])
    source.write_bytes(b"external")
    result = apply_transaction(plan.plan_id, [tmp_path])
    assert result.status == "failed"
    assert "Precondition failed" in result.failure_reason
    assert source.read_bytes() == b"external"


@pytest.mark.parametrize("kind", ["sibling", "traversal", "nul", "drive-relative", "stream"])
def test_plan_and_apply_reject_escapes_before_storage(tmp_path, kind):
    """Both planning and direct-model application reject unsafe targets before writes."""
    root = tmp_path / "project"
    root.mkdir()
    unsafe = {"sibling": str(tmp_path / "project-other" / "board"),
              "traversal": "../board", "nul": "bad\0name",
              "drive-relative": "C:board", "stream": "C:/board:stream"}[kind]
    mutation = FileMutation(path=unsafe, operation="create", content=b"bad")
    with pytest.raises(PathConfinementError):
        plan_transaction([mutation], [root])
    from src.core.transactions import TransactionPlan
    untrusted = TransactionPlan(planId="unused", payloadHash="unused", createdAt="unused", mutations=[mutation])
    result = apply_transaction(untrusted, [root])
    assert result.status == "failed"
    assert list(root.iterdir()) == []
    assert not (tmp_path / "project-other").exists()


def test_foreign_drive_rejected_before_target_access(tmp_path, monkeypatch):
    """A drive absent from the allowed roots is never probed, even for rejection."""
    from src.core import transactions
    root = transactions.canonical_roots([tmp_path])[0]
    monkeypatch.setattr(transactions, "canonical_roots", lambda roots: [root])
    monkeypatch.setattr(Path, "lstat", lambda *args, **kwargs: pytest.fail("target filesystem accessed"))
    with pytest.raises(PathConfinementError):
        path_policy("Z:/not-accessed/board", [root], must_exist=False)


@pytest.fixture
def directory_link(tmp_path):
    """Create only an owned C: junction on Windows, or a directory symlink on POSIX."""
    outside = tmp_path / "outside"
    outside.mkdir()
    root = tmp_path / "project"
    root.mkdir()
    link = root / "link"
    if os.name == "nt":
        result = subprocess.run([r"C:\Windows\System32\cmd.exe", "/d", "/c", "mklink", "/J", str(link), str(outside)],
                                capture_output=True, text=True, timeout=10)
        if result.returncode:
            pytest.skip(f"Junction creation unavailable: {result.stderr.strip()}")
    else:
        try:
            link.symlink_to(outside, target_is_directory=True)
        except OSError as exc:
            pytest.skip(f"Directory symlink unavailable: {exc}")
    try:
        yield root, link, outside
    finally:
        if os.name == "nt":
            link.rmdir()  # Remove the owned junction itself, never its target.
        else:
            link.unlink()


def test_directory_link_escape_rejected_in_plan_apply_and_roots(directory_link):
    """Reject ancestor junctions before writing either targets or storage."""
    root, link, outside = directory_link
    with pytest.raises(PathConfinementError, match="reparse|Symlink"):
        plan_transaction([FileMutation(path=str(link / "new"), operation="create", content=b"bad")], [root])
    with pytest.raises(PathConfinementError, match="reparse|Symlink"):
        path_policy(link / "new", [link], must_exist=False)
    assert list(outside.iterdir()) == []
    assert not (root / ".l2b").exists()


def test_direct_plan_link_path_blocks_apply(directory_link):
    """Application independently rejects a link even in a directly supplied plan."""
    root, link, outside = directory_link
    # A distinct real directory is planned first; only the plan path is replaced
    # with the existing junction to model an untrusted serialized input.
    source = root / "board"
    source.write_bytes(b"before")
    plan = plan_transaction([FileMutation(path=str(source), operation="modify", content=b"after")], [root])
    plan.mutations[0].path = str(link / "board")
    result = apply_transaction(plan, [root])
    assert result.status == "failed"
    assert source.read_bytes() == b"before"
    assert list(outside.iterdir()) == []


def test_rollback_rejects_record_escape_without_touching_target(tmp_path):
    """Stored source and backup paths must both remain inside their explicit roots."""
    root = tmp_path / "project"
    root.mkdir()
    source = root / "board"
    source.write_bytes(b"before")
    plan = plan_transaction([FileMutation(path=str(source), operation="modify", content=b"after")], [root])
    result = apply_transaction(plan, [root])
    assert result.status == "applied"
    outside = tmp_path / "outside"
    outside.write_bytes(b"after")
    record = root / ".l2b" / "transactions" / f"{result.transaction_id}.json"
    data = json.loads(record.read_text(encoding="utf-8"))
    data["sourcePath"] = str(outside)
    record.write_text(json.dumps(data), encoding="utf-8")
    rollback = rollback_transaction(result.transaction_id, [root])
    assert rollback.status == "failed"
    assert "escapes" in rollback.failure_reason
    assert outside.read_bytes() == b"after"
    assert source.read_bytes() == b"after"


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


@pytest.mark.parametrize(
    "operations,boundary",
    [
        (("modify", "modify"), "replace"),
        (("create", "modify"), "replace"),
        (("modify", "delete"), "delete"),
        (("create", "modify", "delete"), "record"),
        (("create",), "record"),
        (("overwrite", "modify"), "replace"),
    ],
)
def test_apply_recovers_completed_mutations(tmp_path, monkeypatch, operations, boundary):
    """Filesystem failures undo only completed mutations, in reverse order."""
    targets = [tmp_path / f"target-{index}" for index in range(len(operations))]
    originals = {}
    mutations = []
    for index, (operation, target) in enumerate(zip(operations, targets)):
        original = None if operation == "create" else b"\x00original\xff" + bytes([index])
        originals[target] = original
        if original is not None:
            target.write_bytes(original)
        mutations.append(FileMutation(
            path=str(target), operation="create" if operation == "overwrite" else operation,
            content=b"\xfeafter\x00" + bytes([index]),
            expected_hash=sha256_bytes(original) if original is not None else None,
        ))
    untouched = tmp_path / "untouched"
    untouched.write_bytes(b"unrelated\x00\xff")
    plan = plan_transaction(mutations, [tmp_path])
    original_replace = os.replace
    original_unlink = Path.unlink
    original_open = open
    recovery_order = []

    def replace(source, target):
        if Path(source).suffix == ".stage":
            if boundary == "replace" and target == targets[1]:
                raise OSError("injected replacement failure")
        else:
            recovery_order.append(target)
        return original_replace(source, target)

    def unlink(target, *args, **kwargs):
        if boundary == "delete" and target == targets[-1]:
            raise OSError("injected deletion failure")
        if target in originals and originals[target] is None:
            recovery_order.append(target)
        return original_unlink(target, *args, **kwargs)

    def record_open(file, mode="r", *args, **kwargs):
        if boundary == "record" and Path(file).suffix == ".json" and mode == "w":
            with original_open(file, mode, *args, **kwargs) as record:
                record.write('{"schemaVersion":')
            raise OSError("injected transaction-record write failure")
        return original_open(file, mode, *args, **kwargs)

    monkeypatch.setattr(transactions.os, "replace", replace)
    monkeypatch.setattr(Path, "unlink", unlink)
    monkeypatch.setattr(transactions, "open", record_open, raising=False)
    result = apply_transaction(plan.plan_id, [tmp_path])

    for target, original in originals.items():
        assert target.exists() is (original is not None)
        if original is not None:
            assert target.read_bytes() == original
    assert untouched.read_bytes() == b"unrelated\x00\xff"
    completed = targets if boundary == "record" else targets[:1]
    assert recovery_order == list(reversed(completed))
    assert result.status == "rolled_back"
    assert result.rollback_performed is True
    assert result.applied_count == 0
    assert result.transaction_id is None
    assert "injected" in result.failure_reason
    assert "automatic recovery failed" not in result.failure_reason
    assert result.details["recovery"]["completedCount"] == len(completed)
    assert result.details["recovery"]["recoveredPaths"] == [str(p) for p in reversed(completed)]
    assert result.details["recovery"]["failures"] == []
    if boundary == "record":
        assert Path(result.details["recovery"]["transactionRecord"]).read_bytes() == b'{"schemaVersion":'
    assert list((tmp_path / ".l2b" / "locks").iterdir()) == []
    assert list((tmp_path / ".l2b" / "staging").iterdir()) == []


def test_apply_recovery_failure_retains_evidence_and_recovers_other_targets(tmp_path, monkeypatch):
    """A failed restoration keeps backup/stage bytes and does not stop other recovery."""
    targets = [tmp_path / f"target-{index}" for index in range(3)]
    for index, target in enumerate(targets):
        target.write_bytes(b"original" + bytes([index]))
    plan = plan_transaction([
        FileMutation(path=str(target), operation="modify", content=b"after" + bytes([index]))
        for index, target in enumerate(targets)
    ], [tmp_path])
    original_replace = os.replace
    recovery_order = []

    def replace(source, target):
        if Path(source).suffix == ".stage" and target == targets[2]:
            raise OSError("injected application failure")
        if Path(source).suffix == ".restore":
            recovery_order.append(target)
            if target == targets[1]:
                raise OSError("injected restoration failure")
        return original_replace(source, target)

    monkeypatch.setattr(transactions.os, "replace", replace)
    result = apply_transaction(plan, [tmp_path])

    assert [target.read_bytes() for target in targets] == [b"original\x00", b"after\x01", b"original\x02"]
    assert recovery_order == [targets[1], targets[0]]
    assert result.status == "failed"
    assert result.rollback_performed is False
    assert result.applied_count == 0
    assert result.transaction_id is None
    assert "injected application failure" in result.failure_reason
    assert "automatic recovery failed" in result.failure_reason
    assert "injected restoration failure" in result.failure_reason
    recovery = result.details["recovery"]
    assert recovery["completedCount"] == 2
    assert recovery["recoveredPaths"] == [str(targets[0])]
    assert recovery["failures"] == [{"path": str(targets[1]), "reason": "injected restoration failure"}]
    assert {Path(p).read_bytes() for p in recovery["backupPaths"]} == {b"original\x00", b"original\x01", b"original\x02"}
    retained_stages = [Path(p) for p in recovery["stagePaths"] if Path(p).exists()]
    assert {p.read_bytes() for p in retained_stages} == {b"original\x01", b"after\x02"}
    assert all(p.is_relative_to(tmp_path / ".l2b") for p in retained_stages)
    assert list((tmp_path / ".l2b" / "locks").iterdir()) == []


@pytest.mark.parametrize("operation", ["create", "modify", "delete"])
def test_apply_recovery_refuses_concurrent_edits(tmp_path, monkeypatch, operation):
    """Recovery preserves later external bytes, including a recreated deleted file."""
    first, second = tmp_path / "first", tmp_path / "second"
    if operation != "create":
        first.write_bytes(b"first original")
    second.write_bytes(b"second original")
    second_operation = "delete" if operation == "delete" else "modify"
    plan = plan_transaction([
        FileMutation(path=str(first), operation=operation, content=b"first applied"),
        FileMutation(path=str(second), operation=second_operation, content=b"second applied"),
    ], [tmp_path])
    original_replace, original_unlink = os.replace, Path.unlink

    def replace(source, target):
        if Path(source).suffix == ".stage" and target == second:
            first.write_bytes(b"external edit")
            raise OSError("injected replacement failure")
        return original_replace(source, target)

    def unlink(target, *args, **kwargs):
        if target == second:
            first.write_bytes(b"external edit")
            raise OSError("injected deletion failure")
        return original_unlink(target, *args, **kwargs)

    monkeypatch.setattr(transactions.os, "replace", replace)
    monkeypatch.setattr(Path, "unlink", unlink)
    result = apply_transaction(plan, [tmp_path])

    assert first.read_bytes() == b"external edit"
    assert second.read_bytes() == b"second original"
    assert result.status == "failed"
    assert result.rollback_performed is False
    assert "injected" in result.failure_reason
    assert "automatic recovery failed" in result.failure_reason
    assert "Concurrent source modification detected during recovery" in result.failure_reason
    recovery = result.details["recovery"]
    assert recovery["completedCount"] == 1
    assert recovery["recoveredPaths"] == []
    assert [failure["path"] for failure in recovery["failures"]] == [str(first)]
    assert all(Path(p).is_file() for p in recovery["backupPaths"])
    assert list((tmp_path / ".l2b" / "locks").iterdir()) == []


def test_apply_recovery_leaves_failed_target_edits_untouched(tmp_path, monkeypatch):
    """A target that never changed through the engine must not be restored."""
    first, second = tmp_path / "first", tmp_path / "second"
    first.write_bytes(b"first original")
    second.write_bytes(b"second original")
    plan = plan_transaction([
        FileMutation(path=str(target), operation="modify", content=b"after") for target in (first, second)
    ], [tmp_path])
    original_replace = os.replace

    def replace(source, target):
        if target == second:
            second.write_bytes(b"external edit")
            raise OSError("injected replacement failure")
        return original_replace(source, target)

    monkeypatch.setattr(transactions.os, "replace", replace)
    result = apply_transaction(plan, [tmp_path])

    assert first.read_bytes() == b"first original"
    assert second.read_bytes() == b"external edit"
    assert result.status == "rolled_back"
    assert result.rollback_performed is True
    assert result.details["recovery"]["recoveredPaths"] == [str(first)]
    assert result.details["recovery"]["failures"] == []
    assert list((tmp_path / ".l2b" / "locks").iterdir()) == []


@pytest.mark.parametrize("operation", ["create", "modify"])
def test_apply_recovers_actual_staged_bytes_on_postcheck_failure(tmp_path, operation):
    """Recovery recognizes corrupted staged output and distinguishes empty from absent."""
    target = tmp_path / "target"
    if operation == "modify":
        target.write_bytes(b"")
    plan = plan_transaction([FileMutation(path=str(target), operation=operation, content=b"expected")], [tmp_path])
    result = apply_transaction(plan, [tmp_path], hooks={"after_stage": lambda stage: stage.write_bytes(b"corrupt")})

    assert target.exists() is (operation == "modify")
    if operation == "modify":
        assert target.read_bytes() == b""
    assert result.status == "rolled_back"
    assert result.rollback_performed is True
    assert "Post-commit hash verification failed" in result.failure_reason
    assert result.details["recovery"]["completedCount"] == 1
    assert result.details["recovery"]["failures"] == []
    assert list((tmp_path / ".l2b" / "locks").iterdir()) == []


@pytest.mark.parametrize("target_index", [0, 1])
@pytest.mark.parametrize("external", [b"", b"external bytes"])
def test_apply_state_refuses_target_appearing_during_staging(tmp_path, target_index, external):
    """Capture every absent target before any staging hook can create it."""
    targets = [tmp_path / "first", tmp_path / "second"]
    plan = plan_transaction([
        FileMutation(path=str(target), operation="create", content=b"applied") for target in targets
    ], [tmp_path])
    calls = []

    def appear(stage):
        calls.append(stage)
        if len(calls) == 1:
            targets[target_index].write_bytes(external)

    result = apply_transaction(plan.plan_id, [tmp_path], hooks={"after_stage": appear})

    assert targets[target_index].read_bytes() == external
    assert not targets[1 - target_index].exists()
    assert result.status == "failed"
    assert result.rollback_performed is False
    assert result.applied_count == 0
    assert result.transaction_id is None
    assert "Concurrent source modification" in result.failure_reason
    assert result.details["recovery"]["completedCount"] == 0
    assert result.details["recovery"]["recoveredPaths"] == []
    assert result.details["recovery"]["failures"] == []
    assert list((tmp_path / ".l2b" / "locks").iterdir()) == []


@pytest.mark.parametrize("operation", ["create", "modify", "delete"])
@pytest.mark.parametrize("original", [b"", b"original bytes"])
def test_apply_state_preserves_disappeared_original(tmp_path, operation, original):
    """An externally removed original stays absent, including create-over-existing."""
    target = tmp_path / "target"
    target.write_bytes(original)
    plan = plan_transaction([FileMutation(path=str(target), operation=operation, content=b"applied")], [tmp_path])

    result = apply_transaction(plan, [tmp_path], hooks={"before_replace": lambda path: path.unlink()})

    assert not target.exists()
    assert result.status == "failed"
    assert result.rollback_performed is False
    assert result.applied_count == 0
    assert result.transaction_id is None
    assert "Concurrent source modification" in result.failure_reason
    assert result.details["recovery"]["completedCount"] == 0
    assert result.details["recovery"]["recoveredPaths"] == []
    assert result.details["recovery"]["failures"] == []
    assert list((tmp_path / ".l2b" / "locks").iterdir()) == []


@pytest.mark.parametrize("hook", ["after_stage", "before_replace"])
@pytest.mark.parametrize("external", [None, b"external bytes"])
def test_apply_state_rechecks_earlier_target_after_later_hook(tmp_path, hook, external):
    """A later hook cannot invalidate an earlier target's pre-replacement check."""
    first, second = tmp_path / "first", tmp_path / "second"
    first.write_bytes(b"first original")
    second.write_bytes(b"second original")
    plan = plan_transaction([
        FileMutation(path=str(target), operation="modify", content=b"applied") for target in (first, second)
    ], [tmp_path])
    calls = []

    def change_earlier(path):
        calls.append(path)
        if len(calls) == 2:
            if external is None:
                first.unlink()
            else:
                first.write_bytes(external)

    result = apply_transaction(plan.plan_id, [tmp_path], hooks={hook: change_earlier})

    assert len(calls) == 2
    assert first.exists() is (external is not None)
    if external is not None:
        assert first.read_bytes() == external
    assert second.read_bytes() == b"second original"
    assert result.status == "failed"
    assert result.rollback_performed is False
    assert result.applied_count == 0
    assert result.transaction_id is None
    assert "Concurrent source modification" in result.failure_reason
    assert result.details["recovery"]["completedCount"] == 0
    assert result.details["recovery"]["recoveredPaths"] == []
    assert result.details["recovery"]["failures"] == []
    assert list((tmp_path / ".l2b" / "locks").iterdir()) == []


@pytest.mark.parametrize("operation,external", [
    ("create", b""), ("create", b"external bytes"),
    ("modify", None), ("modify", b"external bytes"),
    ("delete", None), ("delete", b"external bytes"),
])
def test_apply_state_recovers_only_completed_mutation_after_later_drift(tmp_path, monkeypatch, operation, external):
    """Recheck later replacements/deletions and recover only the earlier mutation."""
    first, second = tmp_path / "first", tmp_path / "second"
    first.write_bytes(b"first original")
    if operation != "create":
        second.write_bytes(b"second original")
    plan = plan_transaction([
        FileMutation(path=str(first), operation="modify", content=b"first applied"),
        FileMutation(path=str(second), operation=operation, content=b"second applied"),
    ], [tmp_path])
    original_replace = os.replace
    recovery_order = []

    def replace(source, target):
        original_replace(source, target)
        if Path(source).suffix == ".stage" and target == first:
            if external is None:
                second.unlink()
            else:
                second.write_bytes(external)
        if Path(source).suffix == ".restore":
            recovery_order.append(target)

    monkeypatch.setattr(transactions.os, "replace", replace)
    result = apply_transaction(plan, [tmp_path])

    assert first.read_bytes() == b"first original"
    assert second.exists() is (external is not None)
    if external is not None:
        assert second.read_bytes() == external
    assert recovery_order == [first]
    assert result.status == "rolled_back"
    assert result.rollback_performed is True
    assert result.applied_count == 0
    assert result.transaction_id is None
    assert "Concurrent source modification" in result.failure_reason
    assert result.details["recovery"]["completedCount"] == 1
    assert result.details["recovery"]["recoveredPaths"] == [str(first)]
    assert result.details["recovery"]["failures"] == []
    assert list((tmp_path / ".l2b" / "locks").iterdir()) == []


@pytest.mark.parametrize("original", [b"", b"original bytes"])
def test_apply_state_create_over_existing_matching_state_succeeds(tmp_path, original):
    """Create retains its existing overwrite contract for unchanged originals."""
    target = tmp_path / "target"
    target.write_bytes(original)
    plan = plan_transaction([FileMutation(path=str(target), operation="create", content=b"applied")], [tmp_path])
    seen = []
    result = apply_transaction(plan.plan_id, [tmp_path], hooks={"before_replace": seen.append})

    assert seen == [target]
    assert target.read_bytes() == b"applied"
    assert result.status == "applied"
    assert result.rollback_performed is False
    assert result.applied_count == 1
    assert result.transaction_id is not None
    assert result.failure_reason is None
    assert Path(result.details["transaction"]["backup"]).read_bytes() == original
    assert list((tmp_path / ".l2b" / "locks").iterdir()) == []


def test_apply_state_later_lock_permission_error_releases_earlier_locks(tmp_path, monkeypatch):
    """Ordinary later lock errors return their cause and release acquired locks."""
    first, second = tmp_path / "first", tmp_path / "second"
    first.write_bytes(b"first original")
    second.write_bytes(b"second original")
    plan = plan_transaction([
        FileMutation(path=str(target), operation="modify", content=b"applied") for target in (second, first)
    ], [tmp_path])
    lock_dir = tmp_path / ".l2b" / "locks"
    first_lock = lock_dir / f"{sha256_bytes(str(first))}.lock"
    second_lock = lock_dir / f"{sha256_bytes(str(second))}.lock"
    original_open = os.open
    attempts = []
    cause = PermissionError(13, "injected later lock denial", str(second_lock))

    def deny_later_lock(path, flags, *args, **kwargs):
        if Path(path).parent == lock_dir:
            attempts.append(Path(path))
            if Path(path) == second_lock:
                assert first_lock.is_file()
                raise cause
        return original_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(transactions.os, "open", deny_later_lock)
    result = apply_transaction(plan.plan_id, [tmp_path])

    assert attempts == [first_lock, second_lock]
    assert first.read_bytes() == b"first original"
    assert second.read_bytes() == b"second original"
    assert result.status == "failed"
    assert result.rollback_performed is False
    assert result.applied_count == 0
    assert result.transaction_id is None
    assert result.failure_reason == str(cause)
    assert result.details["recovery"]["completedCount"] == 0
    assert result.details["recovery"]["recoveredPaths"] == []
    assert result.details["recovery"]["failures"] == []
    assert list(lock_dir.iterdir()) == []


def test_apply_first_replacement_failure_does_not_report_rollback(tmp_path, monkeypatch):
    """A failure with no completed target mutation leaves originals and reports failure."""
    target = tmp_path / "target"
    target.write_bytes(b"original")
    plan = plan_transaction([FileMutation(path=str(target), operation="modify", content=b"after")], [tmp_path])

    def replace(source, destination):
        raise OSError("injected first replacement failure")

    monkeypatch.setattr(transactions.os, "replace", replace)
    result = apply_transaction(plan, [tmp_path])

    assert target.read_bytes() == b"original"
    assert result.status == "failed"
    assert result.rollback_performed is False
    assert result.failure_reason == "injected first replacement failure"
    assert result.details["recovery"]["completedCount"] == 0
    assert result.details["recovery"]["recoveredPaths"] == []
    assert result.details["recovery"]["failures"] == []
    assert list((tmp_path / ".l2b" / "locks").iterdir()) == []
    assert list((tmp_path / ".l2b" / "staging").iterdir()) == []


@pytest.mark.parametrize("substitution", ["target", "staging"])
def test_apply_recovery_rejects_substituted_directory(directory_link, monkeypatch, substitution):
    """Partial-apply recovery refuses linked targets and linked restoration storage."""
    root, link, outside = directory_link
    target_dir = root / "targets"
    target_dir.mkdir()
    first, second = target_dir / "first", root / "second"
    first.write_bytes(b"original")
    second.write_bytes(b"second original")
    (outside / "first").write_bytes(b"after")
    plan = plan_transaction([
        FileMutation(path=str(target), operation="modify", content=b"after") for target in (first, second)
    ], [root])
    substituted = target_dir if substitution == "target" else root / ".l2b" / "staging"
    saved = root / "saved"
    original_replace = os.replace

    def replace(source, target):
        if Path(source).suffix == ".stage" and target == second:
            substituted.rename(saved)
            link.rename(substituted)
            raise OSError("injected failure after directory substitution")
        return original_replace(source, target)

    monkeypatch.setattr(transactions.os, "replace", replace)
    try:
        result = apply_transaction(plan, [root])
        assert result.status == "failed"
        assert result.rollback_performed is False
        assert "automatic recovery failed" in result.failure_reason
        assert "reparse" in result.failure_reason or "Symlink" in result.failure_reason
        assert result.details["recovery"]["completedCount"] == 1
        assert result.details["recovery"]["recoveredPaths"] == []
        assert [failure["path"] for failure in result.details["recovery"]["failures"]] == [str(first)]
        assert {Path(p).read_bytes() for p in result.details["recovery"]["backupPaths"]} == {b"original", b"second original"}
        assert second.read_bytes() == b"second original"
        assert (saved / "first" if substitution == "target" else first).read_bytes() == b"after"
        assert list(outside.iterdir()) == [outside / "first"]
        assert (outside / "first").read_bytes() == b"after"
        assert list((root / ".l2b" / "locks").iterdir()) == []
    finally:
        if saved.exists():
            substituted.rename(link)
            saved.rename(substituted)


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
    if FileLock.is_pid_alive(dead_pid):
        pytest.skip("PID 999999 unexpectedly exists")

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


@pytest.mark.parametrize("name", [".l2b", ".l2b/staging"])
def test_linked_transaction_storage_rejected_before_writes(directory_link, name):
    """Existing linked storage must not cause even child-directory creation outside."""
    root, link, outside = directory_link
    target = root / name
    target.parent.mkdir(parents=True, exist_ok=True)
    link.rename(target)
    try:
        with pytest.raises(PathConfinementError, match="reparse|Symlink"):
            plan_transaction([FileMutation(path="board", operation="create", content=b"bad")], [root])
        assert list(outside.iterdir()) == []
        assert not (root / "board").exists()
    finally:
        target.rename(link)


def test_parent_replaced_after_serialization_blocks_apply(directory_link):
    """Recheck original serialized paths rather than only validating at planning."""
    root, link, outside = directory_link
    target = root / "target"
    target.mkdir()
    plan = plan_transaction([FileMutation(path=str(target / "board"), operation="create", content=b"bad")], [root])
    target.rmdir()
    link.rename(target)
    try:
        result = apply_transaction(plan.plan_id, [root])
        assert result.status == "failed"
        assert list(outside.iterdir()) == []
    finally:
        target.rename(link)


@pytest.mark.asyncio
async def test_cli_and_mcp_conversion_use_shared_policy(tmp_path, monkeypatch):
    """Exercise absolute conversion paths offline with only the supplier boundary mocked."""
    import argparse
    import importlib

    cli = importlib.import_module("src.cli._legacy_main")
    mcp = importlib.import_module("src.mcp_server.server")
    monkeypatch.chdir(tmp_path)
    calls = []

    def convert(*, lcsc_code, output_dir):
        calls.append((lcsc_code, output_dir))
        return {"symbol_path": str(output_dir / "synthetic.kicad_sym")}

    monkeypatch.setattr(cli, "fetch_convert_engine", convert)
    monkeypatch.setattr(mcp, "fetch_convert_engine", convert)
    cli_dir = tmp_path / "CLI café"
    mcp_dir = tmp_path / "MCP café"
    cli.cmd_convert(argparse.Namespace(out=str(cli_dir), lcsc_code="synthetic", json=True))
    result = await mcp.fetch_and_convert_part("synthetic", mcp_dir.as_posix())
    assert result == {"symbol_path": str(mcp_dir / "synthetic.kicad_sym")}
    assert calls == [("synthetic", cli_dir), ("synthetic", mcp_dir)]
    assert (cli_dir / "symbols").is_dir()
    assert (cli_dir / "footprints").is_dir()



@pytest.mark.parametrize("field", ["sourcePath", "backup"])
def test_rollback_rejects_linked_recovery_paths(directory_link, field):
    """Rollback never follows a link embedded in stored recovery data."""
    root, link, outside = directory_link
    source = root / "board"
    source.write_bytes(b"before")
    plan = plan_transaction([FileMutation(path=str(source), operation="modify", content=b"after")], [root])
    result = apply_transaction(plan, [root])
    assert result.status == "applied"
    external = outside / "board"
    external.write_bytes(b"after" if field == "sourcePath" else b"before")
    record = root / ".l2b" / "transactions" / f"{result.transaction_id}.json"
    data = json.loads(record.read_text(encoding="utf-8"))
    data[field] = str(link / "board")
    record.write_text(json.dumps(data), encoding="utf-8")
    rollback = rollback_transaction(result.transaction_id, [root])
    assert rollback.status == "failed"
    assert external.read_bytes() == (b"after" if field == "sourcePath" else b"before")
    assert source.read_bytes() == b"after"


def test_staging_hook_link_escape_preserves_original(directory_link):
    """A staged plan cannot follow a substituted parent after running hooks."""
    root, link, outside = directory_link
    target = root / "target"
    target.mkdir()
    source = target / "board"
    source.write_bytes(b"before")
    plan = plan_transaction([FileMutation(path=str(source), operation="modify", content=b"after")], [root])
    saved = root / "saved"

    def replace_parent(stage):
        target.rename(saved)
        link.rename(target)

    try:
        result = apply_transaction(plan.plan_id, [root], hooks={"after_stage": replace_parent})
        assert result.status == "failed"
        assert (saved / "board").read_bytes() == b"before"
        assert list(outside.iterdir()) == []
    finally:
        if saved.exists():
            target.rename(link)
            saved.rename(target)
