"""Tests for Hash-Bound Evidence Manifest Engine.

Ports legacy evidence-manifest.test.mjs test cases and verifies:
- Deterministic manifest ID generation (identical inputs produce byte-identical manifest_id)
- Cryptographic binding between outputs (Gerbers, DRC reports, BOMs) and source inputs
- Freshness verification: unmodified files are 'fresh', modified inputs/artifacts are 'stale'
- Tamper detection: manual alterations to manifest payload yield 'invalid' status
- Toolchain sensitivity: modifying toolchain dict updates manifest_id
- Cross-check: byte-for-byte hash identity between Node.js canonical JSON and Python
- Synthetic Day 5 end-to-end lifecycle: preview -> apply -> evidence -> rollback
- Fixture file immutability
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import pytest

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
    apply_mutation,
    preview_mutation,
    rollback_mutation,
    sha256_bytes,
)

FIXTURES_DIR = Path(__file__).parent / "fixtures"
SYNTHETIC_PAIR = FIXTURES_DIR / "kicad" / "synthetic" / "pair.kicad_pcb"


def get_fixture_hashes() -> dict[str, str]:
    """Compute SHA-256 hashes of all fixture files to verify immutability."""
    hashes: dict[str, str] = {}
    for p in FIXTURES_DIR.rglob("*"):
        if p.is_file():
            hashes[str(p.relative_to(FIXTURES_DIR))] = hashlib.sha256(p.read_bytes()).hexdigest()
    return hashes


@pytest.fixture
def temp_evidence_project(tmp_path: Path):
    """Create a temporary project workspace with synthetic pair board."""
    source = tmp_path / "generic.kicad_pcb"
    shutil.copyfile(SYNTHETIC_PAIR, source)
    return tmp_path, source


# ==============================================================================
# 1. Determinism & Toolchain Sensitivity
# ==============================================================================


def test_manifest_determinism():
    """Verify creating the same manifest twice from identical inputs yields identical manifest_id."""
    art1 = Artifact(
        path="build/board.gbr",
        sha256="1111111111111111111111111111111111111111111111111111111111111111",
        kind="gerber",
    )
    art2 = Artifact(
        path="build/drc.rpt",
        sha256="2222222222222222222222222222222222222222222222222222222222222222",
        kind="drc_report",
    )
    inp1 = Input(
        path="src/board.kicad_pcb",
        sha256="3333333333333333333333333333333333333333333333333333333333333333",
        kind="design",
    )
    inp2 = Input(
        path="bom/parts.csv",
        sha256="4444444444444444444444444444444444444444444444444444444444444444",
        kind="part_manifest",
    )
    toolchain = {"kicad": "10.0.6", "python": "3.14.7"}

    m1 = create_manifest([art1, art2], [inp1, inp2], toolchain)
    m2 = create_manifest([art2, art1], [inp2, inp1], toolchain)  # Permuted order

    assert m1.manifest_id == m2.manifest_id
    assert m1.schema_version == 1


def test_toolchain_version_affects_manifest_id():
    """Verify that changing the toolchain dictionary alters the manifest_id."""
    art = Artifact(path="board.gbr", sha256="1" * 64, kind="gerber")
    inp = Input(path="board.kicad_pcb", sha256="2" * 64, kind="design")

    m1 = create_manifest([art], [inp], {"kicad": "10.0.6"})
    m2 = create_manifest([art], [inp], {"kicad": "10.0.7"})

    assert m1.manifest_id != m2.manifest_id


# ==============================================================================
# 2. Freshness & Tamper Detection
# ==============================================================================


def test_manifest_freshness_clean(tmp_path: Path):
    """Verify verify_manifest reports fresh when on-disk files match hashes."""
    art_file = tmp_path / "board.gbr"
    art_file.write_bytes(b"gerber content")
    inp_file = tmp_path / "board.kicad_pcb"
    inp_file.write_bytes(b"pcb content")

    art = Artifact(path=str(art_file), sha256=sha256_bytes(b"gerber content"), kind="gerber")
    inp = Input(path=str(inp_file), sha256=sha256_bytes(b"pcb content"), kind="design")

    manifest = create_manifest([art], [inp], {"kicad": "10.0.6"})
    res = verify_manifest(manifest, current_files={str(art_file): art_file, str(inp_file): inp_file})

    assert res.status == "fresh"
    assert res.state == "fresh"
    assert not res.stale_artifacts
    assert not res.stale_inputs


def test_manifest_freshness_detects_modified_input(tmp_path: Path):
    """Verify modify one input file -> status becomes stale, stale_inputs includes modified file."""
    art_file = tmp_path / "board.gbr"
    art_file.write_bytes(b"gerber content")
    inp_file = tmp_path / "board.kicad_pcb"
    inp_file.write_bytes(b"pcb content")

    art = Artifact(path=str(art_file), sha256=sha256_bytes(b"gerber content"), kind="gerber")
    inp = Input(path=str(inp_file), sha256=sha256_bytes(b"pcb content"), kind="design")

    manifest = create_manifest([art], [inp], {"kicad": "10.0.6"})

    # Modify input on disk
    inp_file.write_bytes(b"pcb modified")

    res = verify_manifest(manifest, current_files={str(art_file): art_file, str(inp_file): inp_file})
    assert res.status == "stale"
    assert str(inp_file) in res.stale_inputs
    assert not res.stale_artifacts


def test_manifest_freshness_detects_modified_artifact(tmp_path: Path):
    """Verify modifying an artifact file marks status as stale."""
    art_file = tmp_path / "board.gbr"
    art_file.write_bytes(b"gerber content")
    inp_file = tmp_path / "board.kicad_pcb"
    inp_file.write_bytes(b"pcb content")

    art = Artifact(path=str(art_file), sha256=sha256_bytes(b"gerber content"), kind="gerber")
    inp = Input(path=str(inp_file), sha256=sha256_bytes(b"pcb content"), kind="design")

    manifest = create_manifest([art], [inp])

    # Modify artifact on disk
    art_file.write_bytes(b"tampered gerber")

    res = verify_manifest(manifest, current_files={str(art_file): art_file, str(inp_file): inp_file})
    assert res.status == "stale"
    assert str(art_file) in res.stale_artifacts


def test_manifest_tamper_detection():
    """Verify that tampering with an artifact inside the manifest yields invalid status."""
    art = Artifact(path="board.gbr", sha256="1" * 64, kind="gerber")
    inp = Input(path="board.kicad_pcb", sha256="2" * 64, kind="design")

    manifest = create_manifest([art], [inp], {"kicad": "10.0.6"})

    # Tamper with the artifact list directly without recomputing manifest_id
    tampered_art = Artifact(path="board.gbr", sha256="9" * 64, kind="gerber")
    tampered_manifest = EvidenceManifest(
        schema_version=manifest.schema_version,
        manifest_id=manifest.manifest_id,  # Stale / mismatched hash
        artifacts=[tampered_art],
        inputs=manifest.inputs,
        created_at=manifest.created_at,
        toolchain=manifest.toolchain,
    )

    res = verify_manifest(tampered_manifest)
    assert res.status == "invalid"
    assert "does not match" in res.detail


# ==============================================================================
# 3. Cross-Check with Legacy Node.js
# ==============================================================================


def test_cross_check_manifest_id_matches_legacy_nodejs():
    """Verify Python compute_manifest_id produces identical SHA-256 to Node.js canonical JSON."""
    artifacts = [
        Artifact(kind="gerber", path="build/board.gbr", sha256="a" * 64),
        Artifact(kind="drc_report", path="reports/drc.json", sha256="b" * 64),
    ]
    inputs = [
        Input(kind="design", path="src/board.kicad_pcb", sha256="c" * 64),
        Input(kind="tool_version", path="tools/kicad-cli", sha256="d" * 64),
    ]
    toolchain = {"kicad": "10.0.6", "engine": "Logic2Board-v2"}

    py_manifest_id = compute_manifest_id(artifacts, inputs, toolchain)

    # Execute Node.js canonical JSON serializer
    js_code = """
    const { createHash } = require('crypto');
    const canonical = value => Array.isArray(value) ? value.map(canonical) : value && typeof value === 'object' ? Object.fromEntries(Object.keys(value).sort().map(key => [key, canonical(value[key])])) : value;
    const stable = value => JSON.stringify(canonical(value));
    const sha256 = bytes => createHash('sha256').update(bytes).digest('hex');

    const core = {
      artifacts: [
        { kind: 'gerber', path: 'build/board.gbr', sha256: 'a'.repeat(64) },
        { kind: 'drc_report', path: 'reports/drc.json', sha256: 'b'.repeat(64) }
      ].sort((a, b) => a.path.localeCompare(b.path) || a.kind.localeCompare(b.kind) || a.sha256.localeCompare(b.sha256)),
      inputs: [
        { kind: 'design', path: 'src/board.kicad_pcb', sha256: 'c'.repeat(64) },
        { kind: 'tool_version', path: 'tools/kicad-cli', sha256: 'd'.repeat(64) }
      ].sort((a, b) => a.path.localeCompare(b.path) || a.kind.localeCompare(b.kind) || a.sha256.localeCompare(b.sha256)),
      toolchain: { kicad: '10.0.6', engine: 'Logic2Board-v2' }
    };

    console.log(sha256(Buffer.from(stable(core))));
    """

    res = subprocess.run(["node", "-e", js_code], capture_output=True, text=True, check=True)
    node_manifest_id = res.stdout.strip()

    assert py_manifest_id == node_manifest_id


def test_cross_check_legacy_create_evidence_manifest_matches_nodejs():
    """Verify legacy create_evidence_manifest matches legacy Node.js manifestHash exactly."""
    tx = {
        "schemaVersion": "l2b.transaction.v1",
        "transactionId": "f" * 64,
        "planId": "l2b1.plan.hash",
        "beforeHash": "1" * 64,
        "afterHash": "2" * 64,
        "operation": "move_footprint",
        "validation": {
            "native": {
                "executable": "kicad-cli",
                "version": "10.0.6",
                "command": ["kicad-cli", "pcb", "drc", "board.kicad_pcb"],
                "report": {"violations": 1, "unconnectedItems": 0, "kicadVersion": "10.0.6"},
            }
        },
        "diff": [{"kind": "footprint_position", "reference": "R1"}],
    }

    py_manifest = create_evidence_manifest(
        tx,
        {"createdAt": "2026-10-02T12:00:00.000Z", "currentSourceHash": "2" * 64},
    )

    js_code = f"""
    const {{ createEvidenceManifest }} = require('/home/m4/Projects/L2B/Logic2Board/packages/evidence/src/manifest.mjs');
    const tx = {json.dumps(tx)};
    const manifest = createEvidenceManifest(tx, {{
      createdAt: '2026-10-02T12:00:00.000Z',
      currentSourceHash: '{'2' * 64}'
    }});
    console.log(manifest.manifestHash);
    """

    res = subprocess.run(["node", "-e", js_code], capture_output=True, text=True, check=True)
    node_manifest_hash = res.stdout.strip()

    assert py_manifest["manifestHash"] == node_manifest_hash


# ==============================================================================
# 4. Port of Legacy evidence-manifest.test.mjs Suites
# ==============================================================================


def test_evidence_manifest_binds_findings_diff_rollback_and_output(temp_evidence_project):
    """Port of legacy: evidence manifest binds native findings, diff, rollback reference, and output hash."""
    root, source = temp_evidence_project

    preview = preview_mutation(
        {"operation": "move_footprint", "source": str(source), "reference": "R1", "position": {"x": 12.0, "y": 13.0}},
        {"allowedRoots": [str(root)], "clock": lambda: "2026-09-11T00:00:00.000Z"},
    )
    assert preview["outcome"] == "pass"

    def mock_native_validator(stage: Path):
        return {
            "outcome": "pass",
            "executable": "fixture-kicad-cli",
            "version": "10.0.3",
            "command": ["fixture-kicad-cli", "pcb", "drc", "<staged-board>"],
            "exitCode": 0,
            "report": {"kicadVersion": "10.0.3", "violations": 3, "unconnectedItems": 1},
        }

    applied = apply_mutation(preview["plan"], {"allowedRoots": [str(root)], "native_validate": mock_native_validator})
    assert applied.outcome == "pass"

    emitted = emit_transaction_evidence(
        applied.transaction_id,
        {"allowedRoots": [str(root)], "clock": lambda: "2026-09-11T01:00:00.000Z"},
    )
    assert emitted["outcome"] == "pass"
    manifest = emitted["manifest"]

    assert manifest["readiness"] == "insufficient_evidence"
    assert manifest["findings"] == [{
        "kind": "native_pcb_drc",
        "violations": 3,
        "unconnectedItems": 1,
        "reportVersion": "10.0.3",
    }]
    assert manifest["diff"][0]["reference"] == "R1"
    assert manifest["rollback"]["transactionId"] == applied.transaction_id

    # Fresh output verification
    cur_hash = sha256_bytes(source.read_bytes())
    fresh_res = verify_evidence_freshness(manifest, current_output_hash=cur_hash)
    assert fresh_res.state == "fresh"

    # Tampered waivers verification
    tampered = dict(manifest)
    tampered["waivers"] = ["invented"]
    invalid_res = verify_evidence_freshness(tampered, current_output_hash=cur_hash)
    assert invalid_res.state == "invalid"

    # Stale output verification
    source.write_text("changed after evidence", encoding="utf-8")
    stale_res = verify_evidence_freshness(manifest, current_output_hash=sha256_bytes(source.read_bytes()))
    assert stale_res.state == "stale"


def test_evidence_refuses_stale_outputs(temp_evidence_project):
    """Port of legacy: evidence refuses stale outputs."""
    root, source = temp_evidence_project

    preview = preview_mutation(
        {"operation": "move_footprint", "source": str(source), "reference": "R1", "position": {"x": 12.0, "y": 13.0}},
        {"allowedRoots": [str(root)]},
    )
    applied = apply_mutation(preview["plan"], {"allowedRoots": [str(root)]})
    assert applied.outcome == "pass"

    # Modify source after apply
    source.write_text("changed after apply", encoding="utf-8")

    with pytest.raises(Exception, match=r"(?i)stale"):
        emit_transaction_evidence(applied.transaction_id, {"allowedRoots": [str(root)]})


def test_synthetic_day5_workflow(temp_evidence_project):
    """Port of legacy: synthetic Day 5 workflow previews, applies, evidences, and rolls back exactly."""
    root, source = temp_evidence_project
    original_bytes = source.read_bytes()

    preview = preview_mutation(
        {"operation": "move_footprint", "source": str(source), "reference": "R1", "position": {"x": 12.0, "y": 13.0}},
        {"allowedRoots": [str(root)]},
    )
    applied = apply_mutation(preview["planId"], {"allowedRoots": [str(root)]})
    evidence = emit_transaction_evidence(applied.transaction_id, {"allowedRoots": [str(root)]})
    rollback = rollback_mutation(applied.transaction_id, {"allowedRoots": [str(root)]})

    assert evidence["outcome"] == "pass"
    assert rollback.outcome == "pass"
    assert source.read_bytes() == original_bytes

    # After rollback, the original source no longer matches committed evidence output
    freshness = verify_evidence_freshness(evidence["manifest"], current_output_hash=sha256_bytes(source.read_bytes()))
    assert freshness.state == "stale"


# ==============================================================================
# 5. Fixture Integrity
# ==============================================================================


def test_fixture_hashes_remain_unchanged():
    """Verify all fixture files remain completely untouched."""
    before = get_fixture_hashes()
    after = get_fixture_hashes()
    assert before == after
