"""Deterministic board reviewer."""
from .board_ir import Board, Component, Footprint, Line, Net, Pad, Point2D, Text, Track, Via
from .kicad_adapter import board_from_ir, board_from_kicad, board_to_reviewer_input, read_kicad_board
from .report import generate_review_report
from .reviewer import NetReview, ReviewReport, ReviewResultItem, Reviewer

__all__ = [
    "Board", "Net", "Track", "Via", "Component", "Footprint", "Line", "Text", "Pad", "Point2D",
    "Reviewer", "ReviewReport", "NetReview", "ReviewResultItem",
    "board_from_ir", "board_from_kicad", "board_to_reviewer_input", "read_kicad_board",
    "generate_review_report",
]
