"""Tests for intent parsing, unqualified rendering, CLI inspection, and release refusal.

Verifies:
1. parse_text_to_por intent parsing (rail, mcu, peripherals, crossover, fab, sizing)
2. Private unqualified rendering of Gerbers, drill, BOM, PnP, and legacy checklist
3. l2b build refuses release; separate draft and gate tests retain engineering checks
4. l2b plan, l2b check, l2b release CLI commands
5. Grouped namespace subcommands (l2b lib, l2b kb, l2b fab)

Private renderer calls exercise unqualified output behavior, not release approval.
"""
from __future__ import annotations

import csv
import json
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import pytest

from src.emit.intent import parse_text_to_por
from src.emit.por import SystemPOR, validate_system_por
from src.emit.release import _render_unqualified_fab_bundle, verify_release_checklist


def run_l2b(*args: str) -> subprocess.CompletedProcess[str]:
    """Helper to run the CLI in a subprocess with the virtual environment."""
    return subprocess.run(
        [sys.executable, "-m", "src.cli.main", *args],
        capture_output=True,
        text=True,
        timeout=30,
    )


# ==============================================================================
# Milestone 1 Tests: Intent Parser
# ==============================================================================


def test_intent_parser_full_embedded_system():
    """Verify natural language text with rail, MCU, peripherals, and fab is parsed accurately."""
    text = "12V to 3.3V 1.5A buck with STM32 MCU, I2C BME280 sensor, and UART debug header for JLCPCB"
    por = parse_text_to_por(text, project_name="sensor_node", author="EngCorp")

    assert por.project_name == "sensor_node"
    assert por.author == "EngCorp"
    assert por.target_fab == "jlcpcb"
    assert len(por.rails) == 1

    rail = por.rails[0]
    assert rail.name == "3V3"
    assert rail.vin_v == 12.0
    assert rail.vout_v == 3.3
    assert rail.max_current_a == 1.5
    assert rail.topology == "buck"

    assert por.mcu is not None
    assert por.mcu.ref == "U_MCU"
    assert "STM32" in por.mcu.mpn
    assert por.mcu.vcc_rail == "3V3"

    assert len(por.peripherals) == 2
    periph_map = {p.interface: p for p in por.peripherals}
    assert "I2C" in periph_map
    assert "UART" in periph_map

    # Enforced UART TX->RX crossover
    uart = periph_map["UART"]
    assert uart.connections.get("TX") == "MCU_RX"
    assert uart.connections.get("RX") == "MCU_TX"

    # Validates without errors
    errs = validate_system_por(por)
    assert len(errs) == 0


def test_intent_parser_auto_topology_selection():
    """Verify automatic topology selection for boost and ldo."""
    # Boost: Vout > Vin
    p_boost = parse_text_to_por("3.3V to 5V 1A boost converter")
    assert p_boost.rails[0].topology == "boost"
    assert p_boost.rails[0].vout_v == 5.0

    # LDO: Low drop & power <= 0.4W
    p_ldo = parse_text_to_por("5V -> 3.3V 100mA")
    assert p_ldo.rails[0].topology == "ldo"
    assert p_ldo.rails[0].max_current_a == 0.1


def test_intent_parser_custom_board_sizing():
    """Verify explicit dimensions and auto-sizing behavior."""
    p_explicit = parse_text_to_por("12V to 5V 2A buck 75x55mm")
    assert p_explicit.board_size_mm == (75.0, 55.0)

    # Regulator only -> (50.0, 35.0)
    p_reg = parse_text_to_por("12V to 3.3V 1A buck")
    assert p_reg.board_size_mm == (50.0, 35.0)

    # MCU present -> (65.0, 45.0)
    p_mcu = parse_text_to_por("12V to 3.3V 1A buck with ESP32")
    assert p_mcu.board_size_mm == (65.0, 45.0)


def test_intent_parser_spi_flash_peripheral():
    """Verify SPI peripheral extraction."""
    por = parse_text_to_por("5V to 3.3V 1A buck with RP2040 and SPI W25Q flash")
    assert por.mcu is not None
    assert por.mcu.mpn == "RP2040"
    spi_periphs = [p for p in por.peripherals if p.interface == "SPI"]
    assert len(spi_periphs) == 1
    assert "MOSI" in spi_periphs[0].connections


# ==============================================================================
# Milestone 2 Tests: Turnkey Fab Release Packager
# ==============================================================================


def test_unqualified_renderer_filenames_and_structure(tmp_path: Path):
    """Verify legacy filenames and structure in an unqualified inspection bundle."""
    synthetic_pcb = Path("tests/fixtures/kicad/synthetic/sonde-xilinx.kicad_pcb")
    bundle = _render_unqualified_fab_bundle(
        pcb_path=synthetic_pcb,
        output_dir=tmp_path,
        author="M4 Author",  # Has spaces -> must be sanitized to M4_Author
        project_name="sonde board",  # Has spaces -> must be sanitized
        date_code="20261016",
    )

    assert bundle.checklist_passed is True
    assert " " not in bundle.gerber_zip_path.name
    assert " " not in bundle.bom_csv_path.name
    assert " " not in bundle.pnp_csv_path.name

    assert bundle.gerber_zip_path.name == "M4_Author_Gerber_sonde_board_20261016.zip"
    assert bundle.bom_csv_path.name == "M4_Author_BOM_sonde_board_20261016.csv"
    assert bundle.pnp_csv_path.name == "M4_Author_PnP_sonde_board_20261016.csv"


def test_unqualified_renderer_gerber_and_drill_layers(tmp_path: Path):
    """Verify RS-274X headers, Excellon DRL format, and required layers in zip."""
    synthetic_pcb = Path("tests/fixtures/kicad/synthetic/sonde-xilinx.kicad_pcb")
    bundle = _render_unqualified_fab_bundle(
        pcb_path=synthetic_pcb,
        output_dir=tmp_path,
        author="L2B",
        project_name="test_layers",
        date_code="20261016",
    )

    with zipfile.ZipFile(bundle.gerber_zip_path, "r") as zf:
        names = zf.namelist()
        required_extensions = [".GTL", ".GBL", ".GTS", ".GBS", ".GTP", ".GTO", ".GBO", ".GKO", ".DRL"]
        for ext in required_extensions:
            matching = [n for n in names if n.endswith(ext)]
            assert len(matching) == 1, f"Missing {ext} in zip: {names}"

        # Verify RS-274X content in top copper
        gtl_content = zf.read("test_layers.GTL").decode("utf-8")
        assert "%FSLAX46Y46*%" in gtl_content
        assert "%MOMM*%" in gtl_content
        assert "M02*" in gtl_content

        # Verify Excellon drill content
        drl_content = zf.read("test_layers.DRL").decode("utf-8")
        assert "M48" in drl_content
        assert "METRIC,TZ" in drl_content
        assert "M30" in drl_content


def test_unqualified_renderer_bom_and_pnp_csv_columns(tmp_path: Path):
    """Verify BOM and PnP CSV column headers and non-empty rows."""
    synthetic_pcb = Path("tests/fixtures/kicad/synthetic/sonde-xilinx.kicad_pcb")
    bundle = _render_unqualified_fab_bundle(
        pcb_path=synthetic_pcb,
        output_dir=tmp_path,
        author="L2B",
        project_name="csv_test",
    )

    # Check BOM CSV
    with open(bundle.bom_csv_path, newline="", encoding="utf-8") as f:
        reader = list(csv.reader(f))
        assert len(reader) > 1
        headers = reader[0]
        assert headers == ["Comment", "Designator", "Footprint", "MPN", "Quantity"]

    # Check PnP CSV
    with open(bundle.pnp_csv_path, newline="", encoding="utf-8") as f:
        reader = list(csv.reader(f))
        assert len(reader) > 1
        headers = reader[0]
        assert headers == ["Designator", "Val", "Package", "Mid X(mm)", "Mid Y(mm)", "Rotation", "Layer"]


def test_verify_release_checklist_rejects_spaces(tmp_path: Path):
    """Verify release checklist fails if filenames contain forbidden spaces."""
    bad_zip = tmp_path / "My Gerber.zip"
    bad_zip.write_bytes(b"dummy")
    bad_bom = tmp_path / "My BOM.csv"
    bad_bom.write_text("Comment,Designator\n")
    bad_pnp = tmp_path / "My PnP.csv"
    bad_pnp.write_text("Designator,Val\n")

    passed, items = verify_release_checklist(bad_zip, bad_bom, bad_pnp, author="My", project_name="Board")
    assert passed is False
    assert items["no_spaces_in_filenames"] is False


# ==============================================================================
# Milestone 3 Tests: Revamped CLI Commands
# ==============================================================================


def test_cli_help_shows_streamlined_core_commands():
    """Verify l2b --help highlights the 7 Core Commands at top and in epilog."""
    res = run_l2b("--help")
    assert res.returncode == 0
    stdout = res.stdout
    assert "Core Streamlined Workflow:" in stdout
    assert "l2b build" in stdout
    assert "l2b plan" in stdout
    assert "l2b check" in stdout
    assert "l2b release" in stdout
    assert "l2b lib" in stdout
    assert "l2b kb" in stdout
    assert "l2b fab" in stdout
    # Backward compatibility: legacy commands still listed
    assert "lookup" in stdout
    assert "source" in stdout
    assert "drc" in stdout


def test_cli_plan_command_human_output():
    """Verify l2b plan parses and prints architecture scorecard and power headroom."""
    res = run_l2b("plan", "12V to 3.3V 1.5A buck with STM32 and I2C BME280 sensor")
    assert res.returncode == 0
    assert "SYSTEM PLAN OF RECORD (POR):" in res.stdout
    assert "3V3" in res.stdout
    assert "STM32F103C8T6" in res.stdout
    assert "I2C_Sensor" in res.stdout
    assert "POWER BUDGET:" in res.stdout
    assert "safety margin" in res.stdout


def test_cli_plan_command_json_output(tmp_path: Path):
    """Verify l2b plan --json outputs valid parseable JSON and writes file with -o."""
    out_yaml = tmp_path / "my_plan.yaml"
    res = run_l2b("plan", "5V to 3.3V 500mA ldo with ESP32", "-o", str(out_yaml), "--json")
    assert res.returncode == 0
    data = json.loads(res.stdout)
    assert data["rails"][0]["topology"] == "ldo"
    assert data["mcu"]["mpn"] == "ESP32-WROOM-32"
    assert out_yaml.is_file()


def test_cli_check_command_on_synthetic_board():
    """Verify l2b check executes unified verification on synthetic PCB."""
    pcb = "tests/fixtures/kicad/v10/outline-only-board.kicad_pcb"
    res = run_l2b("check", pcb, "--fab", "jlcpcb", "--only", "outline")
    assert res.returncode == 0
    assert "CDR VERIFICATION SCORECARD:" in res.stdout
    assert "OUTLINE" in res.stdout
    assert "CLOSED" in res.stdout



def test_cli_check_command_json_output():
    """Verify l2b check --json outputs structured gate verdicts."""
    pcb = "tests/fixtures/kicad/synthetic/sonde-xilinx.kicad_pcb"
    res = run_l2b("check", pcb, "--only", "fab", "--json")
    assert res.returncode == 0
    data = json.loads(res.stdout)
    assert "fab_check" in data
    assert data["fab_check"]["fab"] == "jlcpcb"


def test_cli_release_command_refuses(tmp_path: Path):
    """The standalone release command reports an operational refusal."""
    res = run_l2b(
        "release", "tests/fixtures/kicad/synthetic/sonde-xilinx.kicad_pcb",
        "-o", str(tmp_path), "--author", "Tester", "--name", "demo_board",
    )
    assert res.returncode == 2
    assert "Fabrication release is unavailable" in res.stderr
    assert res.stdout == ""
    assert list(tmp_path.iterdir()) == []


def test_cli_grouped_lib_list():
    """Verify grouped l2b lib list delegates cleanly."""
    res = run_l2b("lib", "list")
    assert res.returncode == 0


def test_cli_grouped_kb_books():
    """Verify grouped l2b kb books delegates cleanly."""
    res = run_l2b("kb", "books")
    assert res.returncode == 0


def test_cli_grouped_fab_list():
    """Verify grouped l2b fab list delegates cleanly."""
    res = run_l2b("fab", "list")
    assert res.returncode == 0
    assert "JLCPCB" in res.stdout
    assert "PCBWay" in res.stdout


# ==============================================================================
# Milestone 4 Tests: Turnkey End-to-End Build Pipeline
# ==============================================================================


@pytest.mark.parametrize("arguments", [
    ["12V to 3.3V 1.5A buck with STM32 MCU, I2C BME280 sensor, and UART debug header for JLCPCB"],
    ["--vin", "5.0", "--vout", "3.3", "--iout", "0.5", "--name", "flag_regulator"],
    ["12V to 5V 1A buck", "--name", "json_demo", "--json"],
], ids=["text", "flags", "json"])
def test_cli_build_refuses_release(tmp_path: Path, arguments: list[str]):
    """Every formerly successful build route refuses without generating files."""
    res = run_l2b("build", *arguments, "-o", str(tmp_path))
    assert res.returncode == 2
    assert "Fabrication release is unavailable" in res.stderr
    assert res.stdout == ""
    assert list(tmp_path.iterdir()) == []
