"""Pytest configuration and session-scoped baseline fixtures for test acceleration."""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path
from typing import Any

import pytest

from tests._file_lock import file_lock
from tests._network_policy import enforce_offline


def pytest_addoption(parser):
    """Require an explicit opt-in in addition to selecting genuinely live tests."""
    parser.addoption("--allow-network", action="store_true", default=False,
                     help="Allow external services only for tests marked network")


@pytest.fixture(autouse=True)
def offline_network(request, monkeypatch):
    """Keep default tests offline, including inherited child HTTP proxy settings."""
    if request.node.get_closest_marker("network") is not None:
        if not request.config.getoption("--allow-network"):
            pytest.fail("Live tests require both -m network and --allow-network", pytrace=False)
    else:
        enforce_offline(monkeypatch)


@pytest.fixture(autouse=True)
def per_worker_kicad_log(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest) -> None:
    """Keep loaded native tests isolated without importing KiCad for unrelated tests.

    Existing native consumers import KiCad at collection (directly or through
    their engineering modules). Mark tests that defer the import native_kicad.
    Both paths retain per-test/per-worker logs and monkeypatch restoration.
    """
    if request.node.get_closest_marker("native_kicad") is not None:
        import src.kicad
        import src.kicad.cli

    worker_id = os.environ.get("PYTEST_XDIST_WORKER", "0")
    log_file = tmp_path / f"kicad-cli-{worker_id}.log"
    for name in ("src.kicad.cli", "src.kicad"):
        module = sys.modules.get(name)
        if module is not None:
            monkeypatch.setattr(module, "DEFAULT_LOG_FILE", log_file)



@pytest.fixture(scope="session")
def baseline_por_circuits() -> dict[str, Any]:
    """Synthesize baseline circuits for standard topologies (buck, boost, ldo) once per session."""
    from src.emit.circuit import synthesize_circuit
    from src.propose.models import DesignSpec

    buck_spec = DesignSpec(vin_min=10.0, vin_max=14.0, vout=3.3, iout=1.0, topology="buck")
    boost_spec = DesignSpec(vin_min=3.0, vin_max=4.2, vout=5.0, iout=0.5, topology="boost")
    ldo_spec = DesignSpec(vin_min=4.5, vin_max=5.5, vout=3.3, iout=0.5, topology="ldo")
    return {
        "buck": synthesize_circuit(buck_spec),
        "boost": synthesize_circuit(boost_spec),
        "ldo": synthesize_circuit(ldo_spec),
    }


@pytest.fixture(scope="session")
def emitted_baselines(
    tmp_path_factory: pytest.TempPathFactory,
    baseline_por_circuits: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    """Emit PCB and SCH files for buck, boost, and LDO once per session."""
    from src.emit.pcb import emit_pcb
    from src.emit.schematic import emit_schematic

    base_dir = tmp_path_factory.mktemp("emitted_baselines")
    res: dict[str, dict[str, Any]] = {}
    for topo, circuit in baseline_por_circuits.items():
        pcb_p = base_dir / f"{topo}_base.kicad_pcb"
        sch_p = base_dir / f"{topo}_base.kicad_sch"
        emit_pcb(circuit, pcb_p)
        emit_schematic(circuit, sch_p)
        res[topo] = {
            "pcb": pcb_p,
            "sch": sch_p,
            "circuit": circuit,
        }
    return res


@pytest.fixture(scope="session")
def routed_baseline(
    tmp_path_factory: pytest.TempPathFactory,
    emitted_baselines: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Route buck baseline once across all xdist workers and cache routed PCB/SCH."""
    from src.verification.gates import run_all_gates

    shared_dir = tmp_path_factory.getbasetemp().parent / "shared_routed_baseline"
    shared_dir.mkdir(parents=True, exist_ok=True)
    shared_pcb = shared_dir / "buck_routed.kicad_pcb"
    shared_sch = shared_dir / "buck_routed.kicad_sch"
    lock_file = shared_dir / "baseline.lock"

    with file_lock(lock_file):
        if not shared_pcb.is_file():
            shutil.copy2(emitted_baselines["buck"]["pcb"], shared_pcb)
            shutil.copy2(emitted_baselines["buck"]["sch"], shared_sch)
            circuit = emitted_baselines["buck"]["circuit"]
            rep = run_all_gates(pcb_path=shared_pcb, sch_path=shared_sch, circuit=circuit, route_if_unrouted=True)
            assert rep["all_passed"] is True, f"Routed baseline failed gates: {rep}"

    worker_dir = tmp_path_factory.mktemp("routed_baseline")
    pcb_p = worker_dir / "buck_routed.kicad_pcb"
    sch_p = worker_dir / "buck_routed.kicad_sch"
    shutil.copy2(shared_pcb, pcb_p)
    shutil.copy2(shared_sch, sch_p)

    return {
        "pcb": pcb_p,
        "sch": sch_p,
        "circuit": emitted_baselines["buck"]["circuit"],
    }
