"""Database loader and queries for PCB manufacturer capabilities."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List, Optional
from src.fabs.models import FabCapabilities


def get_fabs_dir() -> Path:
    """Return the absolute path to the data/fabs directory."""
    project_root = Path(__file__).resolve().parent.parent.parent
    return project_root / "data" / "fabs"


def list_fabs(fabs_dir: Optional[Path] = None) -> List[str]:
    """Return sorted list of known fab identifiers (filenames without .json)."""
    d = fabs_dir or get_fabs_dir()
    if not d.exists():
        return []
    return sorted([p.stem for p in d.glob("*.json")])


def normalize_fab_name(name: str) -> str:
    """Normalize fab name to match JSON file stems (lowercase, alphanumeric)."""
    norm = name.strip().lower()
    # Map common aliases
    alias_map = {
        "jlc": "jlcpcb",
        "jlc pcb": "jlcpcb",
        "pcb way": "pcbway",
        "osh": "oshpark",
        "osh park": "oshpark",
        "seeed studio": "seeed",
        "seeed fusion": "seeed",
        "fusion": "seeed",
        "macro fab": "macrofab",
    }
    return alias_map.get(norm, norm.replace(" ", "").replace("-", "").replace("_", ""))


def load_fab(name: str, fabs_dir: Optional[Path] = None) -> FabCapabilities:
    """Load and validate FabCapabilities for a named fab.

    Raises FileNotFoundError if fab JSON does not exist.
    """
    d = fabs_dir or get_fabs_dir()
    norm = normalize_fab_name(name)
    path = d / f"{norm}.json"
    if not path.exists():
        # Fallback: scan for case-insensitive match or name attribute match
        for p in d.glob("*.json"):
            if p.stem.lower() == norm:
                path = p
                break
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                if normalize_fab_name(data.get("name", "")) == norm:
                    path = p
                    break
            except Exception:
                continue

    if not path.exists():
        known = list_fabs(d)
        raise FileNotFoundError(f"Unknown fab '{name}'. Available fabs: {', '.join(known)}")

    data = json.loads(path.read_text(encoding="utf-8"))
    return FabCapabilities.model_validate(data)


def load_all_fabs(fabs_dir: Optional[Path] = None) -> Dict[str, FabCapabilities]:
    """Load all fab capabilities into a dictionary keyed by fab identifier."""
    d = fabs_dir or get_fabs_dir()
    fabs = {}
    for name in list_fabs(d):
        try:
            fabs[name] = load_fab(name, d)
        except Exception:
            continue
    return fabs
