"""Pydantic models for manufacturer capabilities, constraints, and validation results."""

from __future__ import annotations

import math
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field


class Stackup(BaseModel):
    """Named PCB layer stackup configuration."""
    model_config = ConfigDict(populate_by_name=True)

    name: str
    layers: int
    thickness_mm: float
    copper_outer_oz: float
    copper_inner_oz: float
    dielectric_material: str
    impedance_controlled: bool = False


class TraceSpace(BaseModel):
    """Trace width and spacing limits."""
    model_config = ConfigDict(populate_by_name=True)

    min_trace_mm: float
    min_space_mm: float
    by_copper_oz: dict[str, dict[str, float]] = Field(default_factory=dict)


class Drill(BaseModel):
    """Drilling and annular ring capabilities."""
    model_config = ConfigDict(populate_by_name=True)

    min_drill_mm: float
    min_annular_ring_mm: float
    pth_to_copper_mm: float = 0.254


class Silkscreen(BaseModel):
    """Silkscreen design rules and options."""
    model_config = ConfigDict(populate_by_name=True)

    min_text_height_mm: float
    min_text_width_mm: float
    min_clearance_mm: float = 0.15
    colors: list[str] = Field(default_factory=list)


class Soldermask(BaseModel):
    """Soldermask rules and available colors."""
    model_config = ConfigDict(populate_by_name=True)

    min_bridge_mm: float
    min_expansion_mm: float = 0.05
    colors: list[str] = Field(default_factory=list)


class AssemblyCapabilities(BaseModel):
    """SMT / THT assembly capabilities."""
    model_config = ConfigDict(populate_by_name=True)

    supported: bool
    sides: list[str] = Field(default_factory=list)
    min_component_size: str = "UNKNOWN"
    placement_accuracy_mm: float | None = None
    min_pitch_mm: float | None = None
    sourcing: list[str] = Field(default_factory=list)


class Panelization(BaseModel):
    """Panelization options and limits."""
    model_config = ConfigDict(populate_by_name=True)

    v_cut: bool = False
    mouse_bites: bool = True
    tooling_strips: bool = True
    min_panel_size_mm: list[float] = Field(default_factory=list)
    max_panel_size_mm: list[float] = Field(default_factory=list)


class CostModel(BaseModel):
    """Callable parametric cost approximation formula."""
    model_config = ConfigDict(populate_by_name=True)

    base_cost_usd: float = 0.0
    cost_per_layer: float = 0.0
    cost_per_area_cm2: float = 0.0
    nre_usd: float = 0.0

    def calculate(self, layers: int = 2, area_cm2: float = 25.0, qty: int = 5, assembly: bool = False) -> float:
        """Calculate approximate PCB manufacturing cost in USD."""
        extra_layers = max(0, layers - 2)
        base = self.base_cost_usd
        layer_cost = extra_layers * self.cost_per_layer
        area_cost = area_cm2 * self.cost_per_area_cm2
        assembly_fee = 10.0 if assembly else 0.0
        total = base + layer_cost + area_cost + self.nre_usd + assembly_fee
        return round(float(total), 2)


class LeadTime(BaseModel):
    """Callable parametric lead time approximation formula."""
    model_config = ConfigDict(populate_by_name=True)

    base_days: float = 3.0
    days_per_layer: float = 0.5
    rush_multiplier: float = 0.5

    def calculate(self, layers: int = 2, is_rush: bool = False) -> float:
        """Calculate approximate lead time in business days."""
        extra_layers = max(0, layers - 2)
        days = self.base_days + (extra_layers * self.days_per_layer)
        if is_rush:
            days = max(1.0, days * self.rush_multiplier)
        return round(float(days), 1)


class FabCapabilities(BaseModel):
    """Comprehensive capabilities and rules for a PCB manufacturer."""
    model_config = ConfigDict(populate_by_name=True)

    name: str
    url: str
    source_urls: list[str] = Field(default_factory=list)
    captured_date: str
    notes: str = ""
    layers: list[int]
    stackups: list[Stackup] = Field(default_factory=list)
    trace_space: TraceSpace
    drill: Drill
    silkscreen: Silkscreen
    soldermask: Soldermask
    surface_finish: list[str] = Field(default_factory=list)
    assembly: AssemblyCapabilities
    panelization: Panelization
    cost_model: CostModel
    lead_time: LeadTime
    provenance: dict[str, str] = Field(default_factory=dict)

    def calculate_cost(self, layers: int = 2, area_cm2: float = 25.0, qty: int = 5, assembly: bool = False) -> float:
        return self.cost_model.calculate(layers=layers, area_cm2=area_cm2, qty=qty, assembly=assembly)

    def calculate_lead_time(self, layers: int = 2, is_rush: bool = False) -> float:
        return self.lead_time.calculate(layers=layers, is_rush=is_rush)


class FabCheckResult(BaseModel):
    """Validation report of a board or proposal against a manufacturer's rules."""
    model_config = ConfigDict(populate_by_name=True)

    fab_name: str
    passed: bool
    violations: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    board_stats: dict[str, Any] = Field(default_factory=dict)
    cost_usd: float = 0.0
    lead_time_days: float = 0.0
