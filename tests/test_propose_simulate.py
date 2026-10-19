from unittest.mock import patch

import pytest

from src.propose.models import DesignProposal, DesignSpec
from src.propose.simulate import verify_proposal


@pytest.mark.simulation
def test_simulate_ldo_tolerance():
    spec = DesignSpec(vin_min=5.0, vin_max=5.0, vout=3.3, iout=0.05)
    p = DesignProposal(
        topology="ldo",
        primary_ic_mpn="AMS1117-3.3",
        primary_ic_package="SOT-223",
        primary_ic_stock=1000,
        primary_ic_price=0.2,
        primary_ic_is_basic=True,
    )
    verify_proposal(p, spec)
    assert p.simulation_source in ["behavioral", "deferred"]
    if p.simulation_source == "behavioral":
        assert p.simulation_verified is True
        assert len(p.spice_checks) > 0
        assert p.spice_checks[0].status == "PASS"
    else:
        assert p.simulation_verified is False
        assert p.spice_checks[0].status == "DEFERRED"


@pytest.mark.simulation
def test_simulate_buck_ripple():
    spec = DesignSpec(vin_min=5.0, vin_max=5.0, vout=3.3, iout=0.5)
    p = DesignProposal(
        topology="buck",
        primary_ic_mpn="TPS54302",
        primary_ic_package="TSOT-23-6",
        primary_ic_stock=1000,
        primary_ic_price=0.3,
        primary_ic_is_basic=True,
    )
    verify_proposal(p, spec)
    assert p.simulation_source in ["behavioral", "deferred"]
    if p.simulation_source == "behavioral":
        assert p.simulation_verified is True
        assert len(p.spice_checks) > 0
        assert p.spice_checks[0].status == "PASS"
    else:
        assert p.simulation_verified is False
        assert p.spice_checks[0].status == "DEFERRED"


def test_diverging_simulation_sets_unverified():
    spec = DesignSpec(vin_min=5.0, vin_max=5.0, vout=3.3, iout=0.5)
    p = DesignProposal(
        topology="buck",
        primary_ic_mpn="TPS54302",
        primary_ic_package="TSOT-23-6",
        primary_ic_stock=1000,
        primary_ic_price=0.3,
        primary_ic_is_basic=True,
    )
    with patch("src.propose.simulate.check_ngspice_available", return_value=(True, "")), \
         patch("src.propose.simulate._simulate_buck", side_effect=RuntimeError("Convergence failure")):
        verify_proposal(p, spec)
        assert p.simulation_verified is False
        assert p.simulation_source == "deferred"
        assert len(p.spice_checks) > 0
        assert p.spice_checks[0].status == "DEFERRED"
        assert "Convergence failure" in p.spice_checks[0].message


@pytest.mark.simulation
def test_simulate_boost_ripple():
    spec = DesignSpec(vin_min=3.0, vin_max=4.2, vout=5.0, iout=0.5)
    p = DesignProposal(
        topology="boost",
        primary_ic_mpn="MT3608",
        primary_ic_package="SOT-23-6",
        primary_ic_stock=1000,
        primary_ic_price=0.1,
        primary_ic_is_basic=True,
    )
    verify_proposal(p, spec)
    assert p.simulation_source in ["behavioral", "deferred"]
    if p.simulation_source == "behavioral":
        assert p.simulation_verified is True
        assert len(p.spice_checks) > 0
        assert p.spice_checks[0].status == "PASS"


@pytest.mark.simulation
def test_verify_proposal_with_spice_debug():
    # Verify spice_debug=True works across all supported topologies without signature errors
    for topo, mpn in [("ldo", "AMS1117-3.3"), ("buck", "TPS54302"), ("boost", "MT3608")]:
        spec = DesignSpec(vin_min=5.0, vin_max=5.0, vout=3.3 if topo != "boost" else 5.0, iout=0.1)
        p = DesignProposal(
            topology=topo,
            primary_ic_mpn=mpn,
            primary_ic_package="SOT",
            primary_ic_stock=100,
            primary_ic_price=0.2,
            primary_ic_is_basic=True,
        )
        verify_proposal(p, spec, spice_debug=True)
        assert p.simulation_source in ["behavioral", "deferred"]


@pytest.mark.simulation
def test_closed_loop_buck_feedback_mutation_detects_drift():
    spec = DesignSpec(vin_min=12.0, vin_max=12.0, vout=3.3, iout=0.5)
    # 1. Normal proposal regulates and passes
    p_norm = DesignProposal(
        topology="buck",
        primary_ic_mpn="TPS54302",
        primary_ic_package="SOT-23-6",
        primary_ic_stock=1000,
        primary_ic_price=0.3,
        primary_ic_is_basic=True,
    )
    verify_proposal(p_norm, spec)
    assert p_norm.simulation_source in ["behavioral", "deferred"]
    if p_norm.simulation_source == "behavioral":
        assert p_norm.simulation_verified is True
        assert p_norm.spice_checks[0].status == "PASS"

    # 2. Mutated R1 (wrong feedback ratio) detects regulation drift and fails
    p_mut = DesignProposal(
        topology="buck",
        primary_ic_mpn="TPS54302",
        primary_ic_package="SOT-23-6",
        primary_ic_stock=1000,
        primary_ic_price=0.3,
        primary_ic_is_basic=True,
    )
    p_mut.r1 = 5000.0  # Much smaller than correct ~31.25k for 3.3V
    p_mut.r2 = 10000.0
    verify_proposal(p_mut, spec)
    if p_mut.simulation_source == "behavioral":
        assert p_mut.simulation_verified is False
        assert p_mut.spice_checks[0].status == "FAIL"
        assert "drift" in p_mut.spice_checks[0].message.lower()


@pytest.mark.simulation
def test_closed_loop_boost_feedback_mutation_detects_drift():
    spec = DesignSpec(vin_min=5.0, vin_max=5.0, vout=12.0, iout=0.5)
    # 1. Normal proposal regulates and passes
    p_norm = DesignProposal(
        topology="boost",
        primary_ic_mpn="MT3608",
        primary_ic_package="SOT-23-6",
        primary_ic_stock=1000,
        primary_ic_price=0.1,
        primary_ic_is_basic=True,
    )
    verify_proposal(p_norm, spec)
    assert p_norm.simulation_source in ["behavioral", "deferred"]
    if p_norm.simulation_source == "behavioral":
        assert p_norm.simulation_verified is True
        assert p_norm.spice_checks[0].status == "PASS"

    # 2. Mutated R1 detects regulation drift and fails
    p_mut = DesignProposal(
        topology="boost",
        primary_ic_mpn="MT3608",
        primary_ic_package="SOT-23-6",
        primary_ic_stock=1000,
        primary_ic_price=0.1,
        primary_ic_is_basic=True,
    )
    p_mut.r1 = 5000.0  # Much smaller than correct 190k for 12V
    p_mut.r2 = 10000.0
    verify_proposal(p_mut, spec)
    if p_mut.simulation_source == "behavioral":
        assert p_mut.simulation_verified is False
        assert p_mut.spice_checks[0].status == "FAIL"
        assert "drift" in p_mut.spice_checks[0].message.lower()

