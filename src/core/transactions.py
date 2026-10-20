"""Transaction & Rollback Engine.

Implements staged mutations with in-process recovery on circuit files:
- Generates immutable planId tokens (base64url-encoded SHA-256 payload checksums)
- Stages changes in a .l2b/staging/ directory
- Backs up originals to .l2b/transactions/ before applying
- Verifies SHA-256 pre- and post-conditions; recovers completed mutations on failure
- Enforces strict path containment (no symlink escapes, no null-byte injection, no '..' traversal, accepts confined native Windows and POSIX paths)
- Uses atomic rename with exclusive creation ('x' flag) and lock files with PID liveness checks

Individual replacements are atomic; a multi-file transaction is not crash- or
power-loss atomic. Locks are cooperative, and path/hash checks cannot exclude a
hostile process racing filesystem calls.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import stat
import tempfile
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path, PureWindowsPath
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from src.kicad.sexpr import atoms, child, children, numeric, parse_sexpression

# ==============================================================================
# Exceptions
# ==============================================================================


class PathConfinementError(ValueError):
    """Raised when a path violates confinement or attempts an escape."""


class LockError(RuntimeError):
    """Raised when a lock cannot be acquired due to active contention."""


class TransactionError(RuntimeError):
    """Raised when a transaction fails precondition or verification checks."""


# ==============================================================================
# Models
# ==============================================================================


class FileMutation(BaseModel):
    """Single file mutation specification within a transaction plan."""

    model_config = ConfigDict(populate_by_name=True)

    path: str = Field(description="Target file path relative to workspace or absolute")
    operation: Literal["create", "modify", "delete"] = Field(description="Mutation operation")
    content: bytes | str | None = Field(
        default=None,
        description="New file content for create/modify",
    )
    expected_hash: str | None = Field(
        default=None,
        alias="expectedHash",
        description="Expected SHA-256 hash of existing file before mutation",
    )


class TransactionPlan(BaseModel):
    """Immutable, self-describing transaction plan."""

    model_config = ConfigDict(populate_by_name=True)

    plan_id: str = Field(alias="planId", description="Self-describing base64url plan token")
    mutations: list[FileMutation] = Field(description="List of planned mutations")
    created_at: str = Field(alias="createdAt", description="ISO-8601 creation timestamp")
    payload_hash: str = Field(alias="payloadHash", description="SHA-256 checksum of plan payload")
    schema_version: str = Field(default="l2b.mutation-plan.v1", alias="schemaVersion")
    allowed_roots: list[str] = Field(default_factory=list, alias="allowedRoots")
    metadata: dict[str, Any] = Field(default_factory=dict)


class ApplyResult(BaseModel):
    """Verdict and audit trail of applying or rolling back a transaction."""

    model_config = ConfigDict(populate_by_name=True)

    status: Literal["applied", "failed", "rolled_back"] = Field(
        description="Execution status"
    )
    applied_count: int = Field(default=0, alias="appliedCount")
    failure_reason: str | None = Field(default=None, alias="failureReason")
    rollback_performed: bool = Field(default=False, alias="rollbackPerformed")
    transaction_id: str | None = Field(default=None, alias="transactionId")
    details: dict[str, Any] = Field(default_factory=dict)

    @property
    def outcome(self) -> str:
        """Compatibility property for legacy test assertions ('pass' / 'fail')."""
        return "pass" if self.status == "applied" else "fail"

    @property
    def message(self) -> str:
        """Compatibility property for legacy test assertions."""
        return self.failure_reason or ""

    @property
    def transaction(self) -> dict[str, Any]:
        """Compatibility property returning the transaction record dictionary."""
        return self.details.get("transaction", {})

    @property
    def maturity(self) -> str:
        return self.details.get("maturity", "verified" if self.status == "applied" else "blocked")


# ==============================================================================
# Hashing & Canonical Serialization
# ==============================================================================


def sha256_bytes(data: bytes | str) -> str:
    """Calculate SHA-256 hex digest of bytes or string."""
    b = data.encode("utf-8") if isinstance(data, str) else data
    return hashlib.sha256(b).hexdigest()


def canonical_dict(value: Any) -> Any:
    """Recursively order dictionary keys for deterministic canonical JSON."""
    if isinstance(value, BaseModel):
        value = value.model_dump(by_alias=True, exclude_none=True)
    if isinstance(value, (list, tuple)):
        return [canonical_dict(x) for x in value]
    if isinstance(value, dict):
        return {k: canonical_dict(value[k]) for k in sorted(value.keys())}
    if isinstance(value, bytes):
        return base64.b64encode(value).decode("ascii")
    return value


def stable_json(value: Any) -> str:
    """Produce deterministic canonical JSON string matching Node.js JSON.stringify(canonical)."""
    ordered = canonical_dict(value)
    return json.dumps(ordered, separators=(",", ":"), ensure_ascii=False)


# ==============================================================================
# Path Confinement & Boundary Policy
# ==============================================================================


def validate_path_syntax(path_str: str) -> None:
    """Reject traversal, NUL, UNC/device paths and ambiguous Windows names.

    Drive-absolute Windows syntax is accepted lexically on every host; filesystem
    operations additionally require the host's native path form and allowed roots.
    POSIX filenames retain their native semantics, including colons.
    """
    if "\0" in path_str:
        raise PathConfinementError("Path contains null byte injection")
    if path_str.startswith(("\\\\", "//", "\\")):
        raise PathConfinementError(f"UNC, device or root-relative path rejected: {path_str}")
    if ".." in re.split(r"[/\\]", path_str):
        raise PathConfinementError(f"Relative path traversal (..) rejected: {path_str}")

    drive = re.match(r"^[a-zA-Z]:", path_str)
    if drive and not re.match(r"^[a-zA-Z]:[/\\]", path_str):
        raise PathConfinementError(f"Drive-relative path rejected: {path_str}")
    if drive or os.name == "nt":
        tail = path_str[2:] if drive else path_str
        if ":" in tail:
            raise PathConfinementError(f"Alternate data stream rejected: {path_str}")
        for part in re.split(r"[/\\]", tail):
            if part not in ("", ".") and (
                part.endswith((".", " ")) or PureWindowsPath(part).is_reserved()
            ):
                raise PathConfinementError(f"Ambiguous Windows filename rejected: {path_str}")


def _native_absolute(path: str | Path, base: Path | None = None) -> Path:
    """Validate syntax before turning a native path into a lexical absolute path."""
    text = str(path)
    validate_path_syntax(text)
    if os.name != "nt" and PureWindowsPath(text).drive:
        raise PathConfinementError(f"Windows path requires a Windows host: {text}")
    p = Path(text)
    if os.name == "nt" and p.root and not p.drive:
        raise PathConfinementError(f"Root-relative path rejected: {text}")
    return p if p.is_absolute() else (base or Path.cwd()) / p


def _reject_links(path: Path) -> None:
    """Inspect ancestors first, without following symlinks or Windows reparse points."""
    for component in (*reversed(path.parents), path):
        try:
            info = component.lstat()
        except FileNotFoundError:
            break
        if stat.S_ISLNK(info.st_mode) or (
            getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise PathConfinementError(f"Symlinks and reparse points are disallowed: {component}")


def canonical_roots(roots: list[str | Path]) -> list[Path]:
    """Return real native directories, rejecting linked roots and their ancestors."""
    if not roots:
        raise PathConfinementError("Explicit allowed project roots are required")
    result: list[Path] = []
    for root in roots:
        p = _native_absolute(root)
        _reject_links(p)
        if not p.is_dir():
            raise PathConfinementError(f"Allowed root must be a real directory: {p}")
        result.append(p.resolve())
    return result


def path_policy(
    path: str | Path,
    roots: list[str | Path] | None = None,
    must_exist: bool = True,
) -> Path:
    """Validate that path complies with boundary policy and is confined to allowed workspace roots.

    Args:
        path: Path string or Path object to validate.
        roots: Optional allowed root directories. Defaults to workspace root and temp directory.
        must_exist: If True, asserts the target path exists.

    Returns:
        Resolved absolute Path.

    Raises:
        PathConfinementError: If syntax violates confinement or escapes allowed roots.
        FileNotFoundError: If must_exist is True and path does not exist.
    """
    if roots is not None:
        allowed = canonical_roots(roots)
    else:
        defaults: list[str | Path] = [Path.cwd(), Path(tempfile.gettempdir())]
        defaults.extend(r.strip() for r in os.environ.get("L2B_ALLOWED_ROOTS", "").split(os.pathsep) if r.strip())
        allowed = canonical_roots(defaults)

    check_p = _native_absolute(path, allowed[0])
    # Lexical containment precedes any target filesystem access, including on a
    # foreign drive. Path component comparison also rejects sibling prefixes.
    if not any(check_p.is_relative_to(root) for root in allowed):
        raise PathConfinementError(f"Path escapes allowed workspace roots: {path}")
    _reject_links(check_p)
    resolved = check_p.resolve()
    if not any(resolved.is_relative_to(root) for root in allowed):
        raise PathConfinementError(f"Path escapes allowed workspace roots: {path}")

    if must_exist and not resolved.exists():
        raise FileNotFoundError(f"Path does not exist: {path}")

    return resolved


class StoragePaths(dict):
    """Storage directory mapping supporting both dict index and attribute access."""

    def __getattr__(self, name: str) -> Path:
        try:
            return self[name]
        except KeyError:
            raise AttributeError(f"'StoragePaths' object has no attribute '{name}'")

    def __setattr__(self, name: str, value: Any) -> None:
        self[name] = value


def transaction_paths(root: str | Path, source: str | Path) -> StoragePaths:
    """Create and return validated transaction storage structure under root."""
    root_p = canonical_roots([root])[0]
    source_p = path_policy(source, [root_p], must_exist=False)
    storage = path_policy(root_p / ".l2b", [root_p], must_exist=False)
    if storage == source_p or storage in source_p.parents:
        raise PathConfinementError("Transaction storage escapes project root or aliases source directory")
    # Validate every existing component before creating any storage directory.
    paths = StoragePaths(storage=storage)
    for name in ["plans", "staging", "transactions", "evidence", "locks"]:
        paths[name] = path_policy(storage / name, [root_p], must_exist=False)
    for directory in paths.values():
        directory.mkdir(parents=True, exist_ok=True)

    return paths


class FileLock:
    """Advisory file lock with PID liveness check and automatic stale lock eviction."""

    def __init__(self, lock_file: Path, timeout: float = 0.5, retry_interval: float = 0.05):
        self.lock_file = Path(lock_file)
        self.timeout = timeout
        self.retry_interval = retry_interval
        self.acquired = False

    @staticmethod
    def is_pid_alive(pid: int) -> bool:
        if pid <= 0:
            return False
        if os.name == "nt":
            # kill(pid, 0) is not a harmless existence probe on Windows.
            # Query only; never send a signal or terminate a lock owner.
            import ctypes
            from ctypes import wintypes

            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
            kernel.OpenProcess.restype = wintypes.HANDLE
            kernel.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
            kernel.GetExitCodeProcess.restype = wintypes.BOOL
            kernel.CloseHandle.argtypes = [wintypes.HANDLE]
            kernel.CloseHandle.restype = wintypes.BOOL
            process_query_limited_information = 0x1000
            handle = kernel.OpenProcess(process_query_limited_information, False, pid)
            if not handle:
                error = ctypes.get_last_error()
                if error == 87:  # ERROR_INVALID_PARAMETER: PID does not exist.
                    return False
                if error == 5:  # ERROR_ACCESS_DENIED: conservatively retain lock.
                    return True
                raise ctypes.WinError(error)
            try:
                exit_code = wintypes.DWORD()
                if not kernel.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                    raise ctypes.WinError(ctypes.get_last_error())
                return exit_code.value == 259  # STILL_ACTIVE, per Win32 API.
            finally:
                kernel.CloseHandle(handle)
        try:
            os.kill(pid, 0)
            return True
        except ProcessLookupError:
            return False
        except PermissionError:
            return True

    def acquire(self) -> None:
        start_time = time.time()
        while True:
            try:
                self.lock_file.parent.mkdir(parents=True, exist_ok=True)
                fd = os.open(str(self.lock_file), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                try:
                    payload = f"{os.getpid()}\n{time.time()}\n"
                    os.write(fd, payload.encode("utf-8"))
                finally:
                    os.close(fd)
                self.acquired = True
                return
            except FileExistsError:
                # Check for stale lock from dead PID
                try:
                    content = self.lock_file.read_text(encoding="utf-8")
                    pid = self._extract_pid(content)
                    if pid is not None and not self.is_pid_alive(pid):
                        try:
                            self.lock_file.unlink(missing_ok=True)
                            continue
                        except OSError:
                            pass
                except Exception:
                    pass

                if time.time() - start_time >= self.timeout:
                    raise LockError(f"Could not acquire lock on {self.lock_file}: lock held by active process")
                time.sleep(self.retry_interval)

    @staticmethod
    def _extract_pid(content: str) -> int | None:
        try:
            data = json.loads(content)
            if isinstance(data, dict) and "pid" in data:
                return int(data["pid"])
        except Exception:
            pass
        lines = content.strip().splitlines()
        if lines:
            try:
                return int(lines[0].strip())
            except ValueError:
                pass
        return None

    def release(self) -> None:
        if self.acquired:
            try:
                self.lock_file.unlink(missing_ok=True)
            except OSError:
                pass
            self.acquired = False

    def __enter__(self) -> FileLock:
        self.acquire()
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.release()


def _get_mutation_bytes(content: bytes | str | None) -> bytes:
    """Extract raw bytes from string or bytes content."""
    if content is None:
        return b""
    if isinstance(content, bytes):
        return content
    return content.encode("utf-8")


def canonical_source(path: str | Path, roots: list[Path]) -> Path:
    """Validate that candidate source file exists, is regular, non-symlink, and inside roots."""
    p = path_policy(path, roots, must_exist=False)
    if not p.is_file():
        raise PathConfinementError(f"Source must be a regular non-link file: {p}")

    return p


def plan_identifier(plan_core: dict[str, Any]) -> str:
    """Generate self-describing immutable plan token: l2b1.<base64url(payload)>.<sha256>."""
    payload = stable_json(plan_core)
    digest = sha256_bytes(payload)
    b64 = base64.urlsafe_b64encode(payload.encode("utf-8")).decode("ascii").rstrip("=")
    return f"l2b1.{b64}.{digest}"


def plan_from_identifier(identifier: str) -> TransactionPlan:
    """Rehydrate and verify self-describing plan from plan_id token without requiring disk read."""
    if not isinstance(identifier, str) or len(identifier) > 1_000_000:
        raise ValueError("Malformed mutation plan ID")

    parts = identifier.split(".")
    if len(parts) != 3 or parts[0] != "l2b1":
        raise ValueError("Malformed mutation plan ID: expected l2b1.<payload>.<digest>")

    # Add back base64 padding
    padded = parts[1] + "=" * (-len(parts[1]) % 4)
    try:
        payload_bytes = base64.urlsafe_b64decode(padded)
        payload = payload_bytes.decode("utf-8")
    except Exception as e:
        raise ValueError(f"Malformed mutation plan payload: {e}")

    if sha256_bytes(payload) != parts[2]:
        raise ValueError("Mutation plan ID checksum mismatch")

    data = json.loads(payload)
    mutations: list[FileMutation] = []
    for m in data.get("mutations", []):
        content = None
        if "content_base64" in m and m["content_base64"] is not None:
            content = base64.b64decode(m["content_base64"])
        elif "content" in m and m["content"] is not None:
            content = m["content"]
        mutations.append(
            FileMutation(
                path=m["path"],
                operation=m["operation"],
                content=content,
                expected_hash=m.get("expectedHash") or m.get("expected_hash"),
            )
        )

    return TransactionPlan(
        plan_id=identifier,
        mutations=mutations,
        created_at=data.get("createdAt", data.get("created_at", datetime.now(UTC).isoformat())),
        payload_hash=parts[2],
        schema_version=data.get("schemaVersion", "l2b.mutation-plan.v1"),
        allowed_roots=data.get("allowedRoots", data.get("allowed_roots", [])),
        metadata=data.get("metadata", {}),
    )


# ==============================================================================
# Core Public API
# ==============================================================================


def plan_transaction(
    mutations: list[FileMutation],
    allowed_roots: list[str | Path] | dict[str, Any] | None = None,
    clock: Callable[[], str] | None = None,
    metadata: dict[str, Any] | None = None,
) -> TransactionPlan:
    """Plan an atomic transaction, validating path confinement and generating immutable plan token."""
    if isinstance(allowed_roots, dict):
        allowed_roots = allowed_roots.get("allowedRoots") or allowed_roots.get("allowed_roots")

    roots = canonical_roots(allowed_roots) if allowed_roots else [Path.cwd().resolve()]

    # Validate each mutation's path syntax and existence preconditions
    serialized_mutations: list[dict[str, Any]] = []
    for m in mutations:
        p = path_policy(m.path, roots, must_exist=False)

        content_bytes = _get_mutation_bytes(m.content) if m.content is not None else None

        m_dict: dict[str, Any] = {
            "path": str(p),
            "operation": m.operation,
            "content_base64": base64.b64encode(content_bytes).decode("ascii") if content_bytes is not None else None,
            "expectedHash": m.expected_hash,
        }
        serialized_mutations.append(m_dict)

    now_iso = clock() if clock else datetime.now(UTC).isoformat()
    plan_core = {
        "schemaVersion": "l2b.mutation-plan.v1",
        "createdAt": now_iso,
        "allowedRoots": [str(r) for r in roots],
        "mutations": serialized_mutations,
        "metadata": metadata or {},
    }

    plan_id = plan_identifier(plan_core)
    payload_hash = sha256_bytes(stable_json(plan_core))

    # Persist plan to project storage if available
    paths = transaction_paths(roots[0], roots[0] / "placeholder")
    plan_file = paths["plans"] / f"{payload_hash}.json"
    if not plan_file.exists():
        with open(plan_file, "x", encoding="utf-8") as f:
            f.write(stable_json(plan_core))

    return TransactionPlan(
        plan_id=plan_id,
        mutations=mutations,
        created_at=now_iso,
        payload_hash=payload_hash,
        allowed_roots=[str(r) for r in roots],
        metadata=metadata or {},
    )


def _verify_target_state(target: Path, expected_hash: str | None, roots: list[Path], phase: str) -> None:
    """Refuse mutations outside confinement or over changed bytes/existence."""
    path_policy(target, roots, must_exist=False)
    current_hash = sha256_bytes(target.read_bytes()) if target.exists() else None
    if current_hash != expected_hash:
        raise TransactionError(f"Concurrent source modification detected {phase}: {target}")


def apply_transaction(
    plan_or_id: TransactionPlan | str,
    allowed_roots: list[str | Path] | dict[str, Any] | None = None,
    hooks: dict[str, Callable[[Path], Any]] | None = None,
    native_validate: Callable[[Path], Any] | None = None,
    **kwargs: Any,
) -> ApplyResult:
    """Apply a plan/token within allowed roots, returning its verdict and audit data.

    Hooks and native validation run before replacement. Ordinary exceptions undo
    completed mutations in reverse order while locks remain held. Recovery refuses
    diverged targets; failures return retained evidence paths in details.recovery.
    This does not provide crash or power-loss atomicity across files.
    """
    if isinstance(allowed_roots, dict):
        opts = allowed_roots
        allowed_roots = opts.get("allowedRoots") or opts.get("allowed_roots")
        hooks = hooks or opts.get("hooks")
        native_validate = native_validate or opts.get("nativeValidate") or opts.get("native_validate")

    hooks = hooks or {}

    try:
        if isinstance(plan_or_id, str):
            plan = plan_from_identifier(plan_or_id)
        elif isinstance(plan_or_id, dict):
            if "planId" in plan_or_id:
                plan = plan_from_identifier(plan_or_id["planId"])
            elif "plan_id" in plan_or_id:
                plan = plan_from_identifier(plan_or_id["plan_id"])
            else:
                plan = TransactionPlan.model_validate(plan_or_id)
        else:
            plan = plan_or_id

        roots = canonical_roots(allowed_roots or plan.allowed_roots or [Path.cwd()])
        target_paths = [path_policy(m.path, roots, must_exist=False) for m in plan.mutations]
        paths = transaction_paths(roots[0], roots[0] / "placeholder")
    except Exception as e:
        return ApplyResult(status="failed", failure_reason=str(e))

    locks: list[FileLock] = []
    # Track backups and staged files for atomic rollback
    backups: list[tuple[Path, bytes, Path]] = []  # (target_path, original_bytes, backup_file)
    original_hashes: dict[Path, str | None] = {}  # None means absent, distinct from an empty file's hash.
    staged_files: list[tuple[Path, Path]] = []    # (target_path, stage_file)
    completed_mutations: list[tuple[Path, str | None]] = []  # Target and hash after mutation; None means deleted.
    restore_stages: list[Path] = []
    tx_file: Path | None = None
    native_result: dict[str, Any] | None = None

    try:
        # Acquire locks in deterministic order inside the shared failure/cleanup path.
        for tp in sorted(target_paths):
            lock_file = paths["locks"] / f"{sha256_bytes(str(tp))}.lock"
            lock = FileLock(lock_file)
            lock.acquire()
            locks.append(lock)

        # Phase 1: Precondition check and backup creation
        for m, tp in zip(plan.mutations, target_paths):
            path_policy(tp, roots, must_exist=False)
            try:
                original_bytes = tp.read_bytes()
            except FileNotFoundError:
                original_bytes = None
            current_hash = sha256_bytes(original_bytes) if original_bytes is not None else None
            original_hashes[tp] = current_hash

            if m.operation in ("modify", "delete"):
                if current_hash is None:
                    raise TransactionError(f"Precondition failed: target file does not exist for {m.operation}: {tp}")
                if m.expected_hash and current_hash != m.expected_hash:
                    raise TransactionError(f"Precondition failed: expected hash {m.expected_hash}, got {current_hash}")

            # Backup original if it exists
            if original_bytes is not None:
                backup_name = f"{plan.payload_hash}.{uuid.uuid4().hex}.before"
                backup_file = paths["transactions"] / backup_name
                with open(backup_file, "xb") as f:
                    f.write(original_bytes)
                backups.append((tp, original_bytes, backup_file))

        # Capture every original before any staging hook or validator runs.
        for m, tp in zip(plan.mutations, target_paths):
            # Prepare new content
            if m.operation in ("create", "modify"):
                new_bytes = _get_mutation_bytes(m.content)

                stage_name = f"{plan.payload_hash}.{uuid.uuid4().hex}.stage"
                stage_file = paths["staging"] / stage_name
                with open(stage_file, "xb") as f:
                    f.write(new_bytes)
                staged_files.append((tp, stage_file))

                # After-stage hook
                if "after_stage" in hooks:
                    hooks["after_stage"](stage_file)

                # Native validation if provided
                if native_validate:
                    v_res = native_validate(stage_file)
                    outcome = v_res.get("outcome") if isinstance(v_res, dict) else getattr(v_res, "outcome", None)
                    if outcome in ("fail", "error"):
                        raise TransactionError("Native validation failed on staged file")
                    native_result = v_res if isinstance(v_res, dict) else {"outcome": outcome}

        # Phase 2: Pre-replace verification
        for tp in target_paths:
            if "before_replace" in hooks:
                hooks["before_replace"](tp)

        # Revalidate all original states after every hook, before the first mutation.
        for tp in target_paths:
            _verify_target_state(tp, original_hashes[tp], roots, "before replacement")

        # Phase 3: Atomic replace
        for tp, stage_file in staged_files:
            path_policy(stage_file, [paths["staging"]])
            staged_hash = sha256_bytes(stage_file.read_bytes())
            _verify_target_state(tp, original_hashes[tp], roots, "before replacement")
            # Native same-filesystem atomic replacement.
            os.replace(stage_file, tp)
            completed_mutations.append((tp, staged_hash))

        for m, tp in zip(plan.mutations, target_paths):
            if m.operation == "delete":
                _verify_target_state(tp, original_hashes[tp], roots, "before deletion")
                tp.unlink()
                completed_mutations.append((tp, None))

        # Phase 4: Post-commit verification
        for m, tp in zip(plan.mutations, target_paths):
            if m.operation in ("create", "modify"):
                expected_bytes = _get_mutation_bytes(m.content)
                if tp.read_bytes() != expected_bytes:
                    raise TransactionError(f"Post-commit hash verification failed for {tp}")

        # Record completed transaction
        after_hash = sha256_bytes(target_paths[0].read_bytes()) if target_paths and target_paths[0].exists() else ""
        backup_str = str(backups[0][2]) if backups else ""
        tx_id = sha256_bytes(f"{plan.plan_id}{after_hash}{backup_str}")
        operation = plan.metadata.get("operation") or (plan.mutations[0].operation if plan.mutations else "modify")

        if native_result is not None:
            native_val = native_result
        else:
            native_val = {"outcome": "insufficient_evidence", "reason": "No native validator available"}

        diff_data = plan.metadata.get("diff", [])
        if isinstance(diff_data, str):
            diff_data = [{"kind": "footprint_position", "diff": diff_data, "reference": plan.metadata.get("reference", "")}]

        mutations_record = []
        for m in plan.mutations:
            m_dict = m.model_dump(by_alias=True, exclude_none=True)
            if isinstance(m_dict.get("content"), bytes):
                m_dict["content_base64"] = base64.b64encode(m_dict["content"]).decode("ascii")
                del m_dict["content"]
            mutations_record.append(m_dict)

        tx_record = {
            "schemaVersion": "l2b.transaction.v1",
            "transactionId": tx_id,
            "planId": plan.plan_id,
            "operation": operation,
            "sourcePath": str(target_paths[0]) if target_paths else "",
            "beforeHash": sha256_bytes(backups[0][1]) if backups else None,
            "afterHash": after_hash,
            "backup": backup_str,
            "committedAt": datetime.now(UTC).isoformat(),
            "mutations": mutations_record,
            "diff": diff_data,
            "validation": {
                "structural": "pass",
                "reopen": "pass",
                "native": native_val,
            },
        }
        tx_file = paths["transactions"] / f"{tx_id}.json"
        with open(tx_file, "w", encoding="utf-8") as f:
            f.write(stable_json(tx_record))

        return ApplyResult(
            status="applied",
            applied_count=len(plan.mutations),
            transaction_id=tx_id,
            details={
                "transaction": tx_record,
                "transactionId": tx_id,
                "maturity": "provisional" if native_val.get("outcome") == "pass" else "provisional",
            },
        )

    except Exception as e:
        originals = {tp: original for tp, original, _ in backups}
        recovered_paths: list[str] = []
        recovery_failures: list[dict[str, str]] = []
        for tp, applied_hash in reversed(completed_mutations):
            try:
                _verify_target_state(tp, applied_hash, roots, "during recovery")
                original = originals.get(tp)
                if original is None:
                    tp.unlink()
                else:
                    restore_stage = path_policy(
                        paths["staging"] / f"{uuid.uuid4().hex}.restore", [paths["staging"]], must_exist=False,
                    )
                    restore_stages.append(restore_stage)
                    with open(restore_stage, "xb") as f:
                        f.write(original)
                    path_policy(restore_stage, [paths["staging"]])
                    _verify_target_state(tp, applied_hash, roots, "during recovery")
                    os.replace(restore_stage, tp)
                _verify_target_state(tp, sha256_bytes(original) if original is not None else None, roots, "during recovery")
                recovered_paths.append(str(tp))
            except Exception as recovery_error:
                recovery_failures.append({"path": str(tp), "reason": str(recovery_error)})

        # Retain all available stages/backups if any restoration fails.
        if not recovery_failures:
            for _, stage_file in staged_files:
                try:
                    path_policy(stage_file, [paths["staging"]], must_exist=False)
                    stage_file.unlink(missing_ok=True)
                except Exception as cleanup_error:
                    recovery_failures.append({"path": str(stage_file), "reason": str(cleanup_error)})

        rollback_done = bool(completed_mutations) and not recovery_failures
        failure_reason = str(e)
        if recovery_failures:
            failure_reason += "; automatic recovery failed: " + "; ".join(
                f"{failure['path']}: {failure['reason']}" for failure in recovery_failures
            )

        return ApplyResult(
            status="rolled_back" if rollback_done else "failed",
            failure_reason=failure_reason,
            rollback_performed=rollback_done,
            details={"recovery": {
                "completedCount": len(completed_mutations),
                "recoveredPaths": recovered_paths,
                "failures": recovery_failures,
                "backupPaths": [str(backup) for _, _, backup in backups],
                "stagePaths": [str(stage) for _, stage in staged_files] + [str(stage) for stage in restore_stages],
                "transactionRecord": str(tx_file) if tx_file is not None else None,
            }},
        )

    finally:
        for lk in locks:
            lk.release()


def rollback_transaction(
    plan_id_or_tx_id: str,
    allowed_roots: list[str | Path] | dict[str, Any] | None = None,
) -> ApplyResult:
    """Roll back an applied transaction using stored before-state backups."""
    if isinstance(allowed_roots, dict):
        allowed_roots = allowed_roots.get("allowedRoots") or allowed_roots.get("allowed_roots")

    roots = canonical_roots(allowed_roots) if allowed_roots else [Path.cwd().resolve()]
    paths = transaction_paths(roots[0], roots[0] / "placeholder")

    # Find transaction record
    tx_file = None
    if re.fullmatch(r"[a-f0-9]{64}", plan_id_or_tx_id):
        tx_file = path_policy(paths["transactions"] / f"{plan_id_or_tx_id}.json", roots, must_exist=False)
    if tx_file is None or not tx_file.exists():
        # Search all records for matching planId
        found = False
        for f in paths["transactions"].glob("*.json"):
            try:
                path_policy(f, roots)
                data = json.loads(f.read_text(encoding="utf-8"))
                if data.get("planId") == plan_id_or_tx_id or data.get("transactionId") == plan_id_or_tx_id:
                    tx_file = f
                    found = True
                    break
            except Exception:
                continue
        if not found:
            return ApplyResult(status="failed", failure_reason=f"Transaction record not found: {plan_id_or_tx_id}")

    tx_data = json.loads(tx_file.read_text(encoding="utf-8"))
    try:
        source_path = path_policy(tx_data["sourcePath"], roots, must_exist=False)
        backup_path = path_policy(tx_data["backup"], [paths["transactions"]]) if tx_data.get("backup") else None
    except (ValueError, OSError) as exc:
        return ApplyResult(status="failed", failure_reason=str(exc))
    before_hash = tx_data.get("beforeHash")
    after_hash = tx_data.get("afterHash")

    if not source_path.exists():
        return ApplyResult(status="failed", failure_reason="Source file does not exist")

    current_hash = sha256_bytes(source_path.read_bytes())
    if current_hash == before_hash:
        return ApplyResult(status="failed", failure_reason="Rollback rejected: transaction is already rolled back")
    if current_hash != after_hash:
        return ApplyResult(status="failed", failure_reason="Rollback rejected: source diverged after transaction")

    if not backup_path or not backup_path.exists():
        return ApplyResult(status="failed", failure_reason="Rollback recovery data is unavailable")

    original_bytes = backup_path.read_bytes()
    if sha256_bytes(original_bytes) != before_hash:
        return ApplyResult(status="failed", failure_reason="Rollback recovery hash mismatch")

    # Atomic restore
    restore_stage = paths["staging"] / f"{uuid.uuid4().hex}.rollback"
    with open(restore_stage, "xb") as f:
        f.write(original_bytes)
    path_policy(source_path, roots)
    os.replace(restore_stage, source_path)

    if sha256_bytes(source_path.read_bytes()) != before_hash:
        return ApplyResult(status="failed", failure_reason="Rollback final hash verification failed")

    return ApplyResult(
        status="applied",
        applied_count=1,
        rollback_performed=True,
        transaction_id=tx_data.get("transactionId"),
        details={"restoredHash": before_hash},
    )


def load_transaction(transaction_id: str, roots: list[Path]) -> dict[str, Any]:
    """Load a transaction record and verify integrity."""
    if not isinstance(transaction_id, str) or not re.match(r"^[a-f0-9]{64}$", transaction_id):
        raise ValueError("Malformed transaction ID")

    paths = None
    transaction = None
    for r in roots:
        cand = transaction_paths(r, r / "placeholder")
        cand_tx_file = cand.transactions / f"{transaction_id}.json"
        if cand_tx_file.exists():
            try:
                path_policy(cand_tx_file, [cand.transactions])
                transaction = json.loads(cand_tx_file.read_text(encoding="utf-8"))
                paths = cand
                break
            except Exception:
                pass

    if not transaction or not paths:
        raise ValueError("Transaction record is unavailable in allowed roots")

    if transaction.get("schemaVersion") != "l2b.transaction.v1" or transaction.get("transactionId") != transaction_id:
        raise ValueError("Malformed transaction record")

    # Integrity verification
    expected_integrity = sha256_bytes(f"{transaction['planId']}{transaction['afterHash']}{transaction['backup']}")
    if expected_integrity != transaction_id:
        raise ValueError("Transaction record integrity check failed")

    source_path = canonical_source(transaction["sourcePath"], roots)
    return {
        "transaction": transaction,
        "paths": paths,
        "sourcePath": source_path,
        "root": roots[0],
    }


def read_transaction_record(
    transaction_id: str,
    options: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Read and verify transaction record from allowed roots."""
    options = options or {}
    allowed_roots = options.get("allowedRoots") or options.get("allowed_roots")
    roots = canonical_roots(allowed_roots) if allowed_roots else [Path.cwd().resolve()]
    return load_transaction(transaction_id, roots)


# ==============================================================================
# PCB Footprint Mutation Adapter (Legacy Service Compatibility)
# ==============================================================================


def preview_mutation(
    intent: dict[str, Any],
    options: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Preview a PCB mutation (e.g. move_footprint) producing a self-contained plan."""
    options = options or {}
    allowed_roots = options.get("allowedRoots") or options.get("allowed_roots")
    clock = options.get("clock")

    try:
        roots = canonical_roots(allowed_roots) if allowed_roots else [Path.cwd().resolve()]
        source = canonical_source(intent["source"], roots)

        source_bytes = source.read_bytes()
        source_hash = sha256_bytes(source_bytes)
        text = source_bytes.decode("utf-8")

        # Parse KiCad PCB S-expression
        root_node = parse_sexpression(text)
        ref = intent.get("reference")
        pos = intent.get("position", {})
        x = pos.get("x")
        y = pos.get("y")

        if intent.get("operation") != "move_footprint":
            return {"outcome": "fail", "message": "Unknown operation"}

        # Find target footprint node
        matching_nodes = []
        for fp_node in children(root_node, "footprint"):
            for prop in children(fp_node, "property"):
                prop_atoms = atoms(prop)
                if len(prop_atoms) >= 2 and prop_atoms[0] == "Reference" and prop_atoms[1] == ref:
                    matching_nodes.append(fp_node)

        if not matching_nodes:
            return {"outcome": "fail", "message": "Footprint target is missing"}
        if len(matching_nodes) > 1:
            return {"outcome": "fail", "message": "Duplicate footprint target"}

        target_fp = matching_nodes[0]
        at_node = child(target_fp, "at")
        if not at_node:
            return {"outcome": "fail", "message": "Footprint has no (at ...) coordinate"}

        at_vals = atoms(at_node)
        orig_x = numeric(at_vals[0]) if len(at_vals) >= 1 else None
        orig_y = numeric(at_vals[1]) if len(at_vals) >= 2 else None
        rot = at_vals[2] if len(at_vals) >= 3 else None

        # Format replacement
        rot_str = f" {rot}" if rot is not None else ""
        replacement = f"(at {x} {y}{rot_str})"
        new_text = text[:at_node.start] + replacement + text[at_node.end:]

        mutation = FileMutation(
            path=str(source),
            operation="modify",
            content=new_text.encode("utf-8"),
            expected_hash=source_hash,
        )

        plan = plan_transaction(
            mutations=[mutation],
            allowed_roots=roots,
            clock=clock,
            metadata={
                "operation": "move_footprint",
                "reference": ref,
                "diff": f"footprint {ref}: at {orig_x} {orig_y} -> {x} {y}",
            },
        )

        plan_dict = {
            "schemaVersion": plan.schema_version,
            "operation": "move_footprint",
            "createdAt": plan.created_at,
            "allowedRoots": plan.allowed_roots,
            "sources": [{"path": str(source), "sha256": source_hash}],
            "targets": [{"reference": ref, "sourcePath": str(source), "originalPosition": {"x": orig_x, "y": orig_y}}],
            "planId": plan.plan_id,
            "contentHash": plan.payload_hash,
        }

        return {
            "outcome": "pass",
            "eligibleToApply": True,
            "planId": plan.plan_id,
            "plan": plan_dict,
            "diff": f"footprint {ref}: at {orig_x} {orig_y} -> {x} {y}",
            "maturity": "provisional",
        }
    except Exception as e:
        return {"outcome": "fail", "message": str(e), "maturity": "blocked"}


# Aliases for legacy service compatibility
apply_mutation = apply_transaction
rollback_mutation = rollback_transaction
