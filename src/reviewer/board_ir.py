"""Minimal board IR for the reviewer.

Not the full KiCad IR. Just the fields the reviewer reads. Adapters from
`src.kicad.reader` will populate this; tests build it by hand.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Net:
    name: str
    kind: str = "unknown"   # power | ground | signal | clock | diff_pair | high_speed
    voltage_v: float | None = None
    current_a: float | None = None
    edge_rate_s: float | None = None
    pair_member: str | None = None
    reference_net: str | None = None


@dataclass
class Track:
    net_name: str
    start_mm: tuple[float, float]
    end_mm: tuple[float, float]
    width_mil: float
    layer: str


@dataclass
class Via:
    net_name: str | None
    position_mm: tuple[float, float]
    drill_mil: float
    outer_diameter_mil: float
    layers: tuple[str, str]

    @property
    def annular_ring_mil(self) -> float:
        return (self.outer_diameter_mil - self.drill_mil) / 2.0


@dataclass
class Component:
    ref: str
    value: str | None = None
    package_class: str | None = None   # mlcc_smt | leaded | sot223 | qfn | ...
    family: str | None = None
    position_mm: tuple[float, float] | None = None
    pins: dict[str, tuple[float, float]] = field(default_factory=dict)


@dataclass
class Board:
    nets: dict[str, Net] = field(default_factory=dict)
    tracks: list[Track] = field(default_factory=list)
    vias: list[Via] = field(default_factory=list)
    components: list[Component] = field(default_factory=list)
    copper_oz: float = 1.0
    layer_count: int = 2
    epsilon_r: float = 4.4
    has_ground_plane: bool = False
    fab: str | None = None
    defaults_used: list[str] = field(default_factory=list)

    def tracks_of_net(self, net_name: str) -> list[Track]:
        return [t for t in self.tracks if t.net_name == net_name]

    def vias_of_net(self, net_name: str) -> list[Via]:
        return [v for v in self.vias if v.net_name == net_name]
