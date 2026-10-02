import os
import subprocess
import sys
from pathlib import Path

import pytest
from unittest.mock import patch


def run_l2b(*args):
    return subprocess.run([sys.executable, '-m', 'src.cli', *args], capture_output=True, text=True)

def test_cli_help():
    res = run_l2b("--help")
    assert res.returncode == 0
    assert "lookup" in res.stdout
    assert "source" in res.stdout

def test_cli_info():
    res = run_l2b("info")
    assert res.returncode == 0
    assert "KiCad Version" in res.stdout

def test_cli_lookup():
    if not Path("data/knowledge.db").exists():
        pytest.skip("No knowledge.db")
    res = run_l2b("lookup", "decoupling capacitor", "--limit", "2", "--related-limit", "1")
    assert res.returncode == 0
    assert "score" in res.stdout

def test_cli_lookup_json():
    if not Path("data/knowledge.db").exists():
        pytest.skip("No knowledge.db")
    res = run_l2b("lookup", "xyzzy", "--json")
    assert res.returncode == 0
    import json
    data = json.loads(res.stdout)
    assert isinstance(data, list)

@pytest.mark.skipif(not os.getenv("MOUSER_API_KEY") and not os.getenv("LCSC_TESTS_ENABLED"), reason="No API keys")
def test_cli_source_json():
    res = run_l2b("source", "LM317", "--limit", "3", "--json")
    assert res.returncode == 0
    import json
    data = json.loads(res.stdout)
    assert isinstance(data, list)
    
@pytest.mark.skipif(not os.getenv("LCSC_TESTS_ENABLED") and not os.getenv("EASYEDA_TESTS_ENABLED"), reason="Network tests disabled")
def test_cli_convert(tmp_path):
    # Depending on network, might fail. Let's make it robust if possible, but skip if not enabled.
    res = run_l2b("convert", "C25804", "--out", str(tmp_path))
    assert res.returncode == 0
    assert (tmp_path / "symbols").exists()
    assert (tmp_path / "footprints").exists()

def test_cli_drc():
    res = run_l2b("drc", "tests/fixtures/kicad/synthetic/pair.kicad_pcb")
    assert res.returncode == 0
    assert "violations" in res.stdout

def test_cli_outline():
    res = run_l2b("outline", "tests/fixtures/kicad/v10/outline-only-board.kicad_pcb")
    assert res.returncode == 0
    assert "closed" in res.stdout

def test_cli_reconcile():
    res = run_l2b("reconcile", "tests/fixtures/kicad/synthetic/pair.kicad_pcb")
    assert res.returncode in [0, 1]

def test_cli_read():
    res = run_l2b("read", "tests/fixtures/kicad/synthetic/pair.kicad_pcb")
    assert res.returncode == 0
    assert "Source Format" in res.stdout

def test_cli_bad_subcommand():
    res = run_l2b("badsubcommand")
    assert res.returncode != 0

def test_cli_drc_nonexistent():
    res = run_l2b("drc", "/nonexistent.kicad_pcb")
    assert res.returncode != 0
    assert "Error:" in res.stderr

def test_cli_bom_success():
    res = run_l2b("bom", "tests/fixtures/kicad/synthetic/pair.kicad_pcb", "--cache-only")
    assert res.returncode == 0
    assert "BOM for pair.kicad_pcb" in res.stdout
    assert "Subtotal" in res.stdout
    
def test_cli_bom_json():
    res = run_l2b("bom", "tests/fixtures/kicad/synthetic/pair.kicad_pcb", "--cache-only", "--format", "json")
    assert res.returncode == 0
    import json
    data = json.loads(res.stdout)
    assert "line_items" in data

def test_cli_bom_nonexistent():
    res = run_l2b("bom", "tests/fixtures/kicad/synthetic/doesnotexist.kicad_pcb")
    assert res.returncode != 0
    assert "Error:" in res.stderr


@patch("src.library.acquire.acquire_component")
def test_cli_lib_acquire(mock_acquire, tmp_path):
    import sys
    from src.library.manager import LibraryEntry
    mock_acquire.return_value = LibraryEntry(
        mpn="TEST1",
        provenance="skeleton",
        acquired_at="2024-01-01"
    )
    res = run_l2b("lib-acquire", "TEST1", "--library-root", str(tmp_path), "--verbose")
    assert res.returncode == 0
    assert "Acquiring TEST1" in res.stdout

def test_cli_lib_list(tmp_path):
    res = run_l2b("lib-list", "--library-root", str(tmp_path))
    assert res.returncode == 0
    assert "MPN" in res.stdout

def test_cli_lib_show_not_found(tmp_path):
    res = run_l2b("lib-show", "NONEXISTENT", "--library-root", str(tmp_path))
    assert res.returncode != 0

def test_cli_lib_verify(tmp_path):
    res = run_l2b("lib-verify", "--library-root", str(tmp_path))
    assert res.returncode == 0
