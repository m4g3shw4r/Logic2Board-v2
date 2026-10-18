"""Canonical Board IR adapter module (re-exporting canonical models from src.models.ir)."""
from __future__ import annotations

from src.models.ir import (
    Board,
    BoardNet as Net,
    Component,
    Footprint,
    Outline as Line,
    Pad,
    Point as Point2D,
    SilkscreenText as Text,
    Track,
    Via,
)

__all__ = [
    "Board",
    "Component",
    "Footprint",
    "Line",
    "Net",
    "Pad",
    "Point2D",
    "Text",
    "Track",
    "Via",
]
