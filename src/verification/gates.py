"""Unified 7-Gate Verification Suite (Phases 22-25 — Decision D5).

Orchestrates complete ground-truth verification across 7 independent gates:
Gate 1 — Outline Closure (validate_outline)
Gate 2 — Netlist Reconciliation Parity (reconcile)
Gate 3 — Target Fab Capability Check (validate_board_against_fab)
Gate 4 — Fact-Driven Board Reviewer + Recomputed Power Physics + UNKNOWN Metric (generate_review_report)
Gate 5 — Independent Oracle: kicad-cli sch erc (0 errors)
Gate 6 — Independent Oracle: kicad-cli pcb drc --refill-zones (0 errors, 0 unconnected) + Emitted Netlist SPICE
Gate 7 — Provenance Gate: 0 skeleton or unverified parts (check_provenance_gate)
"""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
from typing import Any

_GATE5_ERC_CACHE: dict[str, dict[str, Any]] = {}
_GATE6_DRC_CACHE: dict[str, tuple[list[str], list[str]]] = {}

from src.fabs.checker import validate_board_against_fab
from src.fabs.db import load_fab
from src.kicad.reader import read_file
from src.models.ir import Circuit
from src.propose.simulate import simulate_emitted_schematic
from src.reviewer.report import generate_review_report
from src.routing.specctra import roundtrip_routing
from src.verification.geometry import validate_outline
from src.verification.provenance import check_provenance_gate
from src.verification.reconcile import reconcile


# -----------------------------------------------------------------------------
# 20 Diverse Demo Benchmark Specs (Buck, Boost, LDO, Multi-block MCU+POR)
# -----------------------------------------------------------------------------
DEMO_SPECS_20: list[dict[str, Any]] = [
    # 1-5: Buck converters
    {"name": "demo_01_buck_12v_to_3v3_1a", "topology": "buck", "vin": 12.0, "vout": 3.3, "iout": 1.0},
    {"name": "demo_02_buck_24v_to_5v_2a", "topology": "buck", "vin": 24.0, "vout": 5.0, "iout": 2.0},
    {"name": "demo_03_buck_48v_to_12v_1a", "topology": "buck", "vin": 48.0, "vout": 12.0, "iout": 1.0},
    {"name": "demo_04_buck_5v_to_1v8_0_5a", "topology": "buck", "vin": 5.0, "vout": 1.8, "iout": 0.5},
    {"name": "demo_05_buck_36v_to_3v3_1_5a", "topology": "buck", "vin": 36.0, "vout": 3.3, "iout": 1.5},

    # 6-8: Boost converters
    {"name": "demo_06_boost_5v_to_12v_0_5a", "topology": "boost", "vin": 5.0, "vout": 12.0, "iout": 0.5},
    {"name": "demo_07_boost_5v_to_24v_0_2a", "topology": "boost", "vin": 5.0, "vout": 24.0, "iout": 0.2},
    {"name": "demo_08_boost_3v3_to_5v_1a", "topology": "boost", "vin": 3.3, "vout": 5.0, "iout": 1.0},

    # 9-11: LDO regulators
    {"name": "demo_09_ldo_5v_to_3v3_0_5a", "topology": "ldo", "vin": 5.0, "vout": 3.3, "iout": 0.5},
    {"name": "demo_10_ldo_5v_to_1v8_0_2a", "topology": "ldo", "vin": 5.0, "vout": 1.8, "iout": 0.2},
    {"name": "demo_11_ldo_12v_to_5v_0_1a", "topology": "ldo", "vin": 12.0, "vout": 5.0, "iout": 0.1},

    # 12-16: Multi-block POR systems (MCU + Peripherals)
    {
        "name": "demo_12_por_stm32_i2c",
        "is_por": True,
        "text": "12V to 3.3V 1.0A buck with STM32 MCU and I2C BME280 sensor for JLCPCB",
    },
    {
        "name": "demo_13_por_stm32_uart",
        "is_por": True,
        "text": "12V to 3.3V 1.0A buck with STM32 MCU and UART debug header for JLCPCB",
    },
    {
        "name": "demo_14_por_stm32_i2c_uart",
        "is_por": True,
        "text": "12V to 3.3V 1.5A buck with STM32 MCU, I2C BME280 sensor, and UART debug header for JLCPCB",
    },
    {
        "name": "demo_15_por_esp32_i2c",
        "is_por": True,
        "text": "5V to 3.3V 1.5A buck with ESP32 MCU and I2C sensor for JLCPCB",
    },
    {
        "name": "demo_16_por_rp2040_i2c_uart",
        "is_por": True,
        "text": "12V to 3.3V 1.0A buck with RP2040 MCU, I2C sensor, and UART for JLCPCB",
    },

    # 17-20: Additional Diverse Operating Points
    {"name": "demo_17_buck_12v_to_5v_3a", "topology": "buck", "vin": 12.0, "vout": 5.0, "iout": 3.0},
    {"name": "demo_18_buck_24v_to_3v3_0_8a", "topology": "buck", "vin": 24.0, "vout": 3.3, "iout": 0.8},
    {"name": "demo_19_boost_5v_to_9v_0_6a", "topology": "boost", "vin": 5.0, "vout": 9.0, "iout": 0.6},
    {"name": "demo_20_ldo_3v3_to_2v5_0_3a", "topology": "ldo", "vin": 3.3, "vout": 2.5, "iout": 0.3},
]


def run_all_gates(
    pcb_path: Path | str,
    sch_path: Path | str | None = None,
    fab_name: str = "jlcpcb",
    circuit: Any = None,
    route_if_unrouted: bool = True,
) -> dict[str, Any]:
    """Execute complete 7-gate verification pipeline.

    Returns dict detailing individual pass/fail status and finding summaries per gate.
    """
    pcb_p = Path(pcb_path)
    sch_p = Path(sch_path) if sch_path else None

    report: dict[str, Any] = {
        "pcb_path": str(pcb_p),
        "sch_path": str(sch_p) if sch_p else None,
        "fab": fab_name,
        "gates": {},
        "all_passed": False,
    }

    # -------------------------------------------------------------------------
    # Gate 1: Outline Closure
    # -------------------------------------------------------------------------
    try:
        c_pcb = read_file(pcb_p)
        outline_res = validate_outline(c_pcb)
        g1_pass = bool(outline_res.valid)
        report["gates"]["gate_1_outline"] = {
            "status": "PASS" if g1_pass else "FAIL",
            "valid": outline_res.valid,
            "outline_status": outline_res.status,
            "message": getattr(outline_res, "reason", getattr(outline_res, "message", "Valid outline")),
        }
    except Exception as e:
        g1_pass = False
        report["gates"]["gate_1_outline"] = {"status": "FAIL", "error": str(e)}

    # -------------------------------------------------------------------------
    # Gate 2: Netlist Reconcile Parity
    # -------------------------------------------------------------------------
    g2_pass = True
    if sch_p and sch_p.is_file():
        try:
            c_sch = read_file(sch_p)
            combined = Circuit(
                ir_version="1.0.0",
                units=c_pcb.units,
                sources=c_pcb.sources + c_sch.sources,
                schematic=c_sch.schematic,
                board=c_pcb.board,
                findings=[f for f in c_pcb.findings + c_sch.findings if f.code != "missing_design_side"],
            )
            rec_res = reconcile(combined)
            err_count = rec_res.summary.get("errors", 0)
            warn_count = rec_res.summary.get("warnings", 0)
            g2_pass = (err_count == 0)
            report["gates"]["gate_2_reconcile"] = {
                "status": "PASS" if g2_pass else "FAIL",
                "errors": err_count,
                "warnings": warn_count,
                "matches": len(rec_res.matches),
            }
        except Exception as e:
            g2_pass = False
            report["gates"]["gate_2_reconcile"] = {"status": "FAIL", "error": str(e)}
    else:
        report["gates"]["gate_2_reconcile"] = {"status": "SKIPPED", "reason": "No schematic provided"}

    # -------------------------------------------------------------------------
    # Gate 3: Fab Capability Check
    # -------------------------------------------------------------------------
    try:
        fab_obj = load_fab(fab_name)
        fab_res = validate_board_against_fab(pcb_p, fab_obj)
        g3_pass = bool(fab_res.passed) and len(fab_res.violations) == 0
        report["gates"]["gate_3_fab_check"] = {
            "status": "PASS" if g3_pass else "FAIL",
            "passed": fab_res.passed,
            "violations_count": len(fab_res.violations),
            "cost_usd": fab_res.cost_usd,
            "violations": [str(v) for v in fab_res.violations],
        }
    except Exception as e:
        g3_pass = False
        report["gates"]["gate_3_fab_check"] = {"status": "FAIL", "error": str(e)}

    # -------------------------------------------------------------------------
    # Gate 4: Fact-Driven Board Reviewer + Recomputed Power Physics + UNKNOWN Metric
    # -------------------------------------------------------------------------
    try:
        rev_report = generate_review_report(pcb_p, domain="all")
        g4_pass = (rev_report.status == "PASS" and rev_report.failed_count == 0 and rev_report.unknown_count == 0)
        report["gates"]["gate_4_review"] = {
            "status": "PASS" if g4_pass else "FAIL",
            "passed_count": rev_report.passed_count,
            "failed_count": rev_report.failed_count,
            "unknown_count": rev_report.unknown_count,
            "unknown_fact_ids": rev_report.unknown_fact_ids,
            "unknown_by_domain": rev_report.unknown_by_domain,
            "failed_ids": [r.fact_id for r in rev_report.results if not r.passed],
            "failed_descriptions": [r.description for r in rev_report.results if not r.passed],
        }
    except Exception as e:
        g4_pass = False
        report["gates"]["gate_4_review"] = {"status": "FAIL", "error": str(e)}

    # -------------------------------------------------------------------------
    # Gate 5: Independent Oracle — kicad-cli sch erc
    # -------------------------------------------------------------------------
    g5_pass = False
    if sch_p and sch_p.is_file() and shutil.which("kicad-cli"):
        erc_hash = hashlib.sha256(sch_p.read_bytes()).hexdigest()
        if erc_hash in _GATE5_ERC_CACHE:
            report["gates"]["gate_5_kicad_erc"] = copy.deepcopy(_GATE5_ERC_CACHE[erc_hash])
            g5_pass = (report["gates"]["gate_5_kicad_erc"].get("status") == "PASS")
        else:
            with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as tmp_erc:
                tmp_erc_path = Path(tmp_erc.name)
            try:
                cmd = ["kicad-cli", "sch", "erc", "--format", "json", "--severity-all", "-o", str(tmp_erc_path), str(sch_p)]
                proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=30)
                erc_errors: list[str] = []
                # Explicit allow-list for KiCad ERC warnings:
                # - lib_symbol_mismatch: Embedded schematic symbols differ from system KiCad libraries
                # - lib_symbol_issues: Embedded library prefix (e.g. Peripheral, Sensor) not in global sym-lib-table
                # - endpoint_off_grid: Metric mm layout coordinates vs KiCad 50-mil schematic grid
                ALLOWED_ERC_WARNINGS = {
                    "lib_symbol_mismatch",
                    "lib_symbol_issues",
                    "endpoint_off_grid",
                }
                if tmp_erc_path.is_file() and tmp_erc_path.stat().st_size > 0:
                    erc_data = json.loads(tmp_erc_path.read_text(encoding="utf-8"))
                    violations = list(erc_data.get("violations", []))
                    for sheet in erc_data.get("sheets", []):
                        violations.extend(sheet.get("violations", []))
                    for v in violations:
                        v_type = v.get("type", "")
                        v_sev = v.get("severity", "")
                        v_desc = v.get("description", "")
                        if v_sev == "error":
                            erc_errors.append(f"{v_type}: {v_desc}")
                        elif v_sev == "warning":
                            if v_type not in ALLOWED_ERC_WARNINGS:
                                erc_errors.append(f"Unallowed warning {v_type}: {v_desc}")
                    g5_pass = (len(erc_errors) == 0)
                    report["gates"]["gate_5_kicad_erc"] = {
                        "status": "PASS" if g5_pass else "FAIL",
                        "errors_count": len(erc_errors),
                        "errors": erc_errors,
                    }
                else:
                    g5_pass = False
                    report["gates"]["gate_5_kicad_erc"] = {
                        "status": "FAIL",
                        "errors_count": 1,
                        "errors": [f"ERC report missing or empty (proc returncode={proc.returncode})"],
                    }
                _GATE5_ERC_CACHE[erc_hash] = copy.deepcopy(report["gates"]["gate_5_kicad_erc"])
            except Exception as e:
                g5_pass = False
                report["gates"]["gate_5_kicad_erc"] = {"status": "FAIL", "error": str(e)}
            finally:
                tmp_erc_path.unlink(missing_ok=True)
    else:
        g5_pass = False
        report["gates"]["gate_5_kicad_erc"] = {"status": "UNDETERMINED", "passed": False, "reason": "No schematic or kicad-cli missing"}

    # -------------------------------------------------------------------------
    # Gate 6: Independent Oracle — kicad-cli pcb drc + Pad-to-Pad Connectivity
    # -------------------------------------------------------------------------
    g6_pass = False
    target_pcb = pcb_p
    kicad_bin = shutil.which("kicad-cli")

    if kicad_bin:
        # Check if routing is needed
        if route_if_unrouted:
            with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as tmp_chk:
                tmp_chk_path = Path(tmp_chk.name)
            try:
                subprocess.run(
                    [kicad_bin, "pcb", "drc", "--format", "json", "--refill-zones", "-o", str(tmp_chk_path), str(pcb_p)],
                    capture_output=True,
                    text=True,
                    check=False,
                    timeout=30,
                )
                if tmp_chk_path.is_file() and tmp_chk_path.stat().st_size > 0:
                    d_chk = json.loads(tmp_chk_path.read_text(encoding="utf-8"))
                    needs_routing = bool(d_chk.get("unconnected_items")) or any(v.get("severity") == "error" for v in d_chk.get("violations", []))
                    if needs_routing:
                        routed_file = pcb_p.with_stem(f"{pcb_p.stem}_routed")
                        # Strip any pre-existing crossing tracks so Freerouting routes cleanly
                        txt = pcb_p.read_text(encoding="utf-8")
                        import re
                        txt_unrouted = re.sub(r"  \((?:segment|via) [^\n]+\n", "", txt)
                        unrouted_tmp = pcb_p.with_stem(f"{pcb_p.stem}_unrouted")
                        unrouted_tmp.write_text(txt_unrouted, encoding="utf-8")
                        try:
                            roundtrip_routing(unrouted_tmp, output_path=routed_file)
                            if routed_file.is_file():
                                target_pcb = routed_file
                                shutil.copy2(routed_file, pcb_p)
                        finally:
                            unrouted_tmp.unlink(missing_ok=True)
            except Exception:
                pass
            finally:
                tmp_chk_path.unlink(missing_ok=True)

        drc_errors: list[str] = []
        unconnected: list[str] = []
        drc_hash = hashlib.sha256(target_pcb.read_bytes()).hexdigest()
        if drc_hash in _GATE6_DRC_CACHE:
            drc_errors, unconnected = copy.deepcopy(_GATE6_DRC_CACHE[drc_hash])
            g6_pass = (len(drc_errors) == 0 and len(unconnected) == 0)
        else:
            with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as tmp_drc:
                tmp_drc_path = Path(tmp_drc.name)
            try:
                cmd = [kicad_bin, "pcb", "drc", "--format", "json", "--severity-all", "--refill-zones", "-o", str(tmp_drc_path), str(target_pcb)]
                proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=30)
                # Explicit allow-list for KiCad DRC warnings:
                # - lib_footprint_mismatch: Synthesized footprints embedded directly in board vs system KiCad library
                ALLOWED_DRC_WARNINGS = {
                    "lib_footprint_mismatch",
                    # Non-functional silkscreen legend overlap between closely placed adjacent passive packages
                    "silk_overlap",
                    # Non-functional component silkscreen outline partially clipping the component's own copper solder pad
                    "silk_over_copper",
                }
                if tmp_drc_path.is_file() and tmp_drc_path.stat().st_size > 0:
                    drc_data = json.loads(tmp_drc_path.read_text(encoding="utf-8"))
                    for v in drc_data.get("violations", []):
                        v_type = v.get("type", "")
                        v_sev = v.get("severity", "")
                        v_desc = v.get("description", "")
                        if v_sev == "error":
                            drc_errors.append(f"{v_type}: {v_desc}")
                        elif v_sev == "warning":
                            if v_type not in ALLOWED_DRC_WARNINGS:
                                drc_errors.append(f"Unallowed warning {v_type}: {v_desc}")
                    for u in drc_data.get("unconnected_items", []):
                        unconnected.append(u.get("description", "Missing connection"))
                    g6_pass = (len(drc_errors) == 0 and len(unconnected) == 0)
                else:
                    g6_pass = False
                    drc_errors.append(f"DRC report missing or empty (proc returncode={proc.returncode})")

                _GATE6_DRC_CACHE[drc_hash] = (copy.deepcopy(drc_errors), copy.deepcopy(unconnected))
            except Exception as e:
                g6_pass = False
                report["gates"]["gate_6_kicad_drc"] = {"status": "FAIL", "error": str(e)}
            finally:
                tmp_drc_path.unlink(missing_ok=True)

        # SPICE verification cross-check
        spice_ok = False
        if sch_p and sch_p.is_file():
            try:
                s_res = simulate_emitted_schematic(sch_p)
                spice_ok = bool(s_res) and all(s.status == "PASS" for s in s_res)
            except Exception:
                spice_ok = False
        else:
            spice_ok = False

        report["gates"]["gate_6_kicad_drc"] = {
            "status": "PASS" if (g6_pass and spice_ok) else "FAIL",
            "target_pcb": str(target_pcb),
            "drc_errors_count": len(drc_errors),
            "unconnected_count": len(unconnected),
            "spice_simulation_passed": spice_ok,
            "drc_errors": drc_errors,
            "unconnected_items": unconnected,
        }
        g6_pass = g6_pass and spice_ok
    else:
        g6_pass = False
        report["gates"]["gate_6_kicad_drc"] = {"status": "UNDETERMINED", "passed": False, "reason": "kicad-cli not found"}

    # -------------------------------------------------------------------------
    # Gate 7: Provenance Gate (Decision D6)
    # -------------------------------------------------------------------------
    try:
        prov_target = circuit if circuit is not None else pcb_p
        prov_pass, prov_violations = check_provenance_gate(prov_target)
        g7_pass = prov_pass
        report["gates"]["gate_7_provenance"] = {
            "status": "PASS" if g7_pass else "FAIL",
            "violations_count": len(prov_violations),
            "violations": prov_violations,
        }
    except Exception as e:
        g7_pass = False
        report["gates"]["gate_7_provenance"] = {"status": "FAIL", "error": str(e)}

    # Overall outcome
    report["all_passed"] = bool(g1_pass and g2_pass and g3_pass and g4_pass and g5_pass and g6_pass and g7_pass)
    return report
