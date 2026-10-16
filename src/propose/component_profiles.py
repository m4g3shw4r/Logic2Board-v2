"""Component-aware electrical profiles for power management ICs.

Provides deterministic component electrical parameters (switching frequency, reference voltage,
RDS(on), quiescent current, thermal resistance, dropout voltage, and pin mappings) for accurate
SPICE verification and library footprint alignment.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import re


@dataclass(frozen=True)
class ComponentProfile:
    """Electrical and physical profile for a specific power management IC."""
    mpn_prefix: str
    topology: str  # "buck" | "boost" | "ldo" | "buck_boost"
    package: str
    fsw_hz: float
    vref_v: float
    rds_on_ohm: float
    iq_ma: float
    r_theta_ja: float
    dropout_v: float
    pin_map: dict[str, str] = field(default_factory=dict)


CURATED_PROFILES: dict[str, ComponentProfile] = {
    "TPS54302": ComponentProfile(
        mpn_prefix="TPS54302",
        topology="buck",
        package="SOT-23-6",
        fsw_hz=400e3,
        vref_v=0.596,
        rds_on_ohm=0.11,
        iq_ma=0.012,
        r_theta_ja=160.0,
        dropout_v=0.0,
        pin_map={"GND": "1", "SW": "2", "VIN": "3", "FB": "4", "EN": "5", "BOOT": "6"},
    ),
    "MC34063": ComponentProfile(
        mpn_prefix="MC34063",
        topology="buck",
        package="SOIC-8",
        fsw_hz=100e3,
        vref_v=1.25,
        rds_on_ohm=0.85,
        iq_ma=2.5,
        r_theta_ja=110.0,
        dropout_v=0.0,
        pin_map={
            "SW_C": "1",
            "SW_E": "2",
            "SW": "2",
            "TC": "3",
            "GND": "4",
            "FB": "5",
            "VIN": "6",
            "ISENSE": "7",
            "DRV_C": "8",
        },
    ),
    "MP1584": ComponentProfile(
        mpn_prefix="MP1584",
        topology="buck",
        package="SOIC-8",
        fsw_hz=1500e3,
        vref_v=0.8,
        rds_on_ohm=0.18,
        iq_ma=0.1,
        r_theta_ja=110.0,
        dropout_v=0.0,
        pin_map={
            "SW": "1",
            "EN": "2",
            "COMP": "3",
            "FB": "4",
            "GND": "5",
            "FREQ": "6",
            "VIN": "7",
            "BOOT": "8",
        },
    ),
    "LM2596": ComponentProfile(
        mpn_prefix="LM2596",
        topology="buck",
        package="TO-252",
        fsw_hz=150e3,
        vref_v=1.23,
        rds_on_ohm=0.40,
        iq_ma=5.0,
        r_theta_ja=50.0,
        dropout_v=0.0,
        pin_map={"VIN": "1", "SW": "2", "GND": "3", "FB": "4", "EN": "5"},
    ),
    "MT3608": ComponentProfile(
        mpn_prefix="MT3608",
        topology="boost",
        package="SOT-23-6",
        fsw_hz=1200e3,
        vref_v=0.6,
        rds_on_ohm=0.08,
        iq_ma=0.05,
        r_theta_ja=160.0,
        dropout_v=0.0,
        pin_map={"SW": "1", "GND": "2", "FB": "3", "EN": "4", "IN": "5", "NC": "6"},
    ),
    "AMS1117": ComponentProfile(
        mpn_prefix="AMS1117",
        topology="ldo",
        package="SOT-223",
        fsw_hz=0.0,
        vref_v=1.25,
        rds_on_ohm=0.0,
        iq_ma=5.0,
        r_theta_ja=65.0,
        dropout_v=1.1,
        pin_map={"GND": "1", "VOUT": "2", "VIN": "3"},
    ),
    "AP2112": ComponentProfile(
        mpn_prefix="AP2112",
        topology="ldo",
        package="SOT-23-5",
        fsw_hz=0.0,
        vref_v=0.8,
        rds_on_ohm=0.0,
        iq_ma=0.055,
        r_theta_ja=180.0,
        dropout_v=0.25,
        pin_map={"VIN": "1", "GND": "2", "EN": "3", "NC": "4", "VOUT": "5"},
    ),
}


def resolve_component_profile(
    mpn: str,
    topology: str = "buck",
    package: str = "",
) -> ComponentProfile:
    """Resolve component electrical profile by MPN prefix or topology defaults."""
    clean_mpn = (mpn or "").strip().upper()
    clean_top = (topology or "buck").strip().lower()

    # 1. Exact or prefix match against curated table
    for prefix, profile in CURATED_PROFILES.items():
        if clean_mpn.startswith(prefix.upper()):
            return profile

    # 2. Package-aware thermal resistance defaults
    pkg_upper = (package or "").upper()
    if "SOT-23" in pkg_upper or "TSOT-23" in pkg_upper:
        r_theta = 160.0
        default_pkg = "SOT-23-6"
    elif "SOIC-8" in pkg_upper or "SO-8" in pkg_upper:
        r_theta = 110.0
        default_pkg = "SOIC-8"
    elif "SOT-223" in pkg_upper:
        r_theta = 65.0
        default_pkg = "SOT-223"
    elif "TO-252" in pkg_upper or "DPAK" in pkg_upper:
        r_theta = 50.0
        default_pkg = "TO-252"
    elif "QFN" in pkg_upper or "DFN" in pkg_upper:
        r_theta = 45.0
        default_pkg = "QFN-16"
    else:
        r_theta = 120.0
        default_pkg = package or "SOT-23-6"

    # 3. Topology-based fallback defaults
    if clean_top == "ldo":
        return ComponentProfile(
            mpn_prefix=clean_mpn or "GENERIC_LDO",
            topology="ldo",
            package=default_pkg,
            fsw_hz=0.0,
            vref_v=1.25,
            rds_on_ohm=0.0,
            iq_ma=1.0,
            r_theta_ja=r_theta,
            dropout_v=0.35,
            pin_map={"GND": "1", "VOUT": "2", "VIN": "3"},
        )
    elif clean_top == "boost":
        return ComponentProfile(
            mpn_prefix=clean_mpn or "GENERIC_BOOST",
            topology="boost",
            package=default_pkg,
            fsw_hz=1000e3,
            vref_v=0.6,
            rds_on_ohm=0.10,
            iq_ma=0.1,
            r_theta_ja=r_theta,
            dropout_v=0.0,
            pin_map={"SW": "1", "GND": "2", "FB": "3", "EN": "4", "VIN": "5"},
        )
    else:  # buck, buck_boost, flyback
        return ComponentProfile(
            mpn_prefix=clean_mpn or "GENERIC_BUCK",
            topology="buck",
            package=default_pkg,
            fsw_hz=500e3,
            vref_v=0.8,
            rds_on_ohm=0.15,
            iq_ma=0.1,
            r_theta_ja=r_theta,
            dropout_v=0.0,
            pin_map={"GND": "1", "SW": "2", "VIN": "3", "FB": "4", "EN": "5", "BOOT": "6"},
        )
