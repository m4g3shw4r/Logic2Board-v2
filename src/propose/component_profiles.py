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
    vin_max_v: float = 28.0
    pin_map: dict[str, str] = field(default_factory=dict)
    pin_vmax: dict[str, float] = field(default_factory=dict)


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
        vin_max_v=28.0,
        pin_map={"GND": "1", "SW": "2", "VIN": "3", "FB": "4", "EN": "5", "BOOT": "6"},
    ),
    "TPS54360": ComponentProfile(
        mpn_prefix="TPS54360",
        topology="buck",
        package="SOIC-8",
        fsw_hz=400e3,
        vref_v=0.800,
        rds_on_ohm=0.09,
        iq_ma=0.15,
        r_theta_ja=50.0,
        dropout_v=0.0,
        vin_max_v=60.0,
        pin_map={"BOOT": "1", "VIN": "2", "EN": "3", "RT": "4", "FB": "5", "COMP": "6", "GND": "7", "SW": "8"},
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
        vin_max_v=6.0,
        pin_map={"VIN": "1", "GND": "2", "EN": "3", "NC": "4", "VOUT": "5"},
    ),
    "STM32F103": ComponentProfile(
        mpn_prefix="STM32F103",
        topology="mcu",
        package="LQFP-48",
        fsw_hz=72e6,
        vref_v=3.3,
        rds_on_ohm=0.0,
        iq_ma=30.0,
        r_theta_ja=55.0,
        dropout_v=0.0,
        pin_map={
            "VBAT": "1", "PC13": "2", "PC14": "3", "PC15": "4", "OSC_IN": "5", "OSC_OUT": "6",
            "NRST": "7", "VSSA": "8", "VDDA": "9", "PA0": "10", "PA1": "11", "PA2": "12",
            "PA3": "13", "PA4": "14", "PA5": "15", "PA6": "16", "PA7": "17", "PB0": "18",
            "PB1": "19", "PB2": "20", "PB10": "21", "PB11": "22", "VSS_1": "23", "VDD_1": "24",
            "PB12": "25", "PB13": "26", "PB14": "27", "PB15": "28", "PA8": "29", "PA9": "30",
            "PA10": "31", "PA11": "32", "PA12": "33", "PA13": "34", "VSS_2": "35", "VDD_2": "36",
            "PA14": "37", "PA15": "38", "PB3": "39", "PB4": "40", "PB5": "41", "PB6": "42",
            "PB7": "43", "BOOT0": "44", "PB8": "45", "PB9": "46", "VSS_3": "47", "VDD_3": "48",
            # Common functional aliases
            "TX": "30", "RX": "31", "SWDIO": "34", "SWCLK": "37", "SCL": "42", "SDA": "43",
        },
    ),
    "ESP32-WROOM": ComponentProfile(
        mpn_prefix="ESP32-WROOM",
        topology="mcu",
        package="ESP32-WROOM-32",
        fsw_hz=240e6,
        vref_v=3.3,
        rds_on_ohm=0.0,
        iq_ma=80.0,
        r_theta_ja=35.0,
        dropout_v=0.0,
        pin_map={
            "GND_1": "1", "3V3": "2", "EN": "3", "SENSOR_VP": "4", "SENSOR_VN": "5",
            "IO34": "6", "IO35": "7", "IO32": "8", "IO33": "9", "IO25": "10",
            "IO26": "11", "IO27": "12", "IO14": "13", "IO12": "14", "GND_2": "15",
            "IO13": "16", "SD2": "17", "SD3": "18", "CMD": "19", "CLK": "20",
            "SD0": "21", "SD1": "22", "IO15": "23", "IO2": "24", "IO0": "25",
            "IO4": "26", "IO16": "27", "IO17": "28", "IO5": "29", "IO18": "30",
            "IO19": "31", "NC": "32", "IO21": "33", "RXD0": "34", "TXD0": "35",
            "IO22": "36", "IO23": "37", "GND_3": "38", "GND_EP": "39",
            # Functional aliases
            "VDD": "2", "GND": "1", "SDA": "33", "RX": "34", "TX": "35", "SCL": "36",
        },
    ),
    "RP2040": ComponentProfile(
        mpn_prefix="RP2040",
        topology="mcu",
        package="QFN-56",
        fsw_hz=133e6,
        vref_v=3.3,
        rds_on_ohm=0.0,
        iq_ma=20.0,
        r_theta_ja=40.0,
        dropout_v=0.0,
        pin_map={
            "IOVDD_1": "1", "GPIO0": "2", "GPIO1": "3", "GPIO2": "4", "GPIO3": "5",
            "GPIO4": "6", "GPIO5": "7", "GPIO6": "8", "GPIO7": "9", "IOVDD_2": "10",
            "GPIO8": "11", "GPIO9": "12", "GPIO10": "13", "GPIO11": "14", "GPIO12": "15",
            "GPIO13": "16", "GPIO14": "17", "GPIO15": "18", "TESTEN": "19", "XIN": "20",
            "XOUT": "21", "IOVDD_3": "22", "DVDD_1": "23", "SWCLK": "24", "SWD": "25",
            "RUN": "26", "GPIO16": "27", "GPIO17": "28", "GPIO18": "29", "GPIO19": "30",
            "GPIO20": "31", "GPIO21": "32", "IOVDD_4": "33", "GPIO22": "34", "GPIO23": "35",
            "GPIO24": "36", "GPIO25": "37", "USB_VDD_1": "38", "USB_DP": "39", "USB_DM": "40",
            "VREG_VIN": "41", "VREG_VOUT": "42", "USB_VDD_2": "43", "IOVDD_5": "44",
            "ADC_AVDD": "45", "ADC_GPIO26": "46", "ADC_GPIO27": "47", "ADC_GPIO28": "48",
            "ADC_GPIO29": "49", "DVDD_2": "50", "QSPI_SD3": "51", "QSPI_SCLK": "52",
            "QSPI_SD0": "53", "QSPI_SD2": "54", "QSPI_SD1": "55", "QSPI_SS_N": "56",
            "GND_EP": "57",
            # Functional aliases
            "TX": "2", "RX": "3", "SDA": "6", "SCL": "7", "SWDIO": "25", "NRST": "26",
            "VDD": "1", "GND": "57", "DVDD": "23",
        },
        pin_vmax={
            "DVDD": 1.21,
            "DVDD_1": 1.21,
            "DVDD_2": 1.21,
            "VREG_VOUT": 1.1,
        },
    ),
    "BME280": ComponentProfile(
        mpn_prefix="BME280",
        topology="sensor",
        package="LGA-8",
        fsw_hz=0.0,
        vref_v=3.3,
        rds_on_ohm=0.0,
        iq_ma=0.003,
        r_theta_ja=120.0,
        dropout_v=0.0,
        pin_map={
            "GND_1": "1", "CSB": "2", "SDI": "3", "SCK": "4", "SDO": "5",
            "VDDIO": "6", "GND_2": "7", "VDD": "8",
            # Functional aliases
            "GND": "1", "SDA": "3", "SCL": "4", "ADDR": "5",
        },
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
