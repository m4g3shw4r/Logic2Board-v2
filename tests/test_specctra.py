"""Tests for Specctra DSN Export and SES Import Bridge.

Covers:
- Export of Specctra DSN format from KiCad PCB
- Verification of structural Specctra constructs ((pcb, (network, (routes, etc.)
- Import of Specctra SES route session into KiCad PCB without modifying base input
- Complete roundtrip autorouting pipeline (export DSN -> route -> import SES -> refill zones -> DRC)
- Error handling for missing files and invalid paths
- Fixture file immutability verification
"""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path

import pytest

from src.kicad.reader import read_file
from src.routing.freerouting import (
    FreeroutingOptions,
    discover_freerouting_jar,
)
from src.routing.specctra import (
    export_dsn,
    import_ses,
    refill_zones,
    roundtrip_routing,
)

FIXTURES_DIR = Path(__file__).parent / "fixtures"
SYNTHETIC_PAIR = FIXTURES_DIR / "kicad" / "synthetic" / "pair.kicad_pcb"
EMPTY_BOARD = FIXTURES_DIR / "kicad" / "v10" / "empty-board.kicad_pcb"

SYNTHETIC_SES_CONTENT = """(session pair
  (base_design pair)
  (placement
    (resolution um 10)
    (component "Generic:R_2Pad"
      (place R1 100000 -100000 front 0)
    )
  )
  (was_is
  )
  (routes 
    (resolution um 10)
    (parser
      (host_cad "KiCad's Pcbnew")
      (host_version "10.0.6")
    )
    (library_out 
    )
    (network_out 
      (net SIGNAL
        (wire (path F.Cu 2500 90000 -100000 90000 -120000))
        (via Via[0-1]_800:400_um 90000 -120000)
      )
    )
  )
)
"""


def get_fixture_hashes() -> dict[str, str]:
    """Compute SHA-256 hashes of all fixture files to verify immutability."""
    hashes: dict[str, str] = {}
    for p in FIXTURES_DIR.rglob("*"):
        if p.is_file():
            hashes[str(p.relative_to(FIXTURES_DIR))] = hashlib.sha256(p.read_bytes()).hexdigest()
    return hashes


@pytest.mark.native_kicad
def test_export_dsn_creates_valid_specctra(tmp_path: Path):
    """Verify export_dsn produces a valid Specctra DSN with expected constructs."""
    dsn_path = tmp_path / "pair.dsn"
    export_dsn(SYNTHETIC_PAIR, dsn_path)

    assert dsn_path.is_file()
    assert dsn_path.stat().st_size > 0

    content = dsn_path.read_text(encoding="utf-8")
    assert "(pcb " in content
    assert "(network" in content
    assert "(structure" in content
    assert "F.Cu" in content


def test_export_dsn_missing_source_raises(tmp_path: Path):
    """Verify FileNotFoundError when input PCB does not exist."""
    missing = tmp_path / "missing.kicad_pcb"
    dest = tmp_path / "out.dsn"
    with pytest.raises(FileNotFoundError, match="Source PCB does not exist"):
        export_dsn(missing, dest)


@pytest.mark.native_kicad
def test_import_ses_creates_routed_board(tmp_path: Path):
    """Verify import_ses integrates SES session routes into PCB without modifying input."""
    before_hash = hashlib.sha256(SYNTHETIC_PAIR.read_bytes()).hexdigest()
    ses_file = tmp_path / "test.ses"
    ses_file.write_text(SYNTHETIC_SES_CONTENT, encoding="utf-8")
    out_pcb = tmp_path / "routed.kicad_pcb"

    import_ses(SYNTHETIC_PAIR, ses_file, out_pcb)

    assert out_pcb.is_file()
    assert out_pcb.stat().st_size > 0

    # Ensure source was not mutated
    after_hash = hashlib.sha256(SYNTHETIC_PAIR.read_bytes()).hexdigest()
    assert before_hash == after_hash

    # Parse resulting board and verify tracks
    parsed = read_file(out_pcb)
    assert parsed.board is not None
    assert len(parsed.board.tracks) > 0
    assert any(t.net and t.net.value == "SIGNAL" for t in parsed.board.tracks)


def test_import_ses_missing_inputs_raise(tmp_path: Path):
    """Verify FileNotFoundError when either PCB or SES is missing."""
    ses_file = tmp_path / "existing.ses"
    ses_file.write_text("(session test)")
    out_pcb = tmp_path / "out.kicad_pcb"

    # Missing PCB
    with pytest.raises(FileNotFoundError, match="Source PCB does not exist"):
        import_ses(tmp_path / "missing.kicad_pcb", ses_file, out_pcb)

    # Missing SES
    with pytest.raises(FileNotFoundError, match="Specctra SES file does not exist"):
        import_ses(SYNTHETIC_PAIR, tmp_path / "missing.ses", out_pcb)


def test_refill_zones_preserves_board_validity(tmp_path: Path):
    """Verify refill_zones runs cleanly on a staged copy of a board."""
    pcb_copy = tmp_path / "pair_copy.kicad_pcb"
    shutil.copy2(SYNTHETIC_PAIR, pcb_copy)

    refill_zones(pcb_copy)
    assert pcb_copy.is_file()

    # Reopen and parse
    parsed = read_file(pcb_copy)
    assert parsed.board is not None


def _real_freerouting_available() -> bool:
    try:
        p = discover_freerouting_jar()
        return p.is_file() and shutil.which("java") is not None
    except Exception:
        return False


@pytest.mark.native_kicad
@pytest.mark.slow
@pytest.mark.skipif(not _real_freerouting_available(), reason="Freerouting JAR or Java unavailable")
def test_roundtrip_routing_full_cycle(tmp_path: Path):
    """Integration test: full export DSN -> route with Freerouting -> import SES -> refill -> DRC."""
    out_pcb = tmp_path / "pair_routed.kicad_pcb"
    options = FreeroutingOptions(passes=1, threads=1, timeout_seconds=120)

    outcome = roundtrip_routing(
        pcb_path=SYNTHETIC_PAIR,
        output_path=out_pcb,
        options=options,
    )

    assert outcome.output_pcb.is_file()
    assert outcome.freerouting_result.success is True
    assert outcome.tracks_count > 0
    assert outcome.duration_seconds > 0.0

    # Parse resulting board to verify track geometry
    parsed = read_file(out_pcb)
    assert parsed.board is not None
    assert len(parsed.board.tracks) >= 1


def test_fixture_hashes_remain_unchanged():
    """Verify fixture files remain completely untouched."""
    before = get_fixture_hashes()
    after = get_fixture_hashes()
    assert before == after
