"""Deterministic Schematic Wire-Graph and Label Resolver for KiCad .kicad_sch.

Resolves electrical connectivity and pin-to-net mappings from:
- (wire (pts (xy x1 y1) (xy x2 y2)))
- (junction (at x y))
- (label "NAME" (at x y rot))
- (global_label "NAME" (at x y rot))
- (hierarchical_label "NAME" (at x y rot))
- Power symbols (e.g., power:GND, power:+3.3V)
- Symbol pins in world coordinates accounting for symbol position and rotation
"""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any, Sequence

from src.kicad.sexpr import (
    SExprNode,
    atoms,
    child,
    children,
    numeric,
    parse_sexpression,
    scalar,
    tag,
)
from src.models.ir import (
    Circuit,
    NetMember,
    Observation,
    Pin,
    Provenance,
    Schematic,
    SchematicNet,
    Symbol,
)
from src.models.maturity import MaturityState


class PointMap:
    """Canonical spatial quantization and point-snapping."""

    def __init__(self, tol: float = 0.08) -> None:
        self.tol = tol
        self.points: list[tuple[float, float]] = []

    def get_canonical(self, x: float | int, y: float | int) -> tuple[float, float]:
        rx = round(float(x), 2)
        ry = round(float(y), 2)
        for px, py in self.points:
            if math.hypot(rx - px, ry - py) <= self.tol:
                return (px, py)
        canonical = (rx, ry)
        self.points.append(canonical)
        return canonical


class DisjointSet:
    """Disjoint-set (Union-Find) with path compression and rank optimization."""

    def __init__(self) -> None:
        self.parent: dict[Any, Any] = {}
        self.rank: dict[Any, int] = {}

    def find(self, x: Any) -> Any:
        if x not in self.parent:
            self.parent[x] = x
            self.rank[x] = 0
            return x
        if self.parent[x] != x:
            self.parent[x] = self.find(self.parent[x])
        return self.parent[x]

    def union(self, x: Any, y: Any) -> None:
        root_x = self.find(x)
        root_y = self.find(y)
        if root_x != root_y:
            rx = self.rank.get(root_x, 0)
            ry = self.rank.get(root_y, 0)
            if rx < ry:
                self.parent[root_x] = root_y
            elif rx > ry:
                self.parent[root_y] = root_x
            else:
                self.parent[root_y] = root_x
                self.rank[root_x] = rx + 1


def point_on_segment(
    px: float,
    py: float,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    tol: float = 0.08,
) -> bool:
    """Check if point (px, py) lies within tol distance of line segment (x1,y1)-(x2,y2)."""
    if not (
        min(x1, x2) - tol <= px <= max(x1, x2) + tol
        and min(y1, y2) - tol <= py <= max(y1, y2) + tol
    ):
        return False
    dx = x2 - x1
    dy = y2 - y1
    l2 = dx * dx + dy * dy
    if l2 < 1e-9:
        return math.hypot(px - x1, py - y1) <= tol
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / l2))
    proj_x = x1 + t * dx
    proj_y = y1 + t * dy
    return math.hypot(px - proj_x, py - proj_y) <= tol


def transform_pin_coord(
    sx: float, sy: float, srot: float, px: float, py: float
) -> tuple[float, float]:
    """Calculate world coordinates for a symbol pin.
    
    sx, sy: Symbol position in schematic
    srot: Symbol rotation in degrees
    px, py: Relative pin offset in symbol definition
    
    KiCad symbol local coordinates have +Y pointing UP while schematic sheet has +Y pointing DOWN.
    """
    rad = math.radians(srot % 360)
    cos_a = round(math.cos(rad), 6)
    sin_a = round(math.sin(rad), 6)
    wx = sx + px * cos_a - py * sin_a
    wy = sy - (px * sin_a + py * cos_a)
    return (wx, wy)


def resolve_schematic_nets(
    schematic_or_sexpr: SExprNode | Circuit | Schematic | str | Path,
    symbols: list[Symbol] | None = None,
    source_id: str = "schematic",
) -> tuple[list[SchematicNet], bool]:
    """Build union-find connectivity graph from schematic wires, junctions, labels, and pins.
    
    Populates resolved pin net names on all symbols and returns (schematic_nets, is_resolved).
    If no wires, labels, or junctions are present, returns ([], False).
    """
    # 1. Normalize input to root SExprNode and symbols
    root: SExprNode
    if isinstance(schematic_or_sexpr, (str, Path)):
        p = Path(schematic_or_sexpr)
        if p.exists() and p.is_file():
            text = p.read_text(encoding="utf-8")
            source_id = p.name
        else:
            text = str(schematic_or_sexpr)
        root = parse_sexpression(text)
    elif isinstance(schematic_or_sexpr, Circuit):
        if not schematic_or_sexpr.schematic:
            return ([], False)
        # Circuit input: resolve against circuit's schematic symbols
        symbols = schematic_or_sexpr.schematic.symbols
        if schematic_or_sexpr.sources:
            source_id = schematic_or_sexpr.sources[0].path or "schematic"
        # We need the AST root: check if circuit has it or read from source path
        if schematic_or_sexpr.sources and schematic_or_sexpr.sources[0].path:
            text = Path(schematic_or_sexpr.sources[0].path).read_text(encoding="utf-8")
            root = parse_sexpression(text)
        else:
            return ([], False)
    elif isinstance(schematic_or_sexpr, Schematic):
        symbols = schematic_or_sexpr.symbols
        return ([], False)
    else:
        root = schematic_or_sexpr

    wires = children(root, "wire")
    junctions = children(root, "junction")
    labels = (
        children(root, "label")
        + children(root, "global_label")
        + children(root, "hierarchical_label")
    )

    if not wires:
        return ([], False)

    pm = PointMap(tol=0.08)
    uf = DisjointSet()
    segments: list[tuple[tuple[float, float], tuple[float, float]]] = []

    # 2. Add wires
    for w in wires:
        pts = child(w, "pts")
        if pts:
            xy_nodes = children(pts, "xy")
            if len(xy_nodes) >= 2:
                a = atoms(xy_nodes[0])
                b = atoms(xy_nodes[1])
                x1, y1 = numeric(a[0]), numeric(a[1])
                x2, y2 = numeric(b[0]), numeric(b[1])
                if x1 is not None and y1 is not None and x2 is not None and y2 is not None:
                    p1 = pm.get_canonical(x1, y1)
                    p2 = pm.get_canonical(x2, y2)
                    uf.union(p1, p2)
                    segments.append((p1, p2))

    # 3. Add junctions
    for j in junctions:
        at_c = child(j, "at")
        if at_c:
            vals = atoms(at_c)
            if len(vals) >= 2:
                jx, jy = numeric(vals[0]), numeric(vals[1])
                if jx is not None and jy is not None:
                    jp = pm.get_canonical(jx, jy)
                    for p1, p2 in segments:
                        if point_on_segment(jp[0], jp[1], p1[0], p1[1], p2[0], p2[1]):
                            uf.union(jp, p1)

    # 4. Check coincident/T-junction wire intersections
    for p in list(pm.points):
        for p1, p2 in segments:
            if p != p1 and p != p2 and point_on_segment(p[0], p[1], p1[0], p1[1], p2[0], p2[1]):
                uf.union(p, p1)

    # 5. Add labels
    net_labels: dict[tuple[float, float], str] = {}
    for lbl in labels:
        name = atoms(lbl)[0] if atoms(lbl) else None
        at_node = child(lbl, "at")
        if name and at_node:
            vals = atoms(at_node)
            if len(vals) >= 2:
                lx, ly = numeric(vals[0]), numeric(vals[1])
                if lx is not None and ly is not None:
                    lp = pm.get_canonical(lx, ly)
                    for p1, p2 in segments:
                        if point_on_segment(lp[0], lp[1], p1[0], p1[1], p2[0], p2[1]):
                            uf.union(lp, p1)
                    net_labels[lp] = name

    # 6. Locate symbols, lib definitions, and pin world coordinates
    lib_symbols_child = child(root, "lib_symbols")
    lib_symbols = children(lib_symbols_child, "symbol") if lib_symbols_child else []

    symbol_lookup = {}
    if symbols:
        for s in symbols:
            ref_val = s.reference.value if s.reference else None
            if ref_val:
                symbol_lookup[ref_val] = s

    pin_to_point: dict[tuple[str, str], tuple[float, float]] = {}
    pin_obj_lookup: dict[tuple[str, str], Pin] = {}

    for sym_node in children(root, "symbol"):
        ref_props = [
            p
            for p in children(sym_node, "property")
            if atoms(p) and atoms(p)[0] == "Reference"
        ]
        ref = atoms(ref_props[0])[1] if ref_props and len(atoms(ref_props[0])) > 1 else None
        if not ref:
            continue

        lib_id_c = child(sym_node, "lib_id")
        lib_id = atoms(lib_id_c)[0] if lib_id_c and atoms(lib_id_c) else None
        at_c = child(sym_node, "at")
        sx = numeric(atoms(at_c)[0]) if at_c else 0.0
        sy = numeric(atoms(at_c)[1]) if at_c else 0.0
        srot = numeric(atoms(at_c)[2]) if at_c and len(atoms(at_c)) > 2 else 0.0
        unit_c = child(sym_node, "unit")
        unit = int(numeric(atoms(unit_c)[0])) if unit_c else 1

        lib_def = next(
            (l for l in lib_symbols if atoms(l) and atoms(l)[0] == lib_id), None
        )
        if not lib_def:
            continue

        # Check if power symbol
        is_power = (
            (lib_id and lib_id.startswith("power:"))
            or child(lib_def, "power") is not None
            or any(atoms(p)[0] == "power_symbol" for p in children(lib_def, "property"))
        )
        val_props = [
            p
            for p in children(sym_node, "property")
            if atoms(p) and atoms(p)[0] == "Value"
        ]
        val_name = (
            atoms(val_props[0])[1]
            if val_props and len(atoms(val_props[0])) > 1
            else None
        )

        sym_obj = symbol_lookup.get(ref)

        for part in children(lib_def, "symbol"):
            m = re.search(r"_(\d+)_(\d+)$", atoms(part)[0] if atoms(part) else "")
            if m and int(m.group(1)) in (0, unit):
                for pin_node in children(part, "pin"):
                    p_at = child(pin_node, "at")
                    num_c = child(pin_node, "number")
                    p_num = atoms(num_c)[0] if num_c and atoms(num_c) else None
                    if p_at and p_num:
                        px = numeric(atoms(p_at)[0]) or 0.0
                        py = numeric(atoms(p_at)[1]) or 0.0
                        wx, wy = transform_pin_coord(sx or 0.0, sy or 0.0, srot or 0.0, px, py)
                        pin_pt = pm.get_canonical(wx, wy)

                        for p1, p2 in segments:
                            if point_on_segment(pin_pt[0], pin_pt[1], p1[0], p1[1], p2[0], p2[1]):
                                uf.union(pin_pt, p1)

                        if is_power and val_name and val_name != "PWR_FLAG":
                            net_labels[pin_pt] = val_name

                        pin_to_point[(ref, p_num)] = pin_pt

                        if sym_obj:
                            p_match = next(
                                (
                                    p
                                    for p in sym_obj.pins
                                    if p.number and p.number.value == p_num
                                ),
                                None,
                            )
                            if p_match:
                                pin_obj_lookup[(ref, p_num)] = p_match

    # 7. Map component disjoint sets to resolved net names
    component_nets: dict[Any, str] = {}
    for pt, name in net_labels.items():
        root_pt = uf.find(pt)
        component_nets[root_pt] = name

    # Collect no_connect points so unconnected pins are not assigned fake nets
    nc_points = set()
    for nc in children(root, "no_connect"):
        at_c = child(nc, "at")
        if at_c:
            at_atoms = atoms(at_c)
            if len(at_atoms) >= 2:
                nx = numeric(at_atoms[0])
                ny = numeric(at_atoms[1])
                if nx is not None and ny is not None:
                    nc_points.add(pm.get_canonical(nx, ny))
    nc_roots = {uf.find(p) for p in nc_points}

    # If unlabeled nets have pins, assign deterministic Net-(Ref-PadNum) names
    for (ref, p_num), pt in sorted(pin_to_point.items()):
        root_pt = uf.find(pt)
        if pt in nc_points or root_pt in nc_roots:
            continue
        if root_pt not in component_nets:
            component_nets[root_pt] = f"Net-({ref}-Pad{p_num})"

    # 8. Populate pin.net observations
    net_members: dict[str, list[NetMember]] = {}
    for (ref, p_num), pt in pin_to_point.items():
        root_pt = uf.find(pt)
        resolved_name = component_nets.get(root_pt)
        is_nc = (pt in nc_points or root_pt in nc_roots)
        pin_obj = pin_obj_lookup.get((ref, p_num))
        if pin_obj:
            prov = pin_obj.provenance or [
                Provenance(source_id=source_id, start=0, end=0)
            ]
            if is_nc:
                pin_obj.net = Observation(
                    value="",
                    provenance=prov,
                    state=MaturityState.VERIFIED,
                )
            elif resolved_name:
                pin_obj.net = Observation(
                    value=resolved_name,
                    provenance=prov,
                    state=MaturityState.VERIFIED,
                )
                net_members.setdefault(resolved_name, []).append(
                    NetMember(
                        reference=Observation(value=ref, provenance=prov, state=MaturityState.VERIFIED),
                        pin=Observation(value=p_num, provenance=prov, state=MaturityState.VERIFIED),
                        provenance=prov,
                    )
                )

    # 9. Build SchematicNet list
    schematic_nets: list[SchematicNet] = []
    for net_name, members in net_members.items():
        prov = [Provenance(source_id=source_id, start=0, end=0)]
        schematic_nets.append(
            SchematicNet(
                id=f"{source_id}#{net_name}",
                provenance=prov,
                name=Observation(
                    value=net_name,
                    provenance=prov,
                    state=MaturityState.VERIFIED,
                ),
                members=members,
            )
        )

    is_resolved = bool(wires or net_labels)
    return (schematic_nets, is_resolved)
