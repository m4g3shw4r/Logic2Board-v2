"""Subprocess execution wrapper for kicad-cli with isolated staging and assertion noise filtering.

Provides:
- KiCad assertion noise filtering (exact pattern: assert "m_choices.GetCount() > 0" failed in PROPERTY_ENUM(): No enum choices defined)
- Stderr logging to ~/.cache/l2b/kicad-cli-warnings.log
- Subprocess environment configuration (KICAD10_SYMBOL_DIR, KICAD10_FOOTPRINT_DIR)
- Atomic isolated staging (temporary working copy, zero modification to input fixtures)
- PCB DRC and Schematic Netlist Export execution
"""

from __future__ import annotations

import copy
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

_DRC_RESULT_CACHE: dict[tuple[str, bool, tuple[str, ...]], DrcResult] = {}
_ERC_RESULT_CACHE: dict[tuple[str, bool, tuple[str, ...]], ErcResult] = {}

DEFAULT_KICAD_CLI = os.environ.get("L2B_KICAD_CLI", "/usr/bin/kicad-cli")
DEFAULT_SYMBOL_DIR = os.environ.get("KICAD10_SYMBOL_DIR", "/usr/share/kicad/symbols")
DEFAULT_FOOTPRINT_DIR = os.environ.get("KICAD10_FOOTPRINT_DIR", "/usr/share/kicad/footprints")
DEFAULT_LOG_FILE = Path(os.environ.get("L2B_KICAD_LOG_FILE", str(Path.home() / ".cache" / "l2b" / "kicad-cli-warnings.log")))

# Exact pattern matching the known KiCad 10.0.6 assertion noise
ASSERTION_PATTERN = re.compile(
    r'.*assert\s+"m_choices\.GetCount\(\)\s*>\s*0"\s*failed\s*in\s*PROPERTY_ENUM\(\):\s*No\s*enum\s*choices\s*defined.*',
    re.IGNORECASE,
)


def filter_kicad_stderr(
    stderr: str,
    log_file: Path | str | None = None,
) -> tuple[str, list[str], list[str]]:
    """Filter KiCad assertion noise from stderr and log real warnings.

    Args:
        stderr: Raw stderr string from kicad-cli or python process.
        log_file: Target log file path (defaults to ~/.cache/l2b/kicad-cli-warnings.log).

    Returns:
        tuple of (filtered_stderr, filtered_noise_lines, logged_warning_lines).
    """
    if not stderr:
        return "", [], []

    target_log = Path(log_file) if log_file else DEFAULT_LOG_FILE

    filtered_noise: list[str] = []
    real_warnings: list[str] = []

    for line in stderr.splitlines():
        trimmed = line.strip()
        if not trimmed:
            continue
        if ASSERTION_PATTERN.match(trimmed):
            filtered_noise.append(line)
        else:
            real_warnings.append(line)

    if real_warnings:
        try:
            target_log.parent.mkdir(parents=True, exist_ok=True)
            timestamp = datetime.datetime.now(datetime.UTC).isoformat()
            with open(target_log, "a", encoding="utf-8") as f:
                for line in real_warnings:
                    f.write(f"[{timestamp}] {line}\n")
        except OSError:
            # Do not crash if logging fails
            pass

    filtered_stderr = "\n".join(real_warnings)
    return filtered_stderr, filtered_noise, real_warnings


def get_kicad_env() -> dict[str, str]:
    """Build environment dictionary with required KiCad 10 directory variables."""
    env = os.environ.copy()
    env["KICAD10_SYMBOL_DIR"] = DEFAULT_SYMBOL_DIR
    env["KICAD10_FOOTPRINT_DIR"] = DEFAULT_FOOTPRINT_DIR
    return env


@dataclass
class DrcResult:
    """Structured outcome of a kicad-cli pcb drc execution."""

    outcome: str  # "pass" or "fail"
    exit_code: int
    command: list[str]
    report_path: Path | None = None
    kicad_version: str | None = None
    violations: list[dict[str, Any]] = field(default_factory=list)
    violations_count: int = 0
    unconnected_items: list[dict[str, Any]] = field(default_factory=list)
    unconnected_count: int = 0
    stderr: str = ""
    filtered_noise: list[str] = field(default_factory=list)
    logged_warnings: list[str] = field(default_factory=list)
    raw_report: dict[str, Any] | None = None


@dataclass
class ErcResult:
    """Structured outcome of a kicad-cli sch erc execution."""

    outcome: str  # "pass", "violations_found", or "fail"
    exit_code: int
    command: list[str]
    report_path: Path | None = None
    kicad_version: str | None = None
    violations: list[dict[str, Any]] = field(default_factory=list)
    violations_count: int = 0
    sheets: list[dict[str, Any]] = field(default_factory=list)
    stderr: str = ""
    filtered_noise: list[str] = field(default_factory=list)
    logged_warnings: list[str] = field(default_factory=list)
    raw_report: dict[str, Any] | None = None


def run_pcb_drc(
    source_pcb: str | Path,
    executable: str = DEFAULT_KICAD_CLI,
    severity_all: bool = True,
    log_file: Path | str | None = None,
    timeout_seconds: float = 30.0,
    ignore_types: list[str] | None = None,
) -> DrcResult:
    """Run native KiCad DRC in an isolated temporary staging environment.

    Guarantees the input source_pcb is never modified by running against a staged copy.
    Cleans up all temporary by-products (including KiCad's .kicad_prl files).

    Args:
        source_pcb: Path to input .kicad_pcb file.
        executable: Path to kicad-cli executable.
        severity_all: Whether to pass --severity-all to capture all violation tiers.
        log_file: Custom warning log file destination.
        timeout_seconds: Subprocess timeout in seconds.
        ignore_types: Optional list of violation type strings to filter out.

    Returns:
        DrcResult containing parsed violations, counts, and filtered diagnostics.

    Raises:
        FileNotFoundError: If source_pcb does not exist.
        RuntimeError: If execution fails fatally or report generation fails.
    """
    src_path = Path(source_pcb).resolve()
    if not src_path.exists():
        raise FileNotFoundError(f"Source PCB file not found: {src_path}")

    # Content-hash memoization
    content_hash = hashlib.sha256(src_path.read_bytes()).hexdigest()
    cache_key = (content_hash, severity_all, tuple(sorted(ignore_types or [])))
    if cache_key in _DRC_RESULT_CACHE:
        return copy.deepcopy(_DRC_RESULT_CACHE[cache_key])

    # Isolated staging directory
    with tempfile.TemporaryDirectory(prefix="l2b_pcb_drc_") as tmp_dir_str:
        tmp_dir = Path(tmp_dir_str)
        staged_pcb = tmp_dir / src_path.name
        shutil.copy2(src_path, staged_pcb)

        report_file = tmp_dir / f"{src_path.stem}.drc.json"

        cmd = [
            executable,
            "pcb",
            "drc",
            "--format",
            "json",
            "--output",
            str(report_file),
        ]
        if severity_all:
            cmd.append("--severity-all")
        cmd.append(str(staged_pcb))

        env = get_kicad_env()

        proc = subprocess.run(
            cmd,
            check=False,
            capture_output=True,
            text=True,
            env=env,
            timeout=timeout_seconds,
        )

        filtered_stderr, filtered_noise, logged_warnings = filter_kicad_stderr(
            proc.stderr, log_file=log_file
        )

        raw_report: dict[str, Any] | None = None
        violations: list[dict[str, Any]] = []
        unconnected: list[dict[str, Any]] = []
        kicad_ver: str | None = None

        if report_file.exists():
            try:
                with open(report_file, "r", encoding="utf-8") as f:
                    raw_report = json.load(f)
                kicad_ver = raw_report.get("kicad_version")
                violations = raw_report.get("violations") or []
                unconnected = raw_report.get("unconnected_items") or []
            except (json.JSONDecodeError, OSError) as err:
                if proc.returncode == 0:
                    raise RuntimeError(f"KiCad DRC produced unparseable JSON report: {err}")

        if ignore_types:
            ignored_set = set(ignore_types)
            violations = [v for v in violations if v.get("type") not in ignored_set]
            unconnected = [u for u in unconnected if u.get("type") not in ignored_set]

        # Non-zero exit code when report wasn't generated indicates operational failure
        if proc.returncode != 0 and raw_report is None:
            res_fail = DrcResult(
                outcome="fail",
                exit_code=proc.returncode,
                command=cmd,
                stderr=filtered_stderr,
                filtered_noise=filtered_noise,
                logged_warnings=logged_warnings,
            )
            _DRC_RESULT_CACHE[cache_key] = copy.deepcopy(res_fail)
            return res_fail

        res_ok = DrcResult(
            outcome="pass" if len(violations) == 0 else "violations_found",
            exit_code=proc.returncode,
            command=cmd,
            kicad_version=kicad_ver,
            violations=violations,
            violations_count=len(violations),
            unconnected_items=unconnected,
            unconnected_count=len(unconnected),
            stderr=filtered_stderr,
            filtered_noise=filtered_noise,
            logged_warnings=logged_warnings,
            raw_report=raw_report,
        )
        _DRC_RESULT_CACHE[cache_key] = copy.deepcopy(res_ok)
        return res_ok


def run_schematic_erc(
    source_sch: str | Path,
    executable: str = DEFAULT_KICAD_CLI,
    severity_all: bool = True,
    log_file: Path | str | None = None,
    timeout_seconds: float = 30.0,
    ignore_types: list[str] | None = None,
) -> ErcResult:
    """Run native KiCad ERC in an isolated temporary staging environment.

    Guarantees the input source_sch is never modified by running against a staged copy.
    Cleans up all temporary by-products.

    Args:
        source_sch: Path to input .kicad_sch file.
        executable: Path to kicad-cli executable.
        severity_all: Whether to pass --severity-all to capture all violation tiers.
        log_file: Custom warning log file destination.
        timeout_seconds: Subprocess timeout in seconds.
        ignore_types: Optional list of violation type strings to filter out.

    Returns:
        ErcResult containing parsed violations, counts, and filtered diagnostics.

    Raises:
        FileNotFoundError: If source_sch does not exist.
        RuntimeError: If execution fails fatally or report generation fails.
    """
    src_path = Path(source_sch).resolve()
    if not src_path.exists():
        raise FileNotFoundError(f"Source schematic file not found: {src_path}")

    # Content-hash memoization
    content_hash = hashlib.sha256(src_path.read_bytes()).hexdigest()
    cache_key = (content_hash, severity_all, tuple(sorted(ignore_types or [])))
    if cache_key in _ERC_RESULT_CACHE:
        return copy.deepcopy(_ERC_RESULT_CACHE[cache_key])

    # Isolated staging directory
    with tempfile.TemporaryDirectory(prefix="l2b_sch_erc_") as tmp_dir_str:
        tmp_dir = Path(tmp_dir_str)
        staged_sch = tmp_dir / src_path.name
        shutil.copy2(src_path, staged_sch)

        report_file = tmp_dir / f"{src_path.stem}.erc.json"

        cmd = [
            executable,
            "sch",
            "erc",
            "--format",
            "json",
            "--output",
            str(report_file),
        ]
        if severity_all:
            cmd.append("--severity-all")
        cmd.append(str(staged_sch))

        env = get_kicad_env()

        proc = subprocess.run(
            cmd,
            check=False,
            capture_output=True,
            text=True,
            env=env,
            timeout=timeout_seconds,
        )

        filtered_stderr, filtered_noise, logged_warnings = filter_kicad_stderr(
            proc.stderr, log_file=log_file
        )

        raw_report: dict[str, Any] | None = None
        sheets: list[dict[str, Any]] = []
        violations: list[dict[str, Any]] = []
        kicad_ver: str | None = None

        if report_file.exists():
            try:
                with open(report_file, "r", encoding="utf-8") as f:
                    raw_report = json.load(f)
                kicad_ver = raw_report.get("kicad_version")
                sheets = raw_report.get("sheets") or []
                for sheet in sheets:
                    for v in sheet.get("violations") or []:
                        violations.append(v)
            except (json.JSONDecodeError, OSError) as err:
                if proc.returncode == 0:
                    raise RuntimeError(f"KiCad ERC produced unparseable JSON report: {err}")

        if ignore_types:
            ignored_set = set(ignore_types)
            violations = [v for v in violations if v.get("type") not in ignored_set]

        # Non-zero exit code when report wasn't generated indicates operational failure
        if proc.returncode != 0 and raw_report is None:
            res_fail = ErcResult(
                outcome="fail",
                exit_code=proc.returncode,
                command=cmd,
                stderr=filtered_stderr,
                filtered_noise=filtered_noise,
                logged_warnings=logged_warnings,
            )
            _ERC_RESULT_CACHE[cache_key] = copy.deepcopy(res_fail)
            return res_fail

        res_ok = ErcResult(
            outcome="pass" if len(violations) == 0 else "violations_found",
            exit_code=proc.returncode,
            command=cmd,
            kicad_version=kicad_ver,
            violations=violations,
            violations_count=len(violations),
            sheets=sheets,
            stderr=filtered_stderr,
            filtered_noise=filtered_noise,
            logged_warnings=logged_warnings,
            raw_report=raw_report,
        )
        _ERC_RESULT_CACHE[cache_key] = copy.deepcopy(res_ok)
        return res_ok


def export_schematic_netlist(
    source_sch: str | Path,
    output_path: str | Path | None = None,
    executable: str = DEFAULT_KICAD_CLI,
    log_file: Path | str | None = None,
    timeout_seconds: float = 30.0,
) -> str:
    """Export native KiCad S-expression netlist (.net) from a schematic file.

    Runs in temporary staging and returns the exported netlist string.
    """
    src_path = Path(source_sch).resolve()
    if not src_path.exists():
        raise FileNotFoundError(f"Source schematic file not found: {src_path}")

    with tempfile.TemporaryDirectory(prefix="l2b_sch_netlist_") as tmp_dir_str:
        tmp_dir = Path(tmp_dir_str)
        staged_sch = tmp_dir / src_path.name
        shutil.copy2(src_path, staged_sch)

        staged_out = tmp_dir / f"{src_path.stem}.net"

        cmd = [
            executable,
            "sch",
            "export",
            "netlist",
            "--format",
            "kicadsexpr",
            "--output",
            str(staged_out),
            str(staged_sch),
        ]

        env = get_kicad_env()

        proc = subprocess.run(
            cmd,
            check=False,
            capture_output=True,
            text=True,
            env=env,
            timeout=timeout_seconds,
        )

        filter_kicad_stderr(proc.stderr, log_file=log_file)

        if proc.returncode != 0 or not staged_out.exists():
            raise RuntimeError(
                f"kicad-cli sch export netlist failed with code {proc.returncode}: {proc.stderr}"
            )

        netlist_text = staged_out.read_text(encoding="utf-8")

        if output_path:
            out_p = Path(output_path)
            out_p.parent.mkdir(parents=True, exist_ok=True)
            out_p.write_text(netlist_text, encoding="utf-8")

        return netlist_text
