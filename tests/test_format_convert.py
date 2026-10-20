"""Tests for the format converter.

Tests that shell out to kicad-cli are marked network (skipped by default
via pytest addopts -m 'not network'). Run them explicitly with:
    pytest tests/test_format_convert.py -m network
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


def test_import_unrecognized_format_errors_gracefully(tmp_path: Path):
    from src.tools.format_convert.pipeline import import_board
    fake = tmp_path / "bogus.SchDoc"
    fake.write_text("not a real altium file")
    result = import_board(fake, tmp_path / "out", input_format="altium")
    assert (tmp_path / "out" / "conversion_report.yaml").exists()
    assert not result.ok


@pytest.mark.network
def test_import_eagle_minimal(tmp_path: Path):
    from src.tools.format_convert.pipeline import import_board
    fixture = Path("tests/fixtures/eagle/minimal.brd")
    if not fixture.exists():
        pytest.skip(f"fixture missing: {fixture}")
    result = import_board(fixture, tmp_path / "out", input_format="eagle")
    assert result.ok, result.summary()
    kicad_file = tmp_path / "out" / "minimal.kicad_pcb"
    assert kicad_file.exists()
    assert kicad_file.stat().st_size > 1000
    assert result.import_report is not None
    assert "layer_mapping" in result.import_report
    assert not result.import_report.get("errors")


@pytest.mark.network
def test_unqualified_converter_renderer_produces_gerbers(tmp_path: Path):
    """Preserve native export coverage without claiming release approval."""
    from src.tools.format_convert.pipeline import _render_unqualified_fab_package
    fixture = Path("tests/fixtures/kicad/demos/sonde_xilinx.kicad_pcb")
    if not fixture.exists():
        pytest.skip(f"fixture missing: {fixture}")
    result = _render_unqualified_fab_package(fixture, tmp_path / "fab")
    assert result.ok, result.summary()
    assert (tmp_path / "fab" / "conversion_report.yaml").exists()
    assert (tmp_path / "fab" / "gerbers").exists()
    assert any((tmp_path / "fab" / "gerbers").iterdir()), "gerbers dir is empty"
