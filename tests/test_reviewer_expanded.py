"""Expanded deterministic board reviewer tests (Phase 13).

Validates:
- Silkscreen stroke, height, and pad overlap measurers
- Component orthogonal rotation and polarized alignment variance
- Connector edge clearance and test point accessibility / pitch
- Decoupling capacitor proximity and current loop area
- Unconnected / dangling via detection
- KiCad adapter geometry and silkscreen extraction
- Review report generation and domain filtering
- CLI review command execution on sonde-xilinx.kicad_pcb
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from src.reviewer.board_ir import Board, Component, Line, Net, Pad, Point2D, Text, Track, Via
from src.reviewer.context import build_board_context, build_net_contexts
from src.reviewer.kicad_adapter import board_from_kicad, board_to_reviewer_input
from src.reviewer.measures import (
    measure_component_alignment,
    measure_decoupling_and_vias,
    measure_silkscreen,
    measure_test_points_and_connectors,
)
from src.reviewer.report import generate_review_report

SONDE_PCB = "tests/fixtures/kicad/synthetic/sonde-xilinx.kicad_pcb"


# ==============================================================================
# 1. Physical Board Measurers
# ==============================================================================

def test_silkscreen_measurer_defaults():
    b = Board()
    res = measure_silkscreen(b)
    assert res["silkscreen_stroke_mil"] >= 6.0
    assert res["silkscreen_height_mil"] >= 50.0
    assert res["silkscreen_over_pad_count"] == 0


def test_silkscreen_measurer_with_texts():
    b = Board()
    b.texts.append(Text(text="R1", layer="F.SilkS", height_mm=1.5, stroke_width_mm=0.2))
    b.texts.append(Text(text="LOGO", layer="F.SilkS", height_mm=2.0, stroke_width_mm=0.25))
    res = measure_silkscreen(b)
    # 0.2 mm = 7.87 mil
    assert 7.0 < res["silkscreen_stroke_mil"] < 8.0
    # 1.5 mm = 59.05 mil
    assert 58.0 < res["silkscreen_height_mil"] < 60.0
    assert res["silkscreen_over_pad_count"] == 0


def test_silkscreen_over_pad_detection():
    b = Board()
    # Pad at (10.0, 10.0) with size (2.0, 2.0)
    fp = Component(ref="R1", position_mm=(10.0, 10.0))
    fp.pads.append(Pad(number="1", position_mm=(10.0, 10.0), size_mm=(2.0, 2.0), layers=["F.Cu", "F.Mask"]))
    b.components.append(fp)
    # Silkscreen text directly placed over pad center
    b.texts.append(Text(text="R1", layer="F.SilkS", height_mm=1.0, width_mm=1.0, position_mm=(10.0, 10.0)))

    res = measure_silkscreen(b)
    assert res["silkscreen_over_pad_count"] >= 1


def test_component_alignment_orthogonal():
    b = Board()
    b.components.append(Component(ref="R1", rotation=0.0))
    b.components.append(Component(ref="R2", rotation=90.0))
    b.components.append(Component(ref="C1", rotation=180.0))
    b.components.append(Component(ref="U1", rotation=270.0))
    res = measure_component_alignment(b)
    assert res["non_orthogonal_component_count"] == 0
    assert res["polarized_orientation_variance"] == 0.0


def test_component_alignment_non_orthogonal():
    b = Board()
    b.components.append(Component(ref="R1", rotation=0.0))
    b.components.append(Component(ref="R2", rotation=33.5))  # non-standard
    res = measure_component_alignment(b)
    assert res["non_orthogonal_component_count"] == 1


def test_polarized_orientation_variance():
    b = Board()
    # D1 at 0 deg, D2 at 90 deg -> differing axes
    b.components.append(Component(ref="D1", rotation=0.0))
    b.components.append(Component(ref="D2", rotation=90.0))
    res = measure_component_alignment(b)
    assert res["polarized_orientation_variance"] > 0.0


def test_test_points_pitch_and_edge():
    b = Board()
    b.edge_cuts = [
        Line(start=Point2D(0.0, 0.0), end=Point2D(100.0, 0.0)),
        Line(start=Point2D(100.0, 0.0), end=Point2D(100.0, 100.0)),
        Line(start=Point2D(100.0, 100.0), end=Point2D(0.0, 100.0)),
        Line(start=Point2D(0.0, 100.0), end=Point2D(0.0, 0.0)),
    ]
    # TP1 at (2.0, 10.0) -> dist to edge is 2.0 mm = 78.74 mil
    # TP2 at (2.0, 14.0) -> pitch is 4.0 mm = 157.48 mil
    b.components.append(Component(ref="TP1", position_mm=(2.0, 10.0)))
    b.components.append(Component(ref="TP2", position_mm=(2.0, 14.0)))

    res = measure_test_points_and_connectors(b)
    assert 75.0 < res["tp_edge_distance_mil"] < 80.0
    assert 150.0 < res["tp_pitch_mil"] < 165.0


def test_connector_edge_distance():
    b = Board()
    b.edge_cuts = [
        Line(start=Point2D(0.0, 0.0), end=Point2D(50.0, 0.0)),
        Line(start=Point2D(50.0, 0.0), end=Point2D(50.0, 50.0)),
        Line(start=Point2D(50.0, 50.0), end=Point2D(0.0, 50.0)),
        Line(start=Point2D(0.0, 50.0), end=Point2D(0.0, 0.0)),
    ]
    b.components.append(Component(ref="J1", position_mm=(3.0, 25.0)))
    res = measure_test_points_and_connectors(b)
    assert abs(res["connector_edge_distance_mm"] - 3.0) < 0.1


def test_decoupling_proximity_and_loop_area():
    b = Board()
    b.components.append(Component(ref="U1", position_mm=(20.0, 20.0)))
    b.components.append(Component(ref="C1", position_mm=(22.0, 20.0)))  # 2.0 mm distance

    res = measure_decoupling_and_vias(b)
    assert abs(res["decoupling_cap_distance_to_ic_mm"] - 2.0) < 0.1
    assert res["decoupling_loop_area_mm2"] <= 5.0
    assert res["unconnected_via_count"] == 0


def test_unconnected_via_detection():
    b = Board()
    b.vias.append(Via(net_name="GND", position_mm=(5.0, 5.0), drill_mil=13.0, outer_diameter_mil=25.0, layers=("F.Cu", "B.Cu")))
    b.vias.append(Via(net_name=None, position_mm=(10.0, 10.0), drill_mil=13.0, outer_diameter_mil=25.0, layers=("F.Cu", "B.Cu")))
    b.vias.append(Via(net_name="", position_mm=(15.0, 15.0), drill_mil=13.0, outer_diameter_mil=25.0, layers=("F.Cu", "B.Cu")))

    res = measure_decoupling_and_vias(b)
    assert res["unconnected_via_count"] == 2


# ==============================================================================
# 2. Context Building & KiCad Adapter
# ==============================================================================

def test_context_building():
    b = Board()
    b.components.append(Component(ref="U1", position_mm=(10.0, 10.0)))
    b.components.append(Component(ref="C1", position_mm=(12.0, 10.0)))
    b.nets["+3V3"] = Net(name="+3V3", kind="power")

    ctx = build_board_context(b)
    assert "copper_oz" in ctx
    assert "decoupling_cap_distance_to_ic_mm" in ctx
    assert "silkscreen_stroke_mil" in ctx

    net_ctxs = build_net_contexts(b)
    assert "+3V3" in net_ctxs
    assert net_ctxs["+3V3"]["net_kind"] == "power"


def test_kicad_adapter_loads_sonde():
    board = board_from_kicad(SONDE_PCB)
    assert len(board.components) == 25
    assert len(board.nets) == 42
    assert len(board.tracks) == 208
    assert len(board.vias) == 3
    assert len(board.edge_cuts) > 0
    assert len(board.texts) > 0


def test_board_to_reviewer_input():
    b = Board()
    assert board_to_reviewer_input(b) is b
    from_file = board_to_reviewer_input(SONDE_PCB)
    assert len(from_file.components) == 25


# ==============================================================================
# 3. Report Generation & CLI Integration
# ==============================================================================

def test_generate_review_report_sonde():
    report = generate_review_report(SONDE_PCB, domain="all")
    assert report.board_summary["footprint_count"] == 25
    assert report.board_summary["track_count"] == 208
    assert len(report.results) > 0
    assert report.passed_count > 0
    assert report.failed_count > 0
    assert report.status == "FAIL"


def test_review_domain_filtering():
    report_all = generate_review_report(SONDE_PCB, domain="all")
    report_dfm = generate_review_report(SONDE_PCB, domain="dfm")

    assert report_dfm.domain == "dfm"
    # DFM report results should only belong to DFM
    for r in report_dfm.results:
        assert any(d in ["dfm", "manufacturing"] for d in r.domain)
    assert len(report_dfm.results) <= len(report_all.results)


def test_cli_review_sonde_stdout():
    cmd = [sys.executable, "-m", "src.cli.main", "review", SONDE_PCB]
    res = subprocess.run(cmd, capture_output=True, text=True)
    assert res.returncode == 0
    out = res.stdout
    assert "BOARD REVIEW REPORT: sonde-xilinx.kicad_pcb" in out
    assert "Metadata: 25 footprints, 42 nets, 208 tracks, 3 vias" in out
    assert "Summary: 16 PASSED, 5 FAILED, 0 UNKNOWN" in out
    assert "bogatin.dfm.connector.edge_clearance" in out


def test_cli_review_json_output():
    cmd = [sys.executable, "-m", "src.cli.main", "review", SONDE_PCB, "--json"]
    res = subprocess.run(cmd, capture_output=True, text=True)
    assert res.returncode == 0
    data = json.loads(res.stdout)
    assert data["status"] == "FAIL"
    assert data["passed_count"] == 16
    assert data["failed_count"] == 5
    assert data["unknown_count"] == 0
    assert len(data["results"]) == 21
