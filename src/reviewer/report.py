"""Review report generation pipeline."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from src.knowledge.derive import Deriver
from src.knowledge.query import FactStore

from .board_ir import Board
from .kicad_adapter import board_to_reviewer_input
from .reviewer import ReviewReport, ReviewResultItem, Reviewer

SEED_PATH = Path("books/_facts_seed.yaml")


def generate_review_report(
    reviewer_input: Any,
    domain: str = "all",
    seed_path: Path | str | None = None,
) -> ReviewReport:
    """Generate a deterministic review report from a Board, IRBoard, or file path."""
    board = board_to_reviewer_input(reviewer_input)
    seed = Path(seed_path) if seed_path else SEED_PATH
    store = FactStore.from_yaml(seed)
    deriver = Deriver(store)
    reviewer = Reviewer(deriver)
    return reviewer.review(board, domain=domain)
