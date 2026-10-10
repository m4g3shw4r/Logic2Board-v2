"""Thin subprocess wrapper over `kicad-cli`.

The CLI is the source of truth for what's supported. This module does not
guess — it shells out and reports exactly what happened.
"""
from __future__ import annotations

import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path


class KicadCliError(RuntimeError):
    pass


KICAD_CLI = "kicad-cli"


@dataclass
class CliResult:
    argv: list[str]
    returncode: int
    stdout: str
    stderr: str

    @property
    def ok(self) -> bool:
        return self.returncode == 0

    def describe_failure(self) -> str:
        lines = [f"command failed (exit {self.returncode}):"]
        lines.append(f"  argv: {' '.join(self.argv)}")
        if self.stderr.strip():
            lines.append(f"  stderr: {self.stderr.strip()[:500]}")
        if self.stdout.strip():
            lines.append(f"  stdout: {self.stdout.strip()[:500]}")
        return "\n".join(lines)


def _which_kicad_cli() -> str:
    path = shutil.which(KICAD_CLI)
    if not path:
        raise KicadCliError(
            f"{KICAD_CLI!r} not found on PATH. Install KiCad 8+ or ensure "
            f"kicad-cli is on PATH."
        )
    return path


def version() -> str:
    binary = _which_kicad_cli()
    r = subprocess.run([binary, "--version"], capture_output=True, text=True)
    return r.stdout.strip() or r.stderr.strip()


def _run(argv: list[str], timeout_s: float = 300.0) -> CliResult:
    binary = _which_kicad_cli()
    full = [binary, *argv]
    try:
        r = subprocess.run(
            full,
            capture_output=True,
            text=True,
            timeout=timeout_s,
        )
    except subprocess.TimeoutExpired as e:
        raise KicadCliError(
            f"kicad-cli timed out after {timeout_s}s: {' '.join(argv)}"
        ) from e
    return CliResult(
        argv=full,
        returncode=r.returncode,
        stdout=r.stdout,
        stderr=r.stderr,
    )


# --------------------------------------------------------------- imports

# Formats that `kicad-cli pcb import` accepts.
PCB_IMPORT_FORMATS = frozenset({
    "auto", "pads", "altium", "eagle", "cadstar",
    "fabmaster", "pcad", "solidworks",
})


def import_pcb(
    input_file: Path,
    output_file: Path,
    *,
    input_format: str = "auto",
    report_format: str = "json",
    report_file: Path | None = None,
    timeout_s: float = 300.0,
) -> CliResult:
    """Import a non-KiCad PCB into KiCad format.

    Always requests a JSON report unless report_format is "none", so the
    pipeline can surface exactly what was converted and what was dropped.
    """
    if input_format not in PCB_IMPORT_FORMATS:
        raise KicadCliError(
            f"unknown import format {input_format!r}; "
            f"supported: {sorted(PCB_IMPORT_FORMATS)}"
        )
    argv = ["pcb", "import", str(input_file), "-o", str(output_file)]
    argv += ["--format", input_format]
    argv += ["--report-format", report_format]
    if report_file is not None:
        argv += ["--report-file", str(report_file)]
    return _run(argv, timeout_s=timeout_s)


# -------------------------------------------------------------- exports

# Confirmed from `kicad-cli pcb export --help` (KiCad 10.0.6).
PCB_EXPORT_FORMATS = frozenset({
    "3dpdf", "brep", "drill", "dxf", "gencad", "gerbers", "glb", "hpgl",
    "ipc2581", "ipcd356", "odb", "pdf", "ply", "pos", "ps", "stats",
    "step", "stl", "stpz", "svg", "u3d", "vrml", "xao",
})

# Confirmed from `kicad-cli sch export --help`.
SCH_EXPORT_FORMATS = frozenset({
    "bom", "dxf", "hpgl", "netlist", "pdf", "ps", "python-bom", "svg",
})


def export_pcb(
    board_file: Path,
    export_format: str,
    *,
    output: Path,
    extra_args: list[str] | None = None,
    timeout_s: float = 600.0,
) -> CliResult:
    """Run `kicad-cli pcb export <format>`.

    `output` semantics vary by format: some take a directory (gerbers,
    drill, odb), others a file (step, ipc2581, pos). We pass it as
    --output and let kicad-cli decide.
    """
    if export_format not in PCB_EXPORT_FORMATS:
        raise KicadCliError(
            f"unknown pcb export format {export_format!r}; "
            f"supported: {sorted(PCB_EXPORT_FORMATS)}"
        )
    output.parent.mkdir(parents=True, exist_ok=True) if output.suffix else output.mkdir(parents=True, exist_ok=True)
    argv = ["pcb", "export", export_format, str(board_file), "--output", str(output)]
    if extra_args:
        argv += extra_args
    return _run(argv, timeout_s=timeout_s)


def export_sch(
    sch_file: Path,
    export_format: str,
    *,
    output: Path,
    extra_args: list[str] | None = None,
    timeout_s: float = 600.0,
) -> CliResult:
    if export_format not in SCH_EXPORT_FORMATS:
        raise KicadCliError(
            f"unknown sch export format {export_format!r}; "
            f"supported: {sorted(SCH_EXPORT_FORMATS)}"
        )
    if not output.suffix:
        output.mkdir(parents=True, exist_ok=True)
    else:
        output.parent.mkdir(parents=True, exist_ok=True)
    argv = ["sch", "export", export_format, str(sch_file), "--output", str(output)]
    if extra_args:
        argv += extra_args
    return _run(argv, timeout_s=timeout_s)
