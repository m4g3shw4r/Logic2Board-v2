"""Manufacturer capability database and verification subsystem."""

from src.fabs.models import (
    FabCapabilities,
    FabCheckResult,
    Stackup,
    TraceSpace,
    Drill,
    Silkscreen,
    Soldermask,
    AssemblyCapabilities,
    Panelization,
    CostModel,
    LeadTime,
)
from src.fabs.db import (
    get_fabs_dir,
    list_fabs,
    load_fab,
    load_all_fabs,
    normalize_fab_name,
)
from src.fabs.checker import (
    extract_board_stats,
    validate_board_against_fab,
)
from src.fabs.compare import (
    compare_fabs,
)

__all__ = [
    "FabCapabilities",
    "FabCheckResult",
    "Stackup",
    "TraceSpace",
    "Drill",
    "Silkscreen",
    "Soldermask",
    "AssemblyCapabilities",
    "Panelization",
    "CostModel",
    "LeadTime",
    "get_fabs_dir",
    "list_fabs",
    "load_fab",
    "load_all_fabs",
    "normalize_fab_name",
    "extract_board_stats",
    "validate_board_against_fab",
    "compare_fabs",
]
