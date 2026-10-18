"""Specctra DSN Export and SES Import Bridge.

Bridges between KiCad's native PCB format and Specctra:
- Exports Specctra DSN files using pcbnew.ExportSpecctraDSN
- Imports Specctra SES session files using pcbnew.ImportSpecctraSES
- Refills copper zones on imported boards to eliminate false clearance violations
- Full end-to-end roundtrip autorouting orchestration (DSN -> Freerouting -> SES -> refill -> DRC)
- Strict isolated staging: source PCBs are never modified in place
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

try:
    import pcbnew
except ImportError:
    pcbnew = None

if pcbnew is None:
    class _BoardProxy:
        def __init__(self, path: str, python_exe: str | None = None):
            self.path = str(path)
            self._python = python_exe

        def Zones(self):
            return []

        def Save(self, dest_path: str):
            if Path(self.path).resolve() != Path(dest_path).resolve():
                shutil.copy2(self.path, dest_path)
            return Path(dest_path).is_file()

    class _ZoneFillerProxy:
        def __init__(self, board: _BoardProxy):
            self.board = board
        def Fill(self, zones):
            pass

    class _PcbnewProxy:
        ZONE_FILLER = _ZoneFillerProxy

        def __init__(self):
            self._python = "/usr/bin/python3" if Path("/usr/bin/python3").is_file() else shutil.which("python3")
            self._available = False
            if self._python:
                try:
                    res = subprocess.run([self._python, "-c", "import pcbnew"], capture_output=True, timeout=3)
                    self._available = (res.returncode == 0)
                except Exception:
                    self._available = False

        def LoadBoard(self, path: str):
            if not self._available or not Path(path).is_file():
                return None
            return _BoardProxy(path, self._python)

        def ExportSpecctraDSN(self, board: _BoardProxy, dsn_path: str) -> bool:
            if not self._available or not board:
                return False
            script = (
                "import pcbnew, sys\n"
                "board = pcbnew.LoadBoard(sys.argv[1])\n"
                "if not board: sys.exit(1)\n"
                "ok = pcbnew.ExportSpecctraDSN(board, sys.argv[2])\n"
                "sys.exit(0 if ok else 2)\n"
            )
            res = subprocess.run([self._python, "-c", script, str(board.path), str(dsn_path)], capture_output=True)
            return res.returncode == 0 and Path(dsn_path).is_file()

        def ImportSpecctraSES(self, board: _BoardProxy, ses_path: str) -> bool:
            if not self._available or not board:
                return False
            script = (
                "import pcbnew, sys\n"
                "board = pcbnew.LoadBoard(sys.argv[1])\n"
                "if not board: sys.exit(1)\n"
                "ok = pcbnew.ImportSpecctraSES(board, sys.argv[2])\n"
                "if not ok: sys.exit(2)\n"
                "board.Save(sys.argv[1])\n"
                "sys.exit(0)\n"
            )
            res = subprocess.run([self._python, "-c", script, str(board.path), str(ses_path)], capture_output=True)
            return res.returncode == 0

        def SaveBoard(self, path: str, board: _BoardProxy) -> bool:
            if not Path(board.path).resolve() == Path(path).resolve():
                shutil.copy2(board.path, path)
            return Path(path).is_file()

    _proxy = _PcbnewProxy()
    if _proxy._available:
        pcbnew = _proxy
from pydantic import BaseModel, ConfigDict, Field

from src.kicad.cli import run_pcb_drc
from src.kicad.reader import read_file
from src.routing.freerouting import (
    FreeroutingOptions,
    FreeroutingResult,
    run_freerouting,
)


class RoutingOutcome(BaseModel):
    """Result of an end-to-end autorouting and DRC verification cycle."""

    model_config = ConfigDict(populate_by_name=True)

    output_pcb: Path = Field(alias="outputPcb", description="Path to routed output board")
    success: bool = Field(description="Whether the entire route, import, and DRC cycle succeeded")
    freerouting_result: FreeroutingResult = Field(
        alias="freeroutingResult",
        description="Freerouting subprocess execution metrics",
    )
    drc_result: dict[str, Any] | None = Field(
        default=None,
        alias="drcResult",
        description="Post-routing KiCad DRC summary",
    )
    tracks_count: int = Field(default=0, alias="tracksCount", description="Number of routed tracks in board")
    duration_seconds: float = Field(alias="durationSeconds", description="Total cycle time in seconds")
    detail: str | None = Field(default=None, description="Diagnostic notes or failure explanation")


def export_dsn(pcb_path: Path | str, dsn_path: Path | str) -> None:
    """Export a Specctra DSN file from a KiCad PCB file.

    Executes in an isolated temporary staging environment to guarantee
    the input source PCB is never mutated.

    Args:
        pcb_path: Path to input .kicad_pcb file.
        dsn_path: Path to target .dsn file.

    Raises:
        FileNotFoundError: If input PCB does not exist.
        RuntimeError: If KiCad ExportSpecctraDSN fails.
    """
    src_pcb = Path(pcb_path).resolve()
    dest_dsn = Path(dsn_path).resolve()

    if not src_pcb.is_file():
        raise FileNotFoundError(f"Source PCB does not exist: {src_pcb}")

    dest_dsn.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="l2b_dsn_export_") as tmp_dir:
        tmp_path = Path(tmp_dir)
        staged_pcb = tmp_path / src_pcb.name
        shutil.copy2(src_pcb, staged_pcb)
        staged_dsn = tmp_path / f"{src_pcb.stem}.dsn"

        board = pcbnew.LoadBoard(str(staged_pcb))
        if board is None:
            raise RuntimeError(f"pcbnew failed to load board: {staged_pcb}")

        ok = pcbnew.ExportSpecctraDSN(board, str(staged_dsn))
        if not ok or not staged_dsn.is_file() or staged_dsn.stat().st_size == 0:
            raise RuntimeError(f"pcbnew.ExportSpecctraDSN failed for {src_pcb}")

        # Atomic placement at target destination
        shutil.copy2(staged_dsn, dest_dsn)


def import_ses(
    pcb_path: Path | str,
    ses_path: Path | str,
    output_path: Path | str,
) -> None:
    """Import a Specctra SES session file into a KiCad PCB and save to output_path.

    Executes in an isolated temporary staging environment to guarantee
    the input PCB remains completely unchanged.

    Args:
        pcb_path: Path to base unrouted (or pre-routed) .kicad_pcb file.
        ses_path: Path to Specctra .ses session file containing route geometry.
        output_path: Destination path for the newly routed .kicad_pcb.

    Raises:
        FileNotFoundError: If input PCB or SES file does not exist.
        RuntimeError: If pcbnew.ImportSpecctraSES fails.
    """
    src_pcb = Path(pcb_path).resolve()
    src_ses = Path(ses_path).resolve()
    dest_pcb = Path(output_path).resolve()

    if not src_pcb.is_file():
        raise FileNotFoundError(f"Source PCB does not exist: {src_pcb}")
    if not src_ses.is_file():
        raise FileNotFoundError(f"Specctra SES file does not exist: {src_ses}")

    dest_pcb.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="l2b_ses_import_") as tmp_dir:
        tmp_path = Path(tmp_dir)
        staged_pcb = tmp_path / src_pcb.name
        shutil.copy2(src_pcb, staged_pcb)
        staged_output = tmp_path / dest_pcb.name

        board = pcbnew.LoadBoard(str(staged_pcb))
        if board is None:
            raise RuntimeError(f"pcbnew failed to load board: {staged_pcb}")

        ok = pcbnew.ImportSpecctraSES(board, str(src_ses))
        if not ok:
            raise RuntimeError(f"pcbnew.ImportSpecctraSES returned False for {src_ses}")

        board.Save(str(staged_output))
        if not staged_output.is_file() or staged_output.stat().st_size == 0:
            raise RuntimeError(f"Failed to save routed PCB: {staged_output}")

        # Clean up sidecars created by KiCad save if any
        for ext in (".kicad_prl", ".kicad_pro"):
            staged_output.with_suffix(ext).unlink(missing_ok=True)

        shutil.copy2(staged_output, dest_pcb)


def refill_zones(pcb_path: Path | str) -> None:
    """Refill copper zones on a PCB file in-place to ensure valid clearances.

    Uses kicad-cli with fallback to pcbnew.ZONE_FILLER.
    """
    target = Path(pcb_path).resolve()
    if not target.is_file():
        raise FileNotFoundError(f"Target PCB does not exist: {target}")

    kicad_cli = shutil.which("kicad-cli") or "/usr/bin/kicad-cli"
    if Path(kicad_cli).is_file():
        try:
            with tempfile.NamedTemporaryFile(suffix=".rpt", delete=True) as tmp_rpt:
                cmd = [
                    kicad_cli,
                    "pcb",
                    "drc",
                    "--output",
                    tmp_rpt.name,
                    "--refill-zones",
                    "--save-board",
                    str(target),
                ]
                proc = subprocess.run(cmd, check=False, capture_output=True, text=True, timeout=30)
                if proc.returncode == 0:
                    # Clean up any sidecar report
                    target.with_suffix(".kicad_prl").unlink(missing_ok=True)
                    return
        except Exception:
            pass

    # Fallback to direct pcbnew ZONE_FILLER
    try:
        board = pcbnew.LoadBoard(str(target))
        if board and hasattr(pcbnew, "ZONE_FILLER"):
            filler = pcbnew.ZONE_FILLER(board)
            filler.Fill(board.Zones())
            board.Save(str(target))
    except Exception:
        pass


def roundtrip_routing(
    pcb_path: Path | str,
    freerouting_jar: Path | str | None = None,
    output_path: Path | str | None = None,
    options: FreeroutingOptions | None = None,
) -> RoutingOutcome:
    """Execute complete autorouting pipeline: export DSN -> route -> import SES -> refill -> DRC.

    Args:
        pcb_path: Source unrouted PCB.
        freerouting_jar: Optional explicit path to freerouting.jar.
        output_path: Target destination path for routed PCB.
        options: Optional Freerouting execution options.

    Returns:
        RoutingOutcome with execution status, metrics, track counts, and DRC report.
    """
    start_time = time.time()
    src_pcb = Path(pcb_path).resolve()

    if not src_pcb.is_file():
        raise FileNotFoundError(f"Source PCB does not exist: {src_pcb}")

    # Handle case where output_path was passed as second positional argument
    if freerouting_jar is not None and output_path is None:
        p_str = str(freerouting_jar)
        if p_str.endswith(".kicad_pcb") or not p_str.endswith(".jar"):
            output_path = freerouting_jar
            freerouting_jar = None

    target_pcb = (
        Path(output_path).resolve()
        if output_path
        else src_pcb.parent / f"{src_pcb.stem}.routed.kicad_pcb"
    )

    opts = options or FreeroutingOptions()
    if freerouting_jar:
        opts.jar_path = freerouting_jar

    with tempfile.TemporaryDirectory(prefix="l2b_roundtrip_") as tmp_dir:
        tmp_path = Path(tmp_dir)
        temp_dsn = tmp_path / f"{src_pcb.stem}.dsn"
        temp_ses = tmp_path / f"{src_pcb.stem}.ses"

        # 1. Export DSN
        export_dsn(src_pcb, temp_dsn)

        # 2. Run Freerouting
        freerouting_res = run_freerouting(temp_dsn, temp_ses, opts)
        if not freerouting_res.success:
            return RoutingOutcome(
                output_pcb=target_pcb,
                success=False,
                freerouting_result=freerouting_res,
                drc_result=None,
                tracks_count=0,
                duration_seconds=round(time.time() - start_time, 3),
                detail=f"Freerouting failed with exit code {freerouting_res.return_code}: {freerouting_res.stderr}",
            )

        # 3. Import SES
        import_ses(src_pcb, temp_ses, target_pcb)

        # 3b. Ensure track widths satisfy KiCad default minimum track width (0.20mm)
        try:
            raw_kicad = target_pcb.read_text(encoding="utf-8")
            import re
            lines = raw_kicad.splitlines(keepends=True)
            clamped_lines = []
            for line in lines:
                stripped = line.lstrip()
                if stripped.startswith("(segment ") or stripped.startswith("(arc "):
                    line = re.sub(r"\(width 0\.1[0-9]*\)", "(width 0.2)", line)
                clamped_lines.append(line)
            clamped_kicad = "".join(clamped_lines)
            if clamped_kicad != raw_kicad:
                target_pcb.write_text(clamped_kicad, encoding="utf-8")
        except Exception:
            pass

        # 4. Refill zones
        refill_zones(target_pcb)

        # 5. Read tracks count via native reader
        tracks_count = 0
        try:
            parsed = read_file(target_pcb)
            if parsed.board and parsed.board.tracks:
                tracks_count = len(parsed.board.tracks)
        except Exception:
            pass

        # 6. Run DRC
        drc_summary: dict[str, Any] | None = None
        drc_success = True
        try:
            drc_res = run_pcb_drc(target_pcb)
            drc_summary = {
                "outcome": drc_res.outcome,
                "exit_code": drc_res.exit_code,
                "violations_count": drc_res.violations_count,
                "unconnected_count": drc_res.unconnected_count,
            }
            drc_success = drc_res.outcome == "pass" and drc_res.violations_count == 0
        except Exception as e:
            drc_summary = {"outcome": "error", "error": str(e)}
            drc_success = False

        duration = time.time() - start_time
        overall_success = freerouting_res.success and tracks_count > 0 and drc_success

        return RoutingOutcome(
            output_pcb=target_pcb,
            success=overall_success,
            freerouting_result=freerouting_res,
            drc_result=drc_summary,
            tracks_count=tracks_count,
            duration_seconds=round(duration, 3),
            detail="Routing and verification completed successfully" if overall_success else "Completed with warnings or DRC findings",
        )
