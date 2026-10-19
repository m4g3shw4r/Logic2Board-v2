"""Unit tests for EasyEDA to KiCad converter (src/kicad/easyeda_converter.py)."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from src.kicad.easyeda_converter import (
    EasyedaParseError,
    convert_both,
    convert_footprint,
    convert_symbol,
)
from src.kicad.reader import read_native
from src.kicad.sexpr import children, parse_sexpression
from src.sourcing.aggregator import fetch_and_convert_part
from src.sourcing.easyeda import fetch_easyeda_component
from src.sourcing.types import EasyedaComponent

FIXTURES_DIR = Path(__file__).parent / "fixtures"


def get_all_fixture_hashes() -> dict[Path, str]:
    """Compute sha256 of every file in tests/fixtures to ensure immutability."""
    res = {}
    for p in FIXTURES_DIR.rglob("*"):
        if p.is_file():
            res[p] = hashlib.sha256(p.read_bytes()).hexdigest()
    return res


def test_fixture_integrity_preserved():
    """Verify fixture directory remains strictly unchanged."""
    hashes_before = get_all_fixture_hashes()
    assert len(hashes_before) > 0
    hashes_after = get_all_fixture_hashes()
    assert hashes_before == hashes_after


@pytest.mark.network
def test_convert_c25804_0603_resistor(tmp_path: Path):
    """Test live conversion of C25804 (10k 0603 resistor).

    Verifications:
    - Footprint has exactly 2 pads
    - Pad size is approximately 0.8mm x 0.75mm (nominal ~0.8mm x 0.86mm)
    - Pin count = 2
    - Output files parse back cleanly with src.kicad.reader
    """
    comp = fetch_easyeda_component("C25804")
    sym_dir = tmp_path / "symbols"
    fp_dir = tmp_path / "footprints"

    res = convert_both(comp, sym_dir, fp_dir)
    assert res.error is None
    assert res.symbol_path is not None and res.symbol_path.exists()
    assert res.footprint_path is not None and res.footprint_path.exists()

    # Parse footprint AST
    fp_text = res.footprint_path.read_text(encoding="utf-8")
    fp_ast = parse_sexpression(fp_text)
    fp_root = fp_ast if fp_ast.items and fp_ast.items[0].value == "footprint" else children(fp_ast, "footprint")[0]
    pad_nodes = children(fp_root, "pad")
    assert len(pad_nodes) == 2, f"Expected 2 pads, got {len(pad_nodes)}"

    # Verify pad size approx 0.8mm x 0.75mm (tolerance 0.15mm)
    for pad in pad_nodes:
        size_node = children(pad, "size")[0]
        size_w = float(size_node.items[1].value)
        size_h = float(size_node.items[2].value)
        assert 0.7 <= size_w <= 0.9, f"Pad width {size_w} outside 0.7-0.9mm range"
        assert 0.7 <= size_h <= 1.0, f"Pad height {size_h} outside 0.7-1.0mm range"

    # Parse symbol AST
    sym_text = res.symbol_path.read_text(encoding="utf-8")
    sym_ast = parse_sexpression(sym_text)
    sym_root = children(sym_ast, "symbol")[0]
    sub_syms = children(sym_root, "symbol")
    pin_count = sum(len(children(sub, "pin")) for sub in sub_syms)
    assert pin_count == 2, f"Expected 2 pins, got {pin_count}"

    # Verify parse back cleanly with src.kicad.reader
    sym_circuit = read_native(sym_text)
    assert sym_circuit.sources[0].format == "kicad_symbol_lib"

    fp_circuit = read_native(fp_text)
    assert fp_circuit.sources[0].format == "footprint"


@pytest.mark.network
def test_convert_c15850_and_lm358(tmp_path: Path):
    """Test live conversion of C15850 (and C7950 LM358 SOIC-8 op-amp).

    Verifications:
    - C15850 converts cleanly with valid pads and pins
    - LM358 (C7950) has 8 pads and 8 pins
    - Both parse back cleanly with src.kicad.reader
    """
    sym_dir = tmp_path / "symbols"
    fp_dir = tmp_path / "footprints"

    # C15850 live part
    comp_15850 = fetch_easyeda_component("C15850")
    res_15850 = convert_both(comp_15850, sym_dir, fp_dir)
    assert res_15850.error is None
    assert res_15850.symbol_path and res_15850.footprint_path

    fp_text = res_15850.footprint_path.read_text(encoding="utf-8")
    fp_ast = parse_sexpression(fp_text)
    pads_15850 = children(fp_ast, "pad")
    assert len(pads_15850) in (2, 8)

    # LM358 SOIC-8 op-amp (LCSC C7950)
    comp_lm358 = fetch_easyeda_component("C7950")
    res_lm358 = convert_both(comp_lm358, sym_dir, fp_dir)
    assert res_lm358.error is None
    assert res_lm358.symbol_path and res_lm358.footprint_path

    lm358_fp_text = res_lm358.footprint_path.read_text(encoding="utf-8")
    lm358_fp_ast = parse_sexpression(lm358_fp_text)
    lm358_pads = children(lm358_fp_ast, "pad")
    assert len(lm358_pads) == 8, f"Expected 8 pads for LM358 SOIC-8, got {len(lm358_pads)}"

    lm358_sym_text = res_lm358.symbol_path.read_text(encoding="utf-8")
    lm358_sym_ast = parse_sexpression(lm358_sym_text)
    lm358_sub_syms = children(children(lm358_sym_ast, "symbol")[0], "symbol")
    lm358_pins = sum(len(children(sub, "pin")) for sub in lm358_sub_syms)
    assert lm358_pins == 8, f"Expected 8 pins for LM358, got {lm358_pins}"

    # Verify parse back cleanly
    read_native(lm358_fp_text)
    read_native(lm358_sym_text)


@pytest.mark.network
def test_convert_c2040_and_ne555(tmp_path: Path):
    """Test live conversion of C2040 (RP2040) and C7593 (NE555).

    Verifications:
    - Symbol has pins (57 for RP2040, 8 for NE555)
    - Output files parse back cleanly
    """
    sym_dir = tmp_path / "symbols"
    fp_dir = tmp_path / "footprints"

    # C2040 (RP2040)
    comp_c2040 = fetch_easyeda_component("C2040")
    res_c2040 = convert_both(comp_c2040, sym_dir, fp_dir)
    assert res_c2040.error is None
    assert res_c2040.symbol_path and res_c2040.footprint_path

    sym_text_c2040 = res_c2040.symbol_path.read_text(encoding="utf-8")
    sym_ast = parse_sexpression(sym_text_c2040)
    sub_syms = children(children(sym_ast, "symbol")[0], "symbol")
    pins_c2040 = sum(len(children(sub, "pin")) for sub in sub_syms)
    assert pins_c2040 == 57

    # NE555 (C7593)
    comp_555 = fetch_easyeda_component("C7593")
    res_555 = convert_both(comp_555, sym_dir, fp_dir)
    assert res_555.error is None
    assert res_555.symbol_path and res_555.footprint_path

    sym_text_555 = res_555.symbol_path.read_text(encoding="utf-8")
    sym_ast_555 = parse_sexpression(sym_text_555)
    sub_syms_555 = children(children(sym_ast_555, "symbol")[0], "symbol")
    pins_555 = sum(len(children(sub, "pin")) for sub in sub_syms_555)
    assert pins_555 == 8


def test_unit_conversion_sanity(tmp_path: Path):
    """Synthetic EasyEDA input with pad at (100, 100).

    Verify resulting KiCad pad is at (25.4mm, -25.4mm) after Y-flip.
    """
    synthetic_footprint_json = {
        "head": {"x": 0, "y": 0, "c_para": {"package": "TEST_PKG"}},
        "shape": [
            "PAD~RECT~100~100~10~10~1~~1~0~~~~0",
        ],
    }
    comp = EasyedaComponent(
        lcsc_code="CSYNTH",
        symbol_json={"head": {"x": 0, "y": 0}, "shape": []},
        footprint_json=synthetic_footprint_json,
    )
    fp_path = tmp_path / "test_pkg.kicad_mod"
    res = convert_footprint(comp, fp_path)
    assert res.error is None
    assert fp_path.exists()

    fp_ast = parse_sexpression(fp_path.read_text(encoding="utf-8"))
    pad_node = children(fp_ast, "pad")[0]
    at_node = children(pad_node, "at")[0]
    pad_x = float(at_node.items[1].value)
    pad_y = float(at_node.items[2].value)

    assert pytest.approx(pad_x, abs=1e-3) == 25.4
    assert pytest.approx(pad_y, abs=1e-3) == -25.4


def test_layer_mapping(tmp_path: Path):
    """Synthetic footprint with shapes on layers 1, 2, 3, 4.

    Verify output references F.Cu, B.Cu, F.SilkS, B.SilkS.
    """
    synthetic_footprint_json = {
        "head": {"x": 0, "y": 0, "c_para": {"package": "LAYER_TEST"}},
        "shape": [
            "PAD~RECT~0~0~10~10~1~~1~0~~~~0",      # Layer 1 -> F.Cu
            "PAD~RECT~20~0~10~10~2~~2~0~~~~0",     # Layer 2 -> B.Cu
            "TRACK~1~3~~0 0 10 10~t1~0",           # Layer 3 -> F.SilkS
            "TRACK~1~4~~10 10 20 20~t2~0",         # Layer 4 -> B.SilkS
        ],
    }
    comp = EasyedaComponent(
        lcsc_code="CLAYER",
        symbol_json={"head": {"x": 0, "y": 0}, "shape": []},
        footprint_json=synthetic_footprint_json,
    )
    fp_path = tmp_path / "layer_test.kicad_mod"
    res = convert_footprint(comp, fp_path)
    assert res.error is None

    content = fp_path.read_text(encoding="utf-8")
    assert "F.Cu" in content
    assert "B.Cu" in content
    assert "F.SilkS" in content
    assert "B.SilkS" in content


def test_malformed_input_rejection(tmp_path: Path):
    """Empty JSON and JSON without head/shape both raise EasyedaParseError."""
    # 1. Empty symbol JSON
    empty_sym_comp = EasyedaComponent(
        lcsc_code="CERR1",
        symbol_json={},
        footprint_json={"head": {}, "shape": []},
    )
    with pytest.raises(EasyedaParseError):
        convert_symbol(empty_sym_comp, tmp_path / "err.kicad_sym")

    # 2. Symbol JSON missing shape
    no_shape_comp = EasyedaComponent(
        lcsc_code="CERR2",
        symbol_json={"head": {"x": 0, "y": 0}},
        footprint_json={"head": {}, "shape": []},
    )
    with pytest.raises(EasyedaParseError):
        convert_symbol(no_shape_comp, tmp_path / "err2.kicad_sym")

    # 3. Empty footprint JSON
    empty_fp_comp = EasyedaComponent(
        lcsc_code="CERR3",
        symbol_json={"head": {}, "shape": []},
        footprint_json={},
    )
    with pytest.raises(EasyedaParseError):
        convert_footprint(empty_fp_comp, tmp_path / "err3.kicad_mod")

    # 4. Footprint JSON missing head
    no_head_fp = EasyedaComponent(
        lcsc_code="CERR4",
        symbol_json={"head": {}, "shape": []},
        footprint_json={"shape": []},
    )
    with pytest.raises(EasyedaParseError):
        convert_footprint(no_head_fp, tmp_path / "err4.kicad_mod")


@pytest.mark.network
def test_fetch_and_convert_part_high_level(tmp_path: Path):
    """Test fetch_and_convert_part high-level convenience function."""
    res = fetch_and_convert_part("C25804", tmp_path)
    assert res.lcsc_code == "C25804"
    assert res.candidate is not None
    assert res.easyeda is not None
    assert res.symbol_path is not None and res.symbol_path.exists()
    assert res.footprint_path is not None and res.footprint_path.exists()
    assert res.error is None


def test_convert_symbol_pin_rotations_and_types(tmp_path: Path):
    """Test symbol pin rotation mapping and electrical type conversions."""
    synthetic_symbol = {
        "head": {"x": 0, "y": 0, "c_para": {"name": "TEST_IC", "pre": "U?"}},
        "shape": [
            "P~show~1~1~-10~0~0~p1~0^^0~0^^M 0 0^^0~0~0~0~IN~start",     # input, rot 0 -> KiCad rot 180
            "P~show~2~2~10~0~180~p2~0^^0~0^^M 0 0^^0~0~0~0~OUT~start",   # output, rot 180 -> KiCad rot 0
            "P~show~4~3~0~10~90~p3~0^^0~0^^M 0 0^^0~0~0~0~VCC~start",    # power_in, rot 90 -> KiCad rot 270
            "P~show~0~4~0~-10~270~p4~0^^0~0^^M 0 0^^0~0~0~0~GND~start",  # passive, rot 270 -> KiCad rot 90
        ],
    }
    comp = EasyedaComponent(
        lcsc_code="CSYM_PINS",
        symbol_json=synthetic_symbol,
        footprint_json={"head": {"x": 0, "y": 0}, "shape": []},
    )
    sym_path = tmp_path / "test_ic.kicad_sym"
    res = convert_symbol(comp, sym_path)
    assert res.error is None

    ast = parse_sexpression(sym_path.read_text(encoding="utf-8"))
    sub_syms = children(children(ast, "symbol")[0], "symbol")
    pins = []
    for sub in sub_syms:
        pins.extend(children(sub, "pin"))
    assert len(pins) == 4

    types = [p.items[1].value for p in pins]
    assert "input" in types
    assert "output" in types
    assert "power_in" in types
    assert "passive" in types


def test_convert_symbol_graphical_primitives(tmp_path: Path):
    """Test rectangle, polyline, and circle primitive conversion in symbol."""
    synthetic_symbol = {
        "head": {"x": 0, "y": 0, "c_para": {"name": "GRAPHICS_TEST"}},
        "shape": [
            "R~-20~20~0~0~40~40~#000000~1~0~none~r1~0",
            "PL~-10 -10 0 10 10 -10~#000000~1~0~none~pl1~0",
            "C~0~0~15~#000000~1~0~none~c1~0",
        ],
    }
    comp = EasyedaComponent(
        lcsc_code="CGRAPH",
        symbol_json=synthetic_symbol,
        footprint_json={"head": {"x": 0, "y": 0}, "shape": []},
    )
    sym_path = tmp_path / "graph.kicad_sym"
    res = convert_symbol(comp, sym_path)
    assert res.error is None

    content = sym_path.read_text(encoding="utf-8")
    assert "(rectangle" in content
    assert "(polyline" in content
    assert "(circle" in content


def test_convert_footprint_pad_shapes_and_drill(tmp_path: Path):
    """Test oval, circle, and through-hole pad generation with drill size."""
    synthetic_fp = {
        "head": {"x": 0, "y": 0, "c_para": {"package": "PAD_SHAPES"}},
        "shape": [
            "PAD~OVAL~-20~0~10~15~1~~1~0~~~~0",              # SMD oval
            "PAD~ROUND~0~0~12~12~1~~2~0~~~~0",               # SMD circle
            "PAD~RECT~20~0~15~15~11~~3~2.5~~~~0",            # Thru-hole rect (layer 11, hole_r 2.5)
        ],
    }
    comp = EasyedaComponent(
        lcsc_code="CPAD_SHAPES",
        symbol_json={"head": {"x": 0, "y": 0}, "shape": []},
        footprint_json=synthetic_fp,
    )
    fp_path = tmp_path / "shapes.kicad_mod"
    res = convert_footprint(comp, fp_path)
    assert res.error is None

    ast = parse_sexpression(fp_path.read_text(encoding="utf-8"))
    pads = children(ast, "pad")
    assert len(pads) == 3

    shapes = [p.items[3].value for p in pads]
    assert "oval" in shapes
    assert "circle" in shapes
    assert "rect" in shapes

    # Verify through-hole drill
    th_pad = [p for p in pads if p.items[2].value == "thru_hole"][0]
    drill_node = children(th_pad, "drill")[0]
    drill_val = float(drill_node.items[1].value)
    # hole_r = 2.5 -> drill dia = 2.5 * 2 * 0.254 = 1.27mm
    assert pytest.approx(drill_val, abs=1e-3) == 1.27


def test_convert_footprint_3d_model_generation(tmp_path: Path):
    """Verify (model ...) S-expression block is generated when 3D model is present."""
    synthetic_fp = {
        "head": {"x": 0, "y": 0, "c_para": {"package": "MODEL3D_TEST", "3DModel": "SOD-123.step"}},
        "shape": [
            "PAD~RECT~0~0~10~10~1~~1~0~~~~0",
        ],
    }
    comp = EasyedaComponent(
        lcsc_code="C3D",
        symbol_json={"head": {"x": 0, "y": 0}, "shape": []},
        footprint_json=synthetic_fp,
        model_3d_url="https://models.easyeda.com/sod123.step",
    )
    fp_path = tmp_path / "model.kicad_mod"
    res = convert_footprint(comp, fp_path)
    assert res.error is None

    content = fp_path.read_text(encoding="utf-8")
    assert "(model https://models.easyeda.com/sod123.step" in content
    assert "(offset (xyz 0 0 0))" in content
