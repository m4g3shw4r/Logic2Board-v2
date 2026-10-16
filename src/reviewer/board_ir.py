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
class Point2D:
    x: float
    y: float


@dataclass
class Line:
    start: Point2D
    end: Point2D
    layer: str = "Edge.Cuts"


@dataclass
class Text:
    text: str = ""
    layer: str = "F.SilkS"
    height_mm: float = 1.0
    width_mm: float = 1.0
    stroke_width_mm: float = 0.15
    position_mm: tuple[float, float] = (0.0, 0.0)


@dataclass
class Pad:
    number: str = ""
    position_mm: tuple[float, float] = (0.0, 0.0)
    size_mm: tuple[float, float] = (0.0, 0.0)
    net_name: str | None = None
    layers: list[str] = field(default_factory=list)
    rotation: float = 0.0


@dataclass
class Component:
    ref: str
    value: str | None = None
    package_class: str | None = None   # mlcc_smt | leaded | sot223 | qfn | ...
    family: str | None = None
    position_mm: tuple[float, float] | None = None
    rotation: float = 0.0
    pins: dict[str, tuple[float, float]] = field(default_factory=dict)
    graphic_texts: list[Text] = field(default_factory=list)
    pads: list[Pad] = field(default_factory=list)

    @property
    def reference(self) -> str:
        return self.ref

    @reference.setter
    def reference(self, val: str) -> None:
        self.ref = val

    @property
    def x(self) -> float:
        return self.position_mm[0] if self.position_mm else 0.0

    @property
    def y(self) -> float:
        return self.position_mm[1] if self.position_mm else 0.0


Footprint = Component


@dataclass
class Board:
    nets: dict[str, Net] = field(default_factory=dict)
    tracks: list[Track] = field(default_factory=list)
    vias: list[Via] = field(default_factory=list)
    components: list[Component] = field(default_factory=list)
    edge_cuts: list[Line] = field(default_factory=list)
    texts: list[Text] = field(default_factory=list)
    copper_oz: float = 1.0
    layer_count: int = 2
    copper_layers: list[str] = field(default_factory=list)
    epsilon_r: float = 4.4
    has_ground_plane: bool = False
    fab: str | None = None
    defaults_used: list[str] = field(default_factory=list)

    @property
    def footprints(self) -> list[Component]:
        return self.components

    @footprints.setter
    def footprints(self, val: list[Component]) -> None:
        self.components = val

    def tracks_of_net(self, net_name: str) -> list[Track]:
        return [t for t in self.tracks if t.net_name == net_name]

    def vias_of_net(self, net_name: str) -> list[Via]:
        return [v for v in self.vias if v.net_name == net_name]
