"""Conversion workflows for unqualified engineering inspection.

Raw conversion success means only that the operation completed. It does not qualify
the design or manufacturing output for fabrication or grant release approval.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from src.core.release_policy import FabricationReleaseUnavailable, refuse_fabrication_release

from .kicad_cli import (
    KicadCliError,
    export_pcb,
    export_sch,
    import_pcb,
)


@dataclass
class ConversionStep:
    name: str
    command: list[str]
    ok: bool
    duration_s: float
    output_path: str
    stderr_tail: str = ""


@dataclass
class ConversionResult:
    operation: str
    source: Path
    output_dir: Path
    steps: list[ConversionStep] = field(default_factory=list)
    import_report: dict | None = None
    errors: list[str] = field(default_factory=list)
    duration_s: float = 0.0

    @property
    def ok(self) -> bool:
        return not self.errors and all(s.ok for s in self.steps)

    def summary(self) -> str:
        lines = [
            f"Operation: {self.operation}",
            f"Source:    {self.source}",
            f"Output:    {self.output_dir}",
            f"Duration:  {self.duration_s:.1f}s",
            f"Steps:     {sum(1 for s in self.steps if s.ok)}/{len(self.steps)} ok",
        ]
        for s in self.steps:
            mark = "OK " if s.ok else "ERR"
            lines.append(f"  [{mark}] {s.name}  ({s.duration_s:.1f}s)  -> {s.output_path}")
        if self.errors:
            lines.append("")
            lines.append("Errors:")
            for e in self.errors[:5]:
                lines.append(f"  - {e}")
        return "\n".join(lines)


def _write_report(result: ConversionResult) -> Path:
    report_path = result.output_dir / "conversion_report.yaml"
    data = {
        "operation": result.operation,
        "source": str(result.source),
        "output_dir": str(result.output_dir),
        "ok": result.ok,
        "duration_s": result.duration_s,
        "steps": [
            {
                "name": s.name,
                "command": s.command,
                "ok": s.ok,
                "duration_s": s.duration_s,
                "output": s.output_path,
                "stderr_tail": s.stderr_tail,
            }
            for s in result.steps
        ],
        "errors": result.errors,
    }
    if result.import_report is not None:
        data["import_report"] = result.import_report
    report_path.write_text(
        yaml.safe_dump(data, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    return report_path


# --------------------------------------------------------------- imports


def import_board(
    input_file: Path,
    output_dir: Path,
    *,
    input_format: str = "auto",
    output_name: str | None = None,
) -> ConversionResult:
    """Import a non-KiCad PCB file into a .kicad_pcb.

    Uses `kicad-cli pcb import`, which natively supports Altium, Eagle,
    Cadstar, Fabmaster, PCAD, and Solidworks. Emits a JSON conversion
    report from kicad-cli so the loss is visible.
    """
    start = time.time()
    input_file = Path(input_file).resolve()
    output_dir = Path(output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    if output_name is None:
        output_name = input_file.stem + ".kicad_pcb"
    output_file = output_dir / output_name
    import_report_path = output_dir / "import_report.json"

    result = ConversionResult(
        operation="import",
        source=input_file,
        output_dir=output_dir,
    )

    t0 = time.time()
    try:
        cli_result = import_pcb(
            input_file,
            output_file,
            input_format=input_format,
            report_format="json",
            report_file=import_report_path,
        )
    except KicadCliError as e:
        result.errors.append(str(e))
        result.duration_s = time.time() - start
        _write_report(result)
        return result

    step = ConversionStep(
        name=f"import ({input_format})",
        command=cli_result.argv,
        ok=cli_result.ok,
        duration_s=time.time() - t0,
        output_path=str(output_file),
        stderr_tail=cli_result.stderr.strip()[-500:] if cli_result.stderr else "",
    )
    result.steps.append(step)
    if not cli_result.ok:
        result.errors.append(cli_result.describe_failure())

    # Load the JSON report if present
    if import_report_path.exists():
        try:
            result.import_report = json.loads(import_report_path.read_text())
        except Exception:
            pass

    result.duration_s = time.time() - start
    _write_report(result)
    return result


# --------------------------------------------------------------- exports


def _step(
    name: str,
    fn,
    *args,
    **kwargs,
) -> ConversionStep:
    t0 = time.time()
    try:
        cli_result = fn(*args, **kwargs)
        return ConversionStep(
            name=name,
            command=cli_result.argv,
            ok=cli_result.ok,
            duration_s=time.time() - t0,
            output_path=str(kwargs.get("output", "")),
            stderr_tail=cli_result.stderr.strip()[-500:] if cli_result.stderr else "",
        )
    except KicadCliError as e:
        return ConversionStep(
            name=name,
            command=[],
            ok=False,
            duration_s=time.time() - t0,
            output_path=str(kwargs.get("output", "")),
            stderr_tail=str(e),
        )


def fab_package(board_file: Path, output_dir: Path) -> ConversionResult:
    """Return a failed result without resolving paths, exporting, or writing reports.

    The original board_file and output_dir are retained in the result. The shared
    release refusal is its only error, and no conversion steps run.
    """
    try:
        refuse_fabrication_release()
    except FabricationReleaseUnavailable as error:
        return ConversionResult(
            operation="fab_package",
            source=board_file,
            output_dir=output_dir,
            errors=[str(error)],
        )


def _render_unqualified_fab_package(board_file: Path, output_dir: Path) -> ConversionResult:
    """Render legacy exports for internal tests; these outputs do not grant release approval."""
    start = time.time()
    board_file = Path(board_file).resolve()
    output_dir = Path(output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    result = ConversionResult(
        operation="fab_package",
        source=board_file,
        output_dir=output_dir,
    )

    outputs = [
        ("gerbers", output_dir / "gerbers"),
        ("drill",   output_dir / "drill"),
        ("pos",     output_dir / "board-pos.csv"),
        ("ipc2581", output_dir / "board.xml"),
    ]

    for name, path in outputs:
        step = _step(
            name=name,
            fn=export_pcb,
            board_file=board_file,
            export_format=name,
            output=path,
        )
        result.steps.append(step)
        if not step.ok:
            result.errors.append(f"{name}: {step.stderr_tail}")

    result.duration_s = time.time() - start
    _write_report(result)
    return result


def mech_package(board_file: Path, output_dir: Path) -> ConversionResult:
    """Mechanical deliverables: STEP, STEPZ, and BREP."""
    start = time.time()
    board_file = Path(board_file).resolve()
    output_dir = Path(output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    result = ConversionResult(
        operation="mech_package",
        source=board_file,
        output_dir=output_dir,
    )

    outputs = [
        ("step", output_dir / "board.step"),
        ("stpz", output_dir / "board.stpz"),
        ("brep", output_dir / "board.brep"),
    ]

    for name, path in outputs:
        step = _step(
            name=name,
            fn=export_pcb,
            board_file=board_file,
            export_format=name,
            output=path,
        )
        result.steps.append(step)
        if not step.ok:
            result.errors.append(f"{name}: {step.stderr_tail}")

    result.duration_s = time.time() - start
    _write_report(result)
    return result


def export_raw(
    input_file: Path,
    export_format: str,
    output: Path,
    *,
    is_schematic: bool = False,
) -> ConversionResult:
    start = time.time()
    input_file = Path(input_file).resolve()
    output = Path(output).resolve()

    output_dir = output if output.is_dir() else output.parent
    output_dir.mkdir(parents=True, exist_ok=True)

    result = ConversionResult(
        operation=f"export:{export_format}",
        source=input_file,
        output_dir=output_dir,
    )

    t0 = time.time()
    try:
        if is_schematic:
            cli_result = export_sch(input_file, export_format, output=output)
        else:
            cli_result = export_pcb(input_file, export_format, output=output)
        step = ConversionStep(
            name=export_format,
            command=cli_result.argv,
            ok=cli_result.ok,
            duration_s=time.time() - t0,
            output_path=str(output),
            stderr_tail=cli_result.stderr.strip()[-500:] if cli_result.stderr else "",
        )
    except KicadCliError as e:
        step = ConversionStep(
            name=export_format,
            command=[],
            ok=False,
            duration_s=time.time() - t0,
            output_path=str(output),
            stderr_tail=str(e),
        )

    result.steps.append(step)
    if not step.ok:
        result.errors.append(step.stderr_tail)

    result.duration_s = time.time() - start
    _write_report(result)
    return result
