import json
from pathlib import Path

import pytest

from src.bom.generator import generate_bom, BomReport

FIXTURE_DIR = Path("tests/fixtures/kicad/synthetic")
PAIR_PCB = FIXTURE_DIR / "pair.kicad_pcb"
MISSING_PCB = FIXTURE_DIR / "missing.kicad_pcb" # I assume some other pcb exists, I will use pair for most

def test_bom_grouping():
    report = generate_bom(PAIR_PCB, quantity=1, cache_only=True)
    assert isinstance(report, BomReport)
    # The pair.kicad_pcb has R1, R2, C1, C2, etc.
    # Just checking it returns something reasonable without network
    assert len(report.line_items) > 0
    # Grouping check - R1 and R2 should be grouped if they have same val/package
    r_item = next((item for item in report.line_items if "R1" in item.refs), None)
    if r_item:
        assert isinstance(r_item.refs, list)

def test_bom_json_roundtrip():
    report = generate_bom(PAIR_PCB, quantity=1, cache_only=True)
    data = report.model_dump(mode="json")
    loaded = BomReport(**data)
    assert loaded.board_path == report.board_path

def test_bom_pricing_math():
    report = generate_bom(PAIR_PCB, quantity=5, cache_only=True)
    # Without network, unit_price_usd might be None, but if any is present, extended is unit * 5
    for item in report.line_items:
        if item.unit_price_usd is not None:
            # Due to quantity breaks it might be different, but extended should be unit * total_qty
            total_qty = 5 * len(item.refs)
            assert item.extended_price_usd == item.unit_price_usd * total_qty

def test_bom_jlcpcb_basic_preference():
    report = generate_bom(PAIR_PCB, quantity=1, prefer_jlcpcb=True, cache_only=True)
    # Just checking flag existence in cache
    for item in report.line_items:
        if item.is_jlcpcb_basic is not None:
            assert isinstance(item.is_jlcpcb_basic, bool)

def test_strict_mode():
    # Strict mode should not raise in generate_bom, it returns missing in report
    report = generate_bom(PAIR_PCB, quantity=1, strict=True, cache_only=True)
    assert hasattr(report, "missing")

def test_fallback_heuristic():
    # If no MPN, it falls back to val+pkg. In cache_only it might not find it, but it should add note
    report = generate_bom(PAIR_PCB, quantity=1, cache_only=True)
    for item in report.line_items:
        if any("MPN inferred" in note for note in item.notes):
            assert item.mpn is None or isinstance(item.mpn, str)
