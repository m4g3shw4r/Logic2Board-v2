"""Bridge between verified local library assets, component profiles, and schematic/PCB emitter.

Inspects local library (library/index.db, footprints, symbols) and component profiles to provide
verified pin mappings and pad geometries rather than static template assumptions.
"""
from __future__ import annotations

from pathlib import Path
import re
from typing import Any

from src.emit.circuit import normalize_ic_package
from src.library.manager import LibraryIndex
from src.propose.component_profiles import CURATED_PROFILES, resolve_component_profile


def _get_standard_ipc7351_pads(package_name: str) -> list[tuple[str, float, float, float, float]]:
    """Return standard IPC-7351 pad coordinates and sizes for package families.

    Returns: list of (pad_number, rel_x_mm, rel_y_mm, width_mm, height_mm)
    """
    pkg = package_name.upper()

    if "SOT-23-3" in pkg or "SOT23-3" in pkg:
        return [
            ("1", -0.95, 1.0, 0.6, 1.0),
            ("2", 0.95, 1.0, 0.6, 1.0),
            ("3", 0.0, -1.0, 0.6, 1.0),
        ]
    elif "SOT-23-5" in pkg or "SOT23-5" in pkg:
        return [
            ("1", -0.95, 1.3, 0.6, 1.05),
            ("2", 0.0, 1.3, 0.6, 1.05),
            ("3", 0.95, 1.3, 0.6, 1.05),
            ("4", 0.95, -1.3, 0.6, 1.05),
            ("5", -0.95, -1.3, 0.6, 1.05),
        ]
    elif "SOT-23-6" in pkg or "SOT23-6" in pkg or "TSOT-23-6" in pkg or "SOT-23" in pkg:
        return [
            ("1", -0.95, 1.35, 0.6, 1.05),
            ("2", 0.0, 1.35, 0.6, 1.05),
            ("3", 0.95, 1.35, 0.6, 1.05),
            ("4", 0.95, -1.35, 0.6, 1.05),
            ("5", 0.0, -1.35, 0.6, 1.05),
            ("6", -0.95, -1.35, 0.6, 1.05),
        ]
    elif "SOT-223" in pkg or "SOT223" in pkg:
        return [
            ("1", -2.3, 1.35, 1.0, 1.2),
            ("2", 0.0, 1.35, 1.0, 1.2),
            ("3", 2.3, 1.35, 1.0, 1.2),
            ("4", 0.0, -3.15, 3.3, 1.6),
        ]
    elif "SOIC-8" in pkg or "SO-8" in pkg:
        pads: list[tuple[str, float, float, float, float]] = []
        for i in range(1, 5):
            y = -1.905 + (i - 1) * 1.27
            pads.append((str(i), -2.7, round(y, 3), 0.6, 1.5))
        for i in range(5, 9):
            y = 1.905 - (i - 5) * 1.27
            pads.append((str(i), 2.7, round(y, 3), 0.6, 1.5))
        return pads
    elif "TSSOP-8" in pkg:
        pads = []
        for i in range(1, 5):
            y = -0.975 + (i - 1) * 0.65
            pads.append((str(i), -2.2, round(y, 3), 0.45, 1.0))
        for i in range(5, 9):
            y = 0.975 - (i - 5) * 0.65
            pads.append((str(i), 2.2, round(y, 3), 0.45, 1.0))
        return pads
    elif "TO-252" in pkg or "DPAK" in pkg:
        return [
            ("1", -2.28, 2.5, 1.0, 1.6),
            ("2", 0.0, -2.5, 6.5, 5.8),
            ("3", 2.28, 2.5, 1.0, 1.6),
        ]
    elif "QFN-16" in pkg:
        pads = []
        for i in range(1, 5):
            pads.append((str(i), -1.5, round(-0.75 + (i - 1) * 0.5, 2), 0.6, 0.3))
        for i in range(5, 9):
            pads.append((str(i), round(-0.75 + (i - 5) * 0.5, 2), 1.5, 0.3, 0.6))
        for i in range(9, 13):
            pads.append((str(i), 1.5, round(0.75 - (i - 9) * 0.5, 2), 0.6, 0.3))
        for i in range(13, 17):
            pads.append((str(i), round(0.75 - (i - 13) * 0.5, 2), -1.5, 0.3, 0.6))
        return pads
    elif "LQFP-48" in pkg or "LQFP48" in pkg:
        pads = []
        for i in range(1, 13):
            pads.append((str(i), -4.3, round(-2.75 + (i - 1) * 0.5, 3), 1.2, 0.3))
        for i in range(13, 25):
            pads.append((str(i), round(-2.75 + (i - 13) * 0.5, 3), 4.3, 0.3, 1.2))
        for i in range(25, 37):
            pads.append((str(i), 4.3, round(2.75 - (i - 25) * 0.5, 3), 1.2, 0.3))
        for i in range(37, 49):
            pads.append((str(i), round(2.75 - (i - 37) * 0.5, 3), -4.3, 0.3, 1.2))
        return pads
    elif "ESP32" in pkg or "WROOM" in pkg:
        pads = []
        for i in range(1, 15):
            pads.append((str(i), -9.0, round(-8.255 + (i - 1) * 1.27, 3), 1.5, 0.9))
        for i in range(15, 25):
            pads.append((str(i), round(-5.715 + (i - 15) * 1.27, 3), 12.0, 0.9, 1.5))
        for i in range(25, 39):
            pads.append((str(i), 9.0, round(8.255 - (i - 25) * 1.27, 3), 1.5, 0.9))
        pads.append(("39", 0.0, 0.0, 5.0, 5.0))
        return pads
    elif "QFN-56" in pkg or "QFN56" in pkg:
        pads = []
        for i in range(1, 15):
            pads.append((str(i), -3.5, round(-2.6 + (i - 1) * 0.4, 3), 0.8, 0.25))
        for i in range(15, 29):
            pads.append((str(i), round(-2.6 + (i - 15) * 0.4, 3), 3.5, 0.25, 0.8))
        for i in range(29, 43):
            pads.append((str(i), 3.5, round(2.6 - (i - 29) * 0.4, 3), 0.8, 0.25))
        for i in range(43, 57):
            pads.append((str(i), round(2.6 - (i - 43) * 0.4, 3), -3.5, 0.25, 0.8))
        pads.append(("57", 0.0, 0.0, 5.6, 5.6))
        return pads
    elif "LGA-8" in pkg or "LGA8" in pkg or "BME280" in pkg:
        pads = []
        for i in range(1, 5):
            pads.append((str(i), -1.0, round(-0.975 + (i - 1) * 0.65, 3), 0.5, 0.35))
        for i in range(5, 9):
            pads.append((str(i), 1.0, round(0.975 - (i - 5) * 0.65, 3), 0.5, 0.35))
        return pads

    # Fallback 2-pad SMT
    return [
        ("1", -0.95, 0.0, 1.0, 1.3),
        ("2", 0.95, 0.0, 1.0, 1.3),
    ]


def _parse_kicad_mod_pads(mod_path: Path) -> list[tuple[str, float, float, float, float]]:
    """Extract pad tuples from a KiCad .kicad_mod file."""
    pads: list[tuple[str, float, float, float, float]] = []
    if not mod_path.is_file():
        return pads

    content = mod_path.read_text(encoding="utf-8", errors="ignore")
    # Match patterns like: (pad "1" smd roundrect (at -0.75 0) (size 0.8 0.9) ...)
    pattern = re.compile(r'\(pad\s+"?([^"\s]+)"?\s+[^()]+\(at\s+([-0-9.]+)\s+([-0-9.]+)[^)]*\)\s+\(size\s+([-0-9.]+)\s+([-0-9.]+)\)')
    for match in pattern.finditer(content):
        pad_num = match.group(1)
        x = float(match.group(2))
        y = float(match.group(3))
        w = float(match.group(4))
        h = float(match.group(5))
        pads.append((pad_num, x, y, w, h))

    return pads


def get_verified_component_geometry(
    mpn: str,
    topology: str = "buck",
    fallback_package: str = "",
    lib_root: Path | None = None,
) -> dict[str, Any]:
    """Retrieve verified component geometry, pin mapping, and pad layout.

    Returns dict with:
        - package: normalized KiCad library footprint string
        - pin_map: dict of role -> pin number string
        - pads: list of (pad_num, rel_x_mm, rel_y_mm, width_mm, height_mm)
        - provenance: "library_verified" | "component_profile" | "ipc7351_fallback"
    """
    clean_mpn = (mpn or "").strip()
    root = lib_root or Path("library")

    # 1. Check local library database
    index_db = root / "index.db"
    entry = None
    if index_db.is_file():
        try:
            idx = LibraryIndex(index_db)
            entry = idx.get(clean_mpn)
        except Exception:
            entry = None

    if entry is not None:
        raw_pkg = entry.package or fallback_package or "SOIC-8"
        norm_pkg = normalize_ic_package(raw_pkg)
        profile = resolve_component_profile(clean_mpn, topology, raw_pkg)
        pin_map = profile.pin_map

        pads: list[tuple[str, float, float, float, float]] = []
        if entry.footprint_path:
            fp_path = root / entry.footprint_path
            pads = _parse_kicad_mod_pads(fp_path)
        if not pads:
            pads = _get_standard_ipc7351_pads(raw_pkg)

        return {
            "package": norm_pkg,
            "raw_package": raw_pkg,
            "pin_map": pin_map,
            "pads": pads,
            "provenance": "library_verified",
        }

    # 2. Check curated component profile
    clean_upper = clean_mpn.upper()
    is_curated = any(clean_upper.startswith(prefix.upper()) for prefix in CURATED_PROFILES)

    if is_curated and clean_mpn:
        profile = resolve_component_profile(clean_mpn, topology, fallback_package)
        raw_pkg = profile.package or fallback_package
        norm_pkg = normalize_ic_package(raw_pkg)
        pads = _get_standard_ipc7351_pads(raw_pkg)

        return {
            "package": norm_pkg,
            "raw_package": raw_pkg,
            "pin_map": profile.pin_map,
            "pads": pads,
            "provenance": "component_profile",
        }

    # 3. Fallback to generic IPC-7351 package geometry
    profile = resolve_component_profile(clean_mpn, topology, fallback_package)
    raw_pkg = fallback_package or profile.package or "SOT-23-6"
    norm_pkg = normalize_ic_package(raw_pkg)
    pads = _get_standard_ipc7351_pads(raw_pkg)

    return {
        "package": norm_pkg,
        "raw_package": raw_pkg,
        "pin_map": profile.pin_map,
        "pads": pads,
        "provenance": "ipc7351_fallback",
    }
