"""Tests for the format converter.

Real conversion tests are marked `network`-adjacent because they shell
out to kicad-cli, which needs a working KiCad install. Tests that don't
require a board are marked `slow` and run by default; tests that need
one are marked `network` and skipped.
"""
from pathlib import Path

import pytest

from src.tools.format_convert.kicad_cli import (
    PCB_EXPORT_FORMATS,
    PCB_IMPORT_FORMATS,
    SCH_EXPORT_FORMATS,
    version,
)


def test_kicad_cli_present():
    v = version()
    assert v, "kicad-cli --version returned empty"


def test_import_formats_include_common_tools():
    for name in ("altium", "eagle", "cadstar", "pcad", "solidworks"):
        assert name in PCB_IMPORT_FORMATS, f"{name} missing from import formats"


def test_export_formats_include_fab_bundle():
    for name in ("gerbers", "drill", "pos", "ipc2581", "odb", "step"):
        assert name in PCB_EXPORT_FORMATS, f"{name} missing from export formats"


def test_sch_export_formats():
    for name in ("netlist", "bom", "pdf", "svg"):
        assert name in SCH_EXPORT_FORMATS, f"{name} missing from sch export"


FIXTURE = Path("tests/fixtures/kicad/demos/sonde_xilinx.kicad_pcb")


@pytest.mark.network
def test_fab_package_produces_gerbers(tmp_path: Path):
    from src.tools.format_convert.pipeline import fab_package
    if not FIXTURE.exists():
        pytest.skip(f"fixture missing: {FIXTURE}")
    result = fab_package(FIXTURE, tmp_path / "fab")
    assert result.ok, result.summary()
    assert (tmp_path / "fab" / "conversion_report.yaml").exists()
    assert (tmp_path / "fab" / "gerbers").exists()
    assert any((tmp_path / "fab" / "gerbers").iterdir()), "gerbers dir is empty"


@pytest.mark.network
def test_import_unrecognized_format_errors_gracefully(tmp_path: Path):
    from src.tools.format_convert.pipeline import import_board
    fake = tmp_path / "bogus.SchDoc"
    fake.write_text("not a real altium file")
    result = import_board(fake, tmp_path / "out", input_format="altium")
    # Either kicad-cli errors, or it produces an empty board — either way
    # we must NOT crash; a report must be written.
    assert (tmp_path / "out" / "conversion_report.yaml").exists()
