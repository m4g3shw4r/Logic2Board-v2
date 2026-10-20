"""Tests for Phase 15: Manufacturer Capability Database and Proposer Integration."""

import json
from pathlib import Path

import pytest

from src.fabs.checker import extract_board_stats, validate_board_against_fab
from src.fabs.compare import compare_fabs
from src.fabs.db import (
    get_fabs_dir,
    list_fabs,
    load_all_fabs,
    load_fab,
    normalize_fab_name,
)
from src.fabs.models import FabCapabilities, FabCheckResult
from src.propose.engine import propose_designs
from src.propose.models import DesignProposal, DesignSpec, SpecInfeasibleError

SONDE_PCB_PATH = Path("tests/fixtures/kicad/demos/sonde_xilinx.kicad_pcb")


def test_list_fabs():
    fabs = list_fabs()
    # At least the 4 required fabs: JLCPCB, PCBWay, OSHPark, Aisler
    required = ["jlcpcb", "pcbway", "oshpark", "aisler"]
    for r in required:
        assert r in fabs, f"Expected {r} in list_fabs()"
    # Also nice-to-haves
    assert "seeed" in fabs
    assert "macrofab" in fabs


def test_every_fab_valid_schema_and_captured_date():
    all_fabs = load_all_fabs()
    assert len(all_fabs) >= 6

    for fab_id, fab in all_fabs.items():
        assert isinstance(fab, FabCapabilities)
        assert fab.name
        assert fab.url.startswith("http")
        assert len(fab.source_urls) >= 1
        assert fab.captured_date  # Must have captured_date
        assert len(fab.captured_date.split("-")) == 3  # YYYY-MM-DD
        assert len(fab.layers) >= 2
        assert len(fab.stackups) >= 1
        assert fab.trace_space.min_trace_mm > 0
        assert fab.trace_space.min_space_mm > 0
        assert fab.drill.min_drill_mm > 0
        assert fab.drill.min_annular_ring_mm > 0
        assert len(fab.silkscreen.colors) >= 1
        assert len(fab.soldermask.colors) >= 1
        assert len(fab.surface_finish) >= 1
        assert fab.cost_model.base_cost_usd >= 0
        assert fab.lead_time.base_days > 0

        # Provenance check: must be one of "scraped", "manual", "estimate", "UNKNOWN"
        valid_prov = {"scraped", "manual", "estimate", "UNKNOWN"}
        for k, v in fab.provenance.items():
            assert v in valid_prov, f"Fab {fab_id} field {k} has invalid provenance: {v}"


def test_normalize_fab_name():
    assert normalize_fab_name("JLCPCB") == "jlcpcb"
    assert normalize_fab_name("JLC PCB") == "jlcpcb"
    assert normalize_fab_name("jlc") == "jlcpcb"
    assert normalize_fab_name("PCBWay") == "pcbway"
    assert normalize_fab_name("OSH Park") == "oshpark"
    assert normalize_fab_name("Aisler") == "aisler"
    assert normalize_fab_name("Seeed Fusion") == "seeed"


def test_load_fab_unknown_raises():
    with pytest.raises(FileNotFoundError):
        load_fab("nonexistent_fab_xyz")


def test_cost_model_calculations():
    jlc = load_fab("jlcpcb")
    # 2 layers, 25 cm2: base 2.0 + 0 + 25*0.04 = 3.00
    cost_2layer = jlc.calculate_cost(layers=2, area_cm2=25.0)
    assert cost_2layer == 3.00

    # 4 layers, 100 cm2: base 2.0 + 2*4.0 + 100*0.04 = 14.00
    cost_4layer = jlc.calculate_cost(layers=4, area_cm2=100.0)
    assert cost_4layer == 14.00


def test_lead_time_calculations():
    jlc = load_fab("jlcpcb")
    lead_standard = jlc.calculate_lead_time(layers=2, is_rush=False)
    assert lead_standard == 3.0

    lead_4layer = jlc.calculate_lead_time(layers=4, is_rush=False)
    assert lead_4layer == 4.0  # 3.0 + 2 * 0.5

    lead_rush = jlc.calculate_lead_time(layers=2, is_rush=True)
    assert lead_rush == 1.5


def test_validate_board_against_jlcpcb():
    assert SONDE_PCB_PATH.exists()
    res = validate_board_against_fab(SONDE_PCB_PATH, "jlcpcb")
    assert isinstance(res, FabCheckResult)
    assert res.fab_name == "JLCPCB"
    assert res.board_stats["layer_count"] == 2
    assert res.board_stats["width_mm"] > 0
    assert res.board_stats["height_mm"] > 0
    assert res.cost_usd > 0
    assert res.lead_time_days > 0


def test_compare_fabs_sonde_board():
    assert SONDE_PCB_PATH.exists()
    results = compare_fabs(SONDE_PCB_PATH)
    assert len(results) >= 6
    # Results are sorted by (not passed, cost_usd)
    fab_names = [r.fab_name for r in results]
    assert "JLCPCB" in fab_names
    assert "PCBWay" in fab_names
    assert "OSHPark" in fab_names
    assert "Aisler" in fab_names


@pytest.mark.network
def test_propose_designs_with_fab():
    spec = DesignSpec(vin_min=4.5, vin_max=5.5, vout=3.3, iout=0.5, topology="ldo")
    res = propose_designs(
        spec=spec,
        target_fab="jlcpcb",
        top_n=2,
        no_simulate=True,
        no_rules=True,
        no_adversarial=True,
    )
    proposals = res["proposals"]
    assert len(proposals) >= 1
    for p in proposals:
        assert p.target_fab == "JLCPCB"
        assert p.fab_cost_usd is not None
        assert p.fab_cost_usd > 0
        assert p.fab_lead_time_days is not None
        assert p.fab_lead_time_days > 0
        assert len(p.fab_violations) == 0


@pytest.mark.network
def test_propose_designs_budget_constraint_infeasible():
    spec = DesignSpec(vin_min=4.5, vin_max=5.5, vout=3.3, iout=0.5, topology="ldo")
    with pytest.raises(SpecInfeasibleError):
        propose_designs(
            spec=spec,
            target_fab="jlcpcb",
            max_cost=0.01,  # Unrealistic budget, must raise SpecInfeasibleError
            top_n=2,
            no_simulate=True,
            no_rules=True,
            no_adversarial=True,
        )


@pytest.mark.network
def test_propose_designs_lead_days_constraint_infeasible():
    spec = DesignSpec(vin_min=4.5, vin_max=5.5, vout=3.3, iout=0.5, topology="ldo")
    with pytest.raises(SpecInfeasibleError):
        propose_designs(
            spec=spec,
            target_fab="jlcpcb",
            max_lead_days=0.1,  # Impossible deadline, must raise SpecInfeasibleError
            top_n=2,
            no_simulate=True,
            no_rules=True,
            no_adversarial=True,
        )


@pytest.mark.network
def test_propose_with_custom_board_size():
    spec = DesignSpec(vin_min=4.5, vin_max=5.5, vout=3.3, iout=0.5, topology="ldo")
    res = propose_designs(
        spec=spec,
        target_fab="jlcpcb",
        board_size="100x100",  # 100 cm2
        top_n=1,
        no_simulate=True,
        no_rules=True,
        no_adversarial=True,
    )
    proposals = res["proposals"]
    assert len(proposals) >= 1
    p = proposals[0]
    # At 100x100mm (100 cm2), cost = 2.0 + 100 * 0.04 = 6.00
    assert p.fab_cost_usd == 6.00


def test_cli_subparsers_available(capsys):
    import sys
    from unittest.mock import patch

    from src.cli.main import main

    with patch.object(sys, "argv", ["l2b", "fabs"]):
        main()
    captured = capsys.readouterr()
    assert "KNOWN PCB MANUFACTURERS:" in captured.out
    assert "JLCPCB" in captured.out


def test_cli_fab_show(capsys):
    import sys
    from unittest.mock import patch

    from src.cli.main import main

    with patch.object(sys, "argv", ["l2b", "fab-show", "jlcpcb"]):
        main()
    captured = capsys.readouterr()
    data = json.loads(captured.out)
    assert data["name"] == "JLCPCB"
    assert "stackups" in data


def test_cli_fab_check(capsys):
    import sys
    from unittest.mock import patch

    from src.cli.main import main

    with patch.object(sys, "argv", ["l2b", "fab-check", str(SONDE_PCB_PATH), "--fab", "jlcpcb"]):
        try:
            main()
        except SystemExit as e:
            assert e.code == 0
    captured = capsys.readouterr()
    assert "FAB VERIFICATION: JLCPCB" in captured.out


def test_cli_fab_compare(capsys):
    import sys
    from unittest.mock import patch

    from src.cli.main import main

    with patch.object(sys, "argv", ["l2b", "fab-compare", str(SONDE_PCB_PATH)]):
        main()
    captured = capsys.readouterr()
    assert "FAB COMPARISON" in captured.out
    assert "JLCPCB" in captured.out
    assert "PCBWay" in captured.out
