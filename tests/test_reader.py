"""Unit tests for KiCad file reader (src/kicad/reader.py)."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from src.kicad.reader import read_file, read_native
from src.models.ir import Circuit

FIXTURES_DIR = Path(__file__).parent / "fixtures" / "kicad"
KICAD_FIXTURES = [
    FIXTURES_DIR / "v10" / "empty-board.kicad_pcb",
    FIXTURES_DIR / "v10" / "outline-only-board.kicad_pcb",
    FIXTURES_DIR / "synthetic" / "pair.kicad_pcb",
    FIXTURES_DIR / "synthetic" / "symbol.kicad_sch",
    FIXTURES_DIR / "synthetic" / "pair.net",
]


def file_sha256(path: Path) -> str:
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def test_fixture_hashes_unchanged_after_reads():
    """Verify fixture files remain completely untouched before and after reading."""
    hashes_before = {p: file_sha256(p) for p in KICAD_FIXTURES}

    # Perform reads
    for p in KICAD_FIXTURES:
        circuit = read_file(p)
        assert isinstance(circuit, Circuit)

    hashes_after = {p: file_sha256(p) for p in KICAD_FIXTURES}
    assert hashes_before == hashes_after, "Fixture files were modified during reading!"


def test_read_empty_board():
    """Verify parsing v10/empty-board.kicad_pcb (format 20240108, zero population)."""
    p = FIXTURES_DIR / "v10" / "empty-board.kicad_pcb"
    circuit = read_file(p)

    assert circuit.ir_version == "1.0.0"
    assert len(circuit.sources) == 1
    assert circuit.sources[0].format == "kicad_pcb"
    assert circuit.sources[0].format_version == "20240108"

    assert circuit.schematic is None
    assert circuit.board is not None

    b = circuit.board
    assert len(b.footprints) == 0
    assert len(b.nets) == 0
    assert len(b.tracks) == 0
    assert len(b.layers) == 5
    assert b.thickness.value == 1.6

    layer_names = [layer.name.value for layer in b.layers]
    assert "F.Cu" in layer_names
    assert "Edge.Cuts" in layer_names


def test_read_outline_only_board():
    """Verify parsing v10/outline-only-board.kicad_pcb (format 20260206, closed outline)."""
    p = FIXTURES_DIR / "v10" / "outline-only-board.kicad_pcb"
    circuit = read_file(p)

    assert circuit.sources[0].format == "kicad_pcb"
    assert circuit.sources[0].format_version == "20260206"
    assert circuit.board is not None

    b = circuit.board
    assert len(b.footprints) == 0
    assert len(b.nets) == 0
    assert len(b.layers) == 3
    assert len(b.outline) == 1

    outline_seg = b.outline[0]
    assert outline_seg.layer.value == "Edge.Cuts"
    assert outline_seg.kind == "rect"
    assert outline_seg.start.value is not None
    assert outline_seg.end.value is not None
    assert b.outline_complete is True


def test_read_synthetic_pair_pcb():
    """Verify parsing synthetic/pair.kicad_pcb (footprint R1, pads 1 & 2, nets, tracks, vias, zones)."""
    p = FIXTURES_DIR / "synthetic" / "pair.kicad_pcb"
    circuit = read_file(p)

    assert circuit.board is not None
    b = circuit.board

    # Footprints
    assert len(b.footprints) == 1
    fp = b.footprints[0]
    assert fp.reference.value == "R1"
    assert fp.value.value == "1k"
    assert fp.library_id.value == "Generic:R_2Pad"
    assert fp.layer.value == "F.Cu"
    assert fp.position.value is not None
    assert fp.position.value.x == 10.0
    assert fp.position.value.y == 10.0
    assert fp.placement.value == "position_recorded"

    # Pads
    assert len(fp.pads) == 2
    pad1 = next(pad for pad in fp.pads if pad.number.value == "1")
    pad2 = next(pad for pad in fp.pads if pad.number.value == "2")
    assert pad1.net.value == "SIGNAL"
    assert pad2.net.value == "RETURN"
    assert pad1.type.value == "smd"
    assert pad1.shape.value == "rect"

    # Nets
    net_names = [net.name.value for net in b.nets]
    assert "SIGNAL" in net_names
    assert "RETURN" in net_names

    # Tracks, Vias, Zones
    assert len(b.tracks) == 1
    assert b.tracks[0].net.value == "SIGNAL"
    assert b.tracks[0].layer.value == "F.Cu"
    assert b.tracks[0].width.value == 0.25

    assert len(b.vias) == 1
    assert b.vias[0].net.value == "SIGNAL"
    assert b.vias[0].size.value == 0.8
    assert b.vias[0].drill.value == 0.4

    assert len(b.zones) == 1
    assert b.zones[0].net.value == "RETURN"


def test_read_synthetic_symbol_sch():
    """Verify parsing synthetic/symbol.kicad_sch (schematic symbol R1 and pins)."""
    p = FIXTURES_DIR / "synthetic" / "symbol.kicad_sch"
    circuit = read_file(p)

    assert circuit.sources[0].format == "kicad_sch"
    assert circuit.sources[0].format_version == "20260306"
    assert circuit.schematic is not None

    s = circuit.schematic
    assert len(s.symbols) == 1
    sym = s.symbols[0]
    assert sym.reference.value == "R1"
    assert sym.value.value == "1k"
    assert sym.library_id.value == "Generic:R"
    assert sym.on_board.value is True

    # Pins extracted from embedded lib_symbols
    assert len(sym.pins) == 2
    pin_nums = [pin.number.value for pin in sym.pins]
    assert "1" in pin_nums
    assert "2" in pin_nums

    # Connectivity is unresolved until netlist export
    assert any(f.code == "connectivity_unresolved" for f in circuit.findings)


def test_read_synthetic_pair_net():
    """Verify parsing synthetic/pair.net (exported netlist format E)."""
    p = FIXTURES_DIR / "synthetic" / "pair.net"
    circuit = read_file(p)

    assert circuit.sources[0].format == "export"
    assert circuit.sources[0].format_version == "E"
    assert circuit.schematic is not None

    s = circuit.schematic
    assert len(s.symbols) == 1
    assert s.symbols[0].reference.value == "R1"
    assert len(s.symbols[0].pins) == 2

    # Nets and connectivity
    assert len(s.nets) == 2
    net_names = [n.name.value for n in s.nets]
    assert "SIGNAL" in net_names
    assert "RETURN" in net_names

    # Check member connections
    signal_net = next(n for n in s.nets if n.name.value == "SIGNAL")
    assert len(signal_net.members) == 1
    assert signal_net.members[0].reference.value == "R1"
    assert signal_net.members[0].pin.value == "1"


def test_reader_unsupported_revision():
    """Verify unknown format revisions yield finding and null board."""
    text = "(kicad_pcb (version 99999999))"
    circuit = read_native(text)
    assert circuit.board is None
    assert circuit.schematic is None
    assert any(f.code == "unsupported_format" for f in circuit.findings)


def test_reader_duplicate_version_error():
    """Verify repeated version fields raise SyntaxError."""
    text = "(kicad_pcb (version 20240108) (version 20260206))"
    with pytest.raises(SyntaxError, match="Exactly one format version is required"):
        read_native(text)
