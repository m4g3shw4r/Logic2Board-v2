"""Compare costs, lead times, and design rule violations across all known fabs."""

from __future__ import annotations

from pathlib import Path
from typing import List, Union
from src.fabs.checker import validate_board_against_fab
from src.fabs.db import load_all_fabs
from src.fabs.models import FabCheckResult
from src.models.ir import Board, Circuit


def compare_fabs(
    board_or_circuit_or_path: Union[Board, Circuit, str, Path]
) -> List[FabCheckResult]:
    """Evaluate a board against all known fabs and return results sorted by cost."""
    all_fabs = load_all_fabs()
    results = []
    for fab_id, fab in sorted(all_fabs.items()):
        res = validate_board_against_fab(board_or_circuit_or_path, fab)
        results.append(res)

    # Sort results: passing first, then by cost ascending
    results.sort(key=lambda r: (not r.passed, r.cost_usd, r.lead_time_days))
    return results
