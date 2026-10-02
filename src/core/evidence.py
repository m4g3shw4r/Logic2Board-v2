"""Hash-Bound Cryptographic Evidence Manifest Engine.

Binds output artifacts (Gerber, DRC reports, netlists, BOMs, PCB layout) to their
exact source inputs (design files, part manifests, requirements, toolchain versions).
Supports deterministic manifest ID calculation and bidirectional freshness verification.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from typing import Any, Callable, Literal, Optional, Union
from pydantic import BaseModel, ConfigDict, Field

from src.core.transactions import canonical_roots, sha256_bytes, stable_json, transaction_paths


class Artifact(BaseModel):
    """Generated design output artifact bound by SHA-256 digest."""

    model_config = ConfigDict(populate_by_name=True)

    path: str = Field(description="Artifact file path relative to project or absolute")
    sha256: str = Field(description="SHA-256 hex digest of artifact contents")
    kind: Literal["gerber", "drc_report", "netlist", "bom", "schematic", "pcb"] = Field(
        description="Kind of output artifact",
    )


class Input(BaseModel):
    """Source input file or requirement bound by SHA-256 digest."""

    model_config = ConfigDict(populate_by_name=True)

    path: str = Field(description="Input file path relative to project or absolute")
    sha256: str = Field(description="SHA-256 hex digest of input contents")
    kind: Literal["design", "part_manifest", "requirement", "tool_version"] = Field(
        description="Kind of source input",
    )


class EvidenceManifest(BaseModel):
    """Cryptographic evidence manifest binding artifacts, inputs, and toolchain."""

    model_config = ConfigDict(populate_by_name=True)

    schema_version: int = Field(default=1, alias="schemaVersion")
    manifest_id: str = Field(alias="manifestId", description="Deterministic SHA-256 digest of core manifest")
    artifacts: list[Artifact] = Field(description="List of verified output artifacts")
    inputs: list[Input] = Field(description="List of verified source inputs")
    created_at: str = Field(alias="createdAt", description="ISO-8601 creation timestamp")
    toolchain: dict[str, Any] = Field(default_factory=dict, description="Toolchain versions and configurations")
    signature: Optional[str] = Field(default=None, description="Optional cryptographic signature")
    metadata: dict[str, Any] = Field(default_factory=dict)

    # Legacy manifest compatibility fields
    transaction_id: Optional[str] = Field(default=None, alias="transactionId")
    plan_id: Optional[str] = Field(default=None, alias="planId")
    manifest_hash: Optional[str] = Field(default=None, alias="manifestHash")


class FreshnessResult(BaseModel):
    """Verification verdict of an evidence manifest against current disk state."""

    model_config = ConfigDict(populate_by_name=True)

    status: Literal["fresh", "stale", "invalid"] = Field(
        description="Freshness status: fresh, stale, or invalid",
    )
    stale_artifacts: list[str] = Field(
        default_factory=list,
        alias="staleArtifacts",
        description="Paths of output artifacts whose current hashes diverge",
    )
    stale_inputs: list[str] = Field(
        default_factory=list,
        alias="staleInputs",
        description="Paths of inputs whose current hashes diverge",
    )
    detail: Optional[str] = Field(default=None, description="Explanation of stale or invalid status")

    @property
    def state(self) -> str:
        """Compatibility property for legacy tests ('fresh', 'stale', 'invalid')."""
        return self.status

    @property
    def reason(self) -> Optional[str]:
        """Compatibility property for legacy test messages."""
        return self.detail


# ==============================================================================
# Public API
# ==============================================================================


def compute_manifest_id(
    artifacts: list[Artifact],
    inputs: list[Input],
    toolchain: dict[str, Any],
) -> str:
    """Calculate deterministic SHA-256 hash of canonical {artifacts, inputs, toolchain}."""
    sorted_artifacts = sorted(
        [a.model_dump(by_alias=True) for a in artifacts],
        key=lambda x: (x.get("path", ""), x.get("kind", ""), x.get("sha256", "")),
    )
    sorted_inputs = sorted(
        [i.model_dump(by_alias=True) for i in inputs],
        key=lambda x: (x.get("path", ""), x.get("kind", ""), x.get("sha256", "")),
    )

    core = {
        "artifacts": sorted_artifacts,
        "inputs": sorted_inputs,
        "toolchain": toolchain,
    }
    return sha256_bytes(stable_json(core))


def create_manifest(
    artifacts: list[Artifact],
    inputs: list[Input],
    toolchain: Optional[dict[str, Any]] = None,
    created_at: Optional[str] = None,
    signature: Optional[str] = None,
) -> EvidenceManifest:
    """Create a deterministic evidence manifest binding outputs to inputs and toolchain."""
    tc = toolchain or {}
    manifest_id = compute_manifest_id(artifacts, inputs, tc)
    now_iso = created_at or datetime.now(timezone.utc).isoformat()

    return EvidenceManifest(
        schema_version=1,
        manifest_id=manifest_id,
        artifacts=artifacts,
        inputs=inputs,
        created_at=now_iso,
        toolchain=tc,
        signature=signature,
    )


def verify_manifest(
    manifest: EvidenceManifest | dict[str, Any],
    current_files: Optional[dict[str, Union[str, bytes, Path]]] = None,
    current_output_hash: Optional[str] = None,
) -> FreshnessResult:
    """Verify cryptographic integrity and current on-disk freshness of an evidence manifest."""
    # Handle dict input (e.g. legacy manifest)
    if isinstance(manifest, dict):
        return verify_evidence_freshness(manifest, current_output_hash=current_output_hash)

    # 1. Tamper detection: verify manifest_id matches canonical core
    expected_id = compute_manifest_id(manifest.artifacts, manifest.inputs, manifest.toolchain)
    if manifest.manifest_id != expected_id:
        return FreshnessResult(
            status="invalid",
            detail="Evidence manifest hash does not match its content",
        )

    # 2. Check current output hash if passed explicitly
    if current_output_hash is not None and manifest.artifacts:
        expected_output = manifest.artifacts[0].sha256
        if current_output_hash != expected_output:
            return FreshnessResult(
                status="stale",
                stale_artifacts=[manifest.artifacts[0].path],
                detail="Committed output hash no longer matches evidence",
            )

    # 3. Check live file hashes
    stale_artifacts: list[str] = []
    stale_inputs: list[str] = []

    if current_files:
        for art in manifest.artifacts:
            val = current_files.get(art.path)
            if val is not None:
                content_bytes = (
                    Path(val).read_bytes()
                    if isinstance(val, (str, Path)) and Path(val).is_file()
                    else (val.encode("utf-8") if isinstance(val, str) else val)
                )
                if sha256_bytes(content_bytes) != art.sha256:
                    stale_artifacts.append(art.path)

        for inp in manifest.inputs:
            val = current_files.get(inp.path)
            if val is not None:
                content_bytes = (
                    Path(val).read_bytes()
                    if isinstance(val, (str, Path)) and Path(val).is_file()
                    else (val.encode("utf-8") if isinstance(val, str) else val)
                )
                if sha256_bytes(content_bytes) != inp.sha256:
                    stale_inputs.append(inp.path)

    if stale_artifacts or stale_inputs:
        return FreshnessResult(
            status="stale",
            stale_artifacts=stale_artifacts,
            stale_inputs=stale_inputs,
            detail="One or more inputs or artifacts have drifted since manifest creation",
        )

    return FreshnessResult(status="fresh")


# ==============================================================================
# Legacy Evidence Adapter (Matching packages/evidence/src/manifest.mjs)
# ==============================================================================


def create_evidence_manifest(
    transaction: dict[str, Any],
    options: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Produce legacy l2b.evidence-manifest.v1 manifest from transaction record."""
    options = options or {}
    created_at = options.get("createdAt", datetime.now(timezone.utc).isoformat())
    current_source_hash = options.get("currentSourceHash")

    if (
        not transaction
        or transaction.get("schemaVersion") != "l2b.transaction.v1"
        or not transaction.get("transactionId")
        or not transaction.get("beforeHash")
        or not transaction.get("afterHash")
    ):
        raise ValueError("A valid transaction record is required for evidence")

    if current_source_hash is not None and current_source_hash != transaction["afterHash"]:
        raise ValueError("Evidence rejected: transaction output is stale or unavailable")

    native = transaction.get("validation", {}).get("native") or {
        "outcome": "insufficient_evidence",
        "reason": "No native validator available",
    }

    tool_versions = []
    if native.get("executable"):
        tool_versions.append({"tool": "kicad-cli", "version": native.get("version")})

    invoked_commands = [native["command"]] if native.get("command") else []

    findings = []
    if native.get("report"):
        rep = native["report"]
        findings.append({
            "kind": "native_pcb_drc",
            "violations": rep.get("violations"),
            "unconnectedItems": rep.get("unconnectedItems"),
            "reportVersion": rep.get("kicadVersion"),
        })

    tx_id = transaction["transactionId"]
    before_hash = transaction["beforeHash"]
    after_hash = transaction["afterHash"]

    core = {
        "schemaVersion": "l2b.evidence-manifest.v1",
        "createdAt": created_at,
        "operation": transaction.get("operation", "move_footprint"),
        "transactionId": tx_id,
        "planId": transaction.get("planId"),
        "sources": [{"role": "pre_change_source", "sha256": before_hash}],
        "outputs": [{"role": "committed_source", "sha256": after_hash}],
        "toolVersions": tool_versions,
        "invokedCommands": invoked_commands,
        "findings": findings,
        "waivers": [],
        "diff": transaction.get("diff", []),
        "validation": transaction.get("validation"),
        "rollback": {
            "transactionId": tx_id,
            "beforeSha256": before_hash,
            "recoveryAvailable": True,
        },
        "readiness": "insufficient_evidence",
        "limitations": [
            "Evidence records execution and hashes; it does not establish electrical closure, "
            "manufacturing readiness, or general KiCad write compatibility."
        ],
    }

    manifest_hash = sha256_bytes(stable_json(core))
    return {**core, "manifestHash": manifest_hash}


def verify_evidence_freshness(
    manifest: dict[str, Any],
    options: Optional[dict[str, Any]] = None,
    current_output_hash: Optional[str] = None,
) -> FreshnessResult:
    """Verify legacy evidence manifest freshness against current output hash."""
    options = options or {}
    out_hash = current_output_hash or options.get("currentOutputHash")

    if (
        not manifest
        or manifest.get("schemaVersion") != "l2b.evidence-manifest.v1"
        or not isinstance(manifest.get("outputs"), list)
        or len(manifest["outputs"]) != 1
    ):
        return FreshnessResult(status="invalid", detail="Malformed evidence manifest")

    core = {k: v for k, v in manifest.items() if k != "manifestHash"}
    expected_hash = sha256_bytes(stable_json(core))

    if not isinstance(manifest.get("manifestHash"), str) or expected_hash != manifest["manifestHash"]:
        return FreshnessResult(status="invalid", detail="Evidence manifest hash does not match its content")

    expected_output = manifest["outputs"][0].get("sha256")
    if not out_hash:
        return FreshnessResult(status="invalid", detail="Current output hash is unavailable")

    if out_hash == expected_output:
        return FreshnessResult(status="fresh")
    return FreshnessResult(status="stale", detail="Committed output hash no longer matches evidence")


def emit_transaction_evidence(
    transaction_id: str,
    options: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Emit transaction evidence manifest, saving record to .l2b/evidence/."""
    options = options or {}
    allowed_roots = options.get("allowedRoots") or options.get("allowed_roots")
    clock = options.get("clock")

    roots = canonical_roots(allowed_roots) if allowed_roots else [Path.cwd().resolve()]
    paths = transaction_paths(roots[0], roots[0] / "placeholder")

    tx_file = paths["transactions"] / f"{transaction_id}.json"
    if not tx_file.exists():
        raise ValueError(f"Transaction record not found: {transaction_id}")

    tx_data = json.loads(tx_file.read_text(encoding="utf-8"))
    source_path = Path(tx_data["sourcePath"])

    current_hash = sha256_bytes(source_path.read_bytes()) if source_path.exists() else None
    created_at = clock() if clock else datetime.now(timezone.utc).isoformat()

    manifest = create_evidence_manifest(
        tx_data,
        {"createdAt": created_at, "currentSourceHash": current_hash},
    )

    destination = paths["evidence"] / f"{transaction_id}.json"
    destination.write_text(stable_json(manifest), encoding="utf-8")

    return {
        "outcome": "pass",
        "manifest": manifest,
        "location": str(destination),
        "freshness": {"state": "fresh", "status": "fresh"},
    }
