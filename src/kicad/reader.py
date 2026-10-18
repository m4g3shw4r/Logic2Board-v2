"""KiCad file reader and parser mapping native EDA files to Pydantic IR models.

Supports:
- kicad_pcb (KiCad 6, 7, 8, 9, 10 format revisions)
- kicad_sch (KiCad 6, 7, 8, 9, 10 format revisions)
- export / .net (KiCad netlist exports)
"""

from __future__ import annotations

import hashlib
import math
import re
from pathlib import Path
from typing import Any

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
    Board,
    BoardNet,
    Circuit,
    Finding,
    Footprint,
    Layer,
    NetMember,
    Observation,
    Outline,
    Pad,
    Pin,
    Point,
    Provenance,
    RawConstruct,
    Schematic,
    SchematicNet,
    Sheet,
    SilkscreenText,
    Source,
    Symbol,
    Track,
    Units,
    Unsupported,
    Via,
    Zone,
)
from src.models.maturity import MaturityState

SUPPORTED_FORMATS: dict[str, dict[str, int | None]] = {
    "kicad_pcb": {
        "20211014": 6,
        "20221018": 7,
        "20240108": 8,
        "20241229": 9,
        "20260206": 10,
    },
    "kicad_sch": {
        "20211123": 6,
        "20230121": 7,
        "20231120": 8,
        "20250114": 9,
        "20260306": 10,
    },
    "export": {
        "D": None,
        "E": None,
    },
}


def read_native(
    text: str,
    source_id: str = "input",
    bytes_data: bytes | None = None,
) -> Circuit:
    """Read native KiCad S-expression string and map directly to Pydantic Circuit IR.

    Args:
        text: S-expression source text.
        source_id: Unique source identifier.
        bytes_data: Optional raw bytes of source text for hashing.

    Returns:
        Circuit Pydantic model populated with schematic/board and findings.
    """
    if bytes_data is None:
        bytes_data = text.encode("utf-8")

    root = parse_sexpression(text)
    format_name = tag(root) or "unknown"
    version_matches = children(root, "version")
    if len(version_matches) != 1:
        raise SyntaxError("Exactly one format version is required")

    version = scalar(root, "version")

    adapter_info = None
    if format_name in SUPPORTED_FORMATS and version in SUPPORTED_FORMATS[format_name]:
        generation = SUPPORTED_FORMATS[format_name][version]
        net_encoding = (
            "name"
            if format_name == "kicad_pcb" and version == "20260206"
            else "code-and-name"
        )
        adapter_info = {
            "id": f"kicad-{format_name}-{version}-read-v1",
            "format": format_name,
            "formatVersion": version,
            "formatGeneration": generation,
            "status": "provisional",
            "capabilities": {"read": True, "write": False, "nativeCheck": False},
            "coverage": "Synthetic subset tests; no full-format or round-trip claim",
            "netEncoding": net_encoding,
        }

    source = Source(
        id=source_id,
        sha256=hashlib.sha256(bytes_data).hexdigest(),
        format=format_name,
        format_version=version,
        adapter=adapter_info,
        generator=scalar(root, "generator"),
        generator_version=scalar(root, "generator_version"),
        native_tool_version=None,
        validation_path="read-only-file-parser",
    )

    findings: list[Finding] = []
    unknown: list[Unsupported] = []

    def prov(node: SExprNode) -> list[Provenance]:
        return [Provenance(source_id=source_id, start=node.start, end=node.end)]

    def obs(val: Any, node: SExprNode = root, state: MaturityState = MaturityState.VERIFIED) -> Observation[Any]:
        return Observation(value=val, state=state, provenance=prov(node))

    def issue(code: str, state: MaturityState | str, message: str, action: str = "", node: SExprNode = root) -> None:
        st = MaturityState(state) if isinstance(state, str) else state
        sev = "error" if st in (MaturityState.BLOCKED, MaturityState.CONFLICTING) else "warning"
        findings.append(
            Finding(
                code=code,
                state=st,
                severity=sev,
                message=message,
                action=action,
                entities=[],
                provenance=prov(node),
            )
        )

    if not adapter_info:
        issue(
            "unsupported_format",
            MaturityState.BLOCKED,
            f"Unsupported {format_name} format revision {version}",
            "Use a documented adapter or an explicitly exported supported native format.",
            root,
        )
        return Circuit(
            ir_version="1.0.0",
            units=Units(length="mm", angle="deg"),
            sources=[source],
            schematic=None,
            board=None,
            findings=findings,
        )

    def raw_construct(node: SExprNode) -> RawConstruct:
        return RawConstruct(
            token=tag(node) or "",
            text=text[node.start : node.end],
            provenance=prov(node),
        )

    def retain(node: SExprNode, reason: str = "Construct retained but not interpreted") -> None:
        raw_c = raw_construct(node)
        unknown.append(
            Unsupported(
                token=raw_c.token,
                text=raw_c.text,
                provenance=raw_c.provenance,
                state="unknown",
                reason=reason,
            )
        )
        issue(
            "unsupported_construct",
            MaturityState.UNKNOWN,
            f"{tag(node)}: {reason}",
            "Inspect the source with KiCad; add fixture-backed adapter support before relying on this data.",
            node,
        )

    def check_known(node: SExprNode, supported_tokens: str) -> None:
        known = set(supported_tokens.split())
        for entry in children(node):
            if tag(entry) not in known:
                retain(entry)

    def get_child(node: SExprNode, name: str) -> SExprNode | None:
        matches = children(node, name)
        if len(matches) > 1:
            issue("duplicate_field", MaturityState.BLOCKED, f"Repeated singleton field {name}", "Repair ambiguous source field in KiCad.", node)
        return matches[0] if matches else None

    def str_obs(node: SExprNode, name: str) -> Observation[str]:
        target = get_child(node, name)
        atom_list = atoms(target) if target else []
        val = atom_list[0] if atom_list else None
        return obs(val, target or node)

    def num_obs(node: SExprNode, name: str) -> Observation[float]:
        target = get_child(node, name)
        val = numeric(atoms(target)[0]) if target and atoms(target) else None
        if target and val is None:
            issue("invalid_number", MaturityState.BLOCKED, f"Invalid numeric {name}", "Repair numeric field in KiCad.", target)
        return obs(val, target or node)

    def xy_obs(node: SExprNode, name: str = "at", angle: bool = False) -> Observation[Point]:
        target = get_child(node, name)
        if not target:
            return obs(None, node, MaturityState.UNKNOWN)
        vals = atoms(target)
        x = numeric(vals[0]) if len(vals) > 0 else None
        y = numeric(vals[1]) if len(vals) > 1 else None
        rot = numeric(vals[2]) if angle and len(vals) > 2 else None
        if x is None or y is None or (angle and len(vals) > 2 and rot is None):
            issue("invalid_coordinate", MaturityState.BLOCKED, f"Invalid {name} coordinate", "Repair coordinate in KiCad.", target)
            return obs(None, target, MaturityState.BLOCKED)
        return obs(Point(x=x, y=y, rotation=rot), target)

    def entity_id(node: SExprNode, kind: str) -> str:
        ident = scalar(node, "uuid") or scalar(node, "tstamp") or f"{kind}@{node.start}"
        return f"{source_id}#{ident}"

    def property_obs(node: SExprNode, prop_name: str) -> Observation[str]:
        entries = [p for p in children(node, "property") if atoms(p) and atoms(p)[0] == prop_name]
        if len(entries) > 1:
            issue("duplicate_property", MaturityState.BLOCKED, f"Repeated {prop_name} property", "Resolve duplicate properties in KiCad.", node)
            return obs(None, node, MaturityState.CONFLICTING)
        if entries and len(atoms(entries[0])) > 1:
            return obs(atoms(entries[0])[1], entries[0])
        return obs(None, node, MaturityState.UNKNOWN)

    # =========================================================================
    # 1. kicad_pcb
    # =========================================================================
    if format_name == "kicad_pcb":
        net_nodes = children(root, "net")
        board_nets: list[BoardNet] = []
        for n_node in net_nodes:
            n_vals = atoms(n_node)
            is_name_mode = adapter_info.get("netEncoding") == "name"
            n_name = n_vals[0] if is_name_mode and len(n_vals) > 0 else (n_vals[1] if len(n_vals) > 1 else None)
            n_code = None if is_name_mode else (n_vals[0] if len(n_vals) > 0 else None)
            if n_name is None or (not is_name_mode and numeric(n_vals[0]) is None):
                issue("invalid_net", MaturityState.BLOCKED, "Malformed net declaration", "Repair net declaration in KiCad.", n_node)
            board_nets.append(
                BoardNet(
                    id=entity_id(n_node, "net"),
                    provenance=prov(n_node),
                    code=obs(n_code, n_node),
                    name=obs(n_name, n_node),
                )
            )

        def resolve_net_ref(node: SExprNode) -> Observation[str]:
            target = get_child(node, "net")
            if not target:
                return obs(None, node, MaturityState.UNKNOWN)
            vals = atoms(target)
            if adapter_info.get("netEncoding") == "name":
                if len(vals) != 1:
                    issue("invalid_net", MaturityState.BLOCKED, "Name-based net requires exactly one name", "Repair net assignment.", target)
                    return obs(None, target, MaturityState.BLOCKED)
                name_val = vals[0]
                if name_val and not any(bn.name.value == name_val for bn in board_nets):
                    board_nets.append(
                        BoardNet(
                            id=entity_id(target, "net"),
                            provenance=prov(target),
                            code=obs(None, target),
                            name=obs(name_val, target),
                        )
                    )
                return obs(name_val, target)

            matches = [bn for bn in board_nets if bn.code.value == vals[0]]
            if len(matches) > 1 or (len(matches) == 1 and len(vals) > 1 and vals[1] != matches[0].name.value):
                issue("conflicting_net", MaturityState.CONFLICTING, "Net code and name disagree or code is duplicated", "Resolve net declaration in KiCad.", target)
                return obs(None, target, MaturityState.CONFLICTING)
            if vals[0] == "0" and (len(vals) < 2 or not vals[1]):
                return obs("", target)
            if not matches:
                issue("undefined_net", MaturityState.UNKNOWN, f"Net code {vals[0]} has no board declaration", "Restore net declaration in KiCad.", target)
                return obs(None, target, MaturityState.UNKNOWN)
            return obs(matches[0].name.value, target)

        graphic_fields = {"start", "end", "mid", "center", "layer", "stroke", "fill", "uuid", "tstamp", "width", "locked"}

        def parse_outline_graphic(node: SExprNode) -> Outline:
            k = (tag(node) or "").replace("gr_", "")
            is_geom_supported = all(tag(n) in graphic_fields for n in children(node))
            return Outline(
                id=entity_id(node, "graphic"),
                provenance=prov(node),
                layer=str_obs(node, "layer"),
                start=xy_obs(node, "start"),
                end=xy_obs(node, "end"),
                mid=xy_obs(node, "mid"),
                center=xy_obs(node, "center"),
                kind=k,
                raw=raw_construct(node),
                geometry_supported=is_geom_supported,
            )

        footprints: list[Footprint] = []
        for fp_node in children(root, "footprint"):
            def fp_field(name: str, legacy: str) -> Observation[str]:
                modern = property_obs(fp_node, name)
                old_list = [entry for entry in children(fp_node, "fp_text") if atoms(entry) and atoms(entry)[0] == legacy]
                if len(old_list) > 1 or (modern.value is not None and old_list and len(atoms(old_list[0])) > 1 and atoms(old_list[0])[1] != modern.value):
                    issue("conflicting_property", MaturityState.CONFLICTING, f"{name} fields disagree", "Resolve footprint fields in KiCad.", fp_node)
                    return obs(None, fp_node, MaturityState.CONFLICTING)
                if modern.value is not None:
                    return modern
                if old_list and len(atoms(old_list[0])) > 1:
                    return obs(atoms(old_list[0])[1], old_list[0])
                return obs(None, fp_node, MaturityState.UNKNOWN)

            pads: list[Pad] = []
            for pad_node in children(fp_node, "pad"):
                p_atoms = atoms(pad_node)
                p_num = p_atoms[0] if len(p_atoms) > 0 else None
                p_type = p_atoms[1] if len(p_atoms) > 1 else None
                p_shape = p_atoms[2] if len(p_atoms) > 2 else None
                pad_layers_child = child(pad_node, "layers")
                pad_layers = atoms(pad_layers_child) if pad_layers_child else []

                pad_pos = xy_obs(pad_node, "at", angle=True)
                pad_rot = float(pad_pos.value.rotation or 0.0) if pad_pos.value and pad_pos.value.rotation is not None else 0.0

                pads.append(
                    Pad(
                        id=entity_id(pad_node, "pad"),
                        provenance=prov(pad_node),
                        number=obs(p_num, pad_node),
                        type=obs(p_type, pad_node),
                        shape=obs(p_shape, pad_node),
                        net=resolve_net_ref(pad_node),
                        pin_function=str_obs(pad_node, "pinfunction"),
                        pin_type=str_obs(pad_node, "pintype"),
                        position=pad_pos,
                        size=xy_obs(pad_node, "size"),
                        layers=obs(pad_layers, pad_layers_child or pad_node),
                        rotation=pad_rot,
                    )
                )

            fp_atoms = atoms(fp_node)
            lib_id_val = fp_atoms[0] if fp_atoms else None
            pos_obs = xy_obs(fp_node, "at", angle=True)
            placement_val = "position_recorded" if pos_obs.value is not None else "unplaced"

            attr_child = child(fp_node, "attr")
            attrs = atoms(attr_child) if attr_child else []

            fp_texts: list[SilkscreenText] = []
            fp_x = float(pos_obs.value.x) if pos_obs.value and pos_obs.value.x is not None else 0.0
            fp_y = float(pos_obs.value.y) if pos_obs.value and pos_obs.value.y is not None else 0.0
            fp_rot = float(pos_obs.value.rotation or 0.0) if pos_obs.value and pos_obs.value.rotation is not None else 0.0
            fp_rad = math.radians(fp_rot)

            for txt_node in children(fp_node, "fp_text"):
                layer = scalar(txt_node, "layer") or ""
                if "silks" not in layer.lower():
                    continue
                at_node = child(txt_node, "at")
                at_vals = atoms(at_node) if at_node else []
                lx = float(at_vals[0]) if len(at_vals) >= 1 else 0.0
                ly = float(at_vals[1]) if len(at_vals) >= 2 else 0.0
                wx = fp_x + (lx * math.cos(fp_rad) - ly * math.sin(fp_rad))
                wy = fp_y + (lx * math.sin(fp_rad) + ly * math.cos(fp_rad))
                fx = child(txt_node, "effects")
                fnt = child(fx, "font") if fx else None
                sz = child(fnt, "size") if fnt else None
                th = scalar(fnt, "thickness") if fnt else None
                sz_vals = atoms(sz) if sz else []
                h = float(sz_vals[0]) if len(sz_vals) >= 1 else 1.0
                w = float(sz_vals[1]) if len(sz_vals) >= 2 else h
                st = float(th) if th is not None else 0.15
                t_atoms = atoms(txt_node)
                txt_str = t_atoms[1] if len(t_atoms) > 1 else (t_atoms[0] if t_atoms else "")
                fp_texts.append(
                    SilkscreenText(
                        text=str(txt_str),
                        layer=str(layer),
                        x=wx,
                        y=wy,
                        width_mm=w,
                        height_mm=h,
                        stroke_width_mm=st,
                    )
                )

            footprints.append(
                Footprint(
                    id=entity_id(fp_node, "footprint"),
                    provenance=prov(fp_node),
                    reference=fp_field("Reference", "reference"),
                    value=fp_field("Value", "value"),
                    library_id=obs(lib_id_val, fp_node),
                    layer=str_obs(fp_node, "layer"),
                    schematic_path=str_obs(fp_node, "path"),
                    position=pos_obs,
                    placement=obs(placement_val, fp_node),
                    attributes=obs(attrs, attr_child or fp_node),
                    pads=pads,
                    silkscreen_texts=fp_texts,
                )
            )

        tracks: list[Track] = []
        for seg_node in children(root, "segment"):
            tracks.append(
                Track(
                    id=entity_id(seg_node, "track"),
                    provenance=prov(seg_node),
                    layer=str_obs(seg_node, "layer"),
                    net=resolve_net_ref(seg_node),
                    width=num_obs(seg_node, "width"),
                    start=xy_obs(seg_node, "start"),
                    end=xy_obs(seg_node, "end"),
                    kind="segment",
                )
            )
        for arc_node in children(root, "arc"):
            tracks.append(
                Track(
                    id=entity_id(arc_node, "track"),
                    provenance=prov(arc_node),
                    layer=str_obs(arc_node, "layer"),
                    net=resolve_net_ref(arc_node),
                    width=num_obs(arc_node, "width"),
                    start=xy_obs(arc_node, "start"),
                    end=xy_obs(arc_node, "end"),
                    mid=xy_obs(arc_node, "mid"),
                    kind="arc",
                )
            )

        vias: list[Via] = []
        for via_node in children(root, "via"):
            layers_c = child(via_node, "layers")
            via_layers = atoms(layers_c) if layers_c else []
            vias.append(
                Via(
                    id=entity_id(via_node, "via"),
                    provenance=prov(via_node),
                    net=resolve_net_ref(via_node),
                    size=num_obs(via_node, "size"),
                    drill=num_obs(via_node, "drill"),
                    position=xy_obs(via_node, "at"),
                    layers=obs(via_layers, layers_c or via_node),
                )
            )

        zones: list[Zone] = []
        for zone_node in children(root, "zone"):
            z_layers_c = child(zone_node, "layers")
            z_layers = atoms(z_layers_c) if z_layers_c else []
            keepout_c = child(zone_node, "keepout")
            zones.append(
                Zone(
                    id=entity_id(zone_node, "zone"),
                    provenance=prov(zone_node),
                    net=resolve_net_ref(zone_node),
                    layers=obs(z_layers, z_layers_c or zone_node),
                    keepout=obs(keepout_c is not None, zone_node),
                )
            )

        outline_nodes = [
            n for n in children(root)
            if (tag(n) or "").startswith("gr_")
            or (child(n, "layer") and scalar(n, "layer") == "Edge.Cuts")
        ]
        outlines = [parse_outline_graphic(n) for n in outline_nodes]

        setup_node = get_child(root, "setup")
        if setup_node:
            for n in children(setup_node):
                retain(n, "Rule setting retained; effective rules are not evaluated")

        layer_node = get_child(root, "layers")
        layers: list[Layer] = []
        copper_layers: list[str] = []
        if layer_node:
            for l_child in children(layer_node):
                l_atoms = atoms(l_child)
                l_name = l_atoms[0] if len(l_atoms) > 0 else None
                l_type = l_atoms[1] if len(l_atoms) > 1 else None
                if l_name and str(l_name).endswith(".Cu"):
                    copper_layers.append(str(l_name))
                layers.append(
                    Layer(
                        id=entity_id(l_child, "layer"),
                        provenance=prov(l_child),
                        ordinal=obs(numeric(tag(l_child)), l_child),
                        name=obs(l_name, l_child),
                        type=obs(l_type, l_child),
                    )
                )
        else:
            issue("missing_layers", MaturityState.BLOCKED, "Board has no layer table", "Restore the board layer table in KiCad.")

        # Aggregate silkscreen texts from footprints and board-level gr_text
        board_silkscreen_texts: list[SilkscreenText] = []
        for fp in footprints:
            board_silkscreen_texts.extend(fp.silkscreen_texts)

        for gr_node in children(root, "gr_text"):
            layer = scalar(gr_node, "layer") or ""
            if "silks" not in layer.lower():
                continue
            at_node = child(gr_node, "at")
            at_vals = atoms(at_node) if at_node else []
            pos_x = float(at_vals[0]) if len(at_vals) >= 1 else 0.0
            pos_y = float(at_vals[1]) if len(at_vals) >= 2 else 0.0
            fx = child(gr_node, "effects")
            fnt = child(fx, "font") if fx else None
            sz = child(fnt, "size") if fnt else None
            th = scalar(fnt, "thickness") if fnt else None
            sz_vals = atoms(sz) if sz else []
            h = float(sz_vals[0]) if len(sz_vals) >= 1 else 1.0
            w = float(sz_vals[1]) if len(sz_vals) >= 2 else h
            st = float(th) if th is not None else 0.15
            txt_str = atoms(gr_node)[0] if atoms(gr_node) else ""
            board_silkscreen_texts.append(
                SilkscreenText(
                    text=str(txt_str),
                    layer=str(layer),
                    x=pos_x,
                    y=pos_y,
                    width_mm=w,
                    height_mm=h,
                    stroke_width_mm=st,
                )
            )

        general_node = child(root, "general")
        thickness_obs = num_obs(general_node, "thickness") if general_node else obs(1.6, root)

        board = Board(
            id=f"{source_id}#board",
            provenance=prov(root),
            thickness=thickness_obs,
            footprints=footprints,
            nets=board_nets,
            tracks=tracks,
            vias=vias,
            zones=zones,
            layers=layers,
            copper_layers=copper_layers,
            silkscreen_texts=board_silkscreen_texts,
            outline=outlines,
            outline_complete=not any(f.code == "footprint_outline_unsupported" for f in findings),
            rule_metadata=obs(raw_construct(setup_node) if setup_node else None, setup_node or root, MaturityState.PROVISIONAL if setup_node else MaturityState.UNKNOWN),
            unknown=unknown,
        )

        return Circuit(
            ir_version="1.0.0",
            units=Units(length="mm", angle="deg"),
            sources=[source],
            schematic=None,
            board=board,
            findings=findings,
        )

    # =========================================================================
    # 2. export (.net KiCad netlist)
    # =========================================================================
    if format_name == "export":
        components_node = child(root, "components")
        netlist_node = child(root, "nets")
        if not components_node or not netlist_node:
            issue("incomplete_netlist", MaturityState.BLOCKED, "Native netlist requires components and nets sections", "Export a complete KiCad netlist.")

        symbols: list[Symbol] = []
        for comp_node in children(components_node, "comp"):
            libsource = child(comp_node, "libsource")
            lib_id_val = f"{scalar(libsource, 'lib')}:{scalar(libsource, 'part')}" if libsource else None
            props = children(comp_node, "property")
            exclude_board = any(scalar(p, "name") == "exclude_from_board" for p in props)

            symbols.append(
                Symbol(
                    id=entity_id(comp_node, "symbol"),
                    provenance=prov(comp_node),
                    reference=str_obs(comp_node, "ref"),
                    value=str_obs(comp_node, "value"),
                    footprint=str_obs(comp_node, "footprint"),
                    library_id=obs(lib_id_val, comp_node),
                    unit=obs(None, comp_node, MaturityState.UNKNOWN),
                    on_board=obs(not exclude_board, comp_node),
                    pins=[],
                    pin_inventory=obs(None, comp_node, MaturityState.UNKNOWN),
                    instances=[],
                    rule_metadata=obs(raw_construct(comp_node), comp_node, MaturityState.PROVISIONAL),
                )
            )

        schematic_nets: list[SchematicNet] = []
        for net_node in children(netlist_node, "net"):
            members: list[NetMember] = []
            for member_node in children(net_node, "node"):
                members.append(
                    NetMember(
                        reference=str_obs(member_node, "ref"),
                        pin=str_obs(member_node, "pin"),
                        provenance=prov(member_node),
                    )
                )
            schematic_nets.append(
                SchematicNet(
                    id=entity_id(net_node, "net"),
                    provenance=prov(net_node),
                    name=str_obs(net_node, "name"),
                    members=members,
                )
            )

        # Wire pin inventories from libparts
        libparts_parent = child(root, "libparts")
        libparts = children(libparts_parent, "libpart")
        for sym in symbols:
            matching_parts = [
                lp for lp in libparts
                if f"{scalar(lp, 'lib')}:{scalar(lp, 'part')}" == sym.library_id.value
            ]
            if len(matching_parts) == 1 and child(matching_parts[0], "pins"):
                pins_child = child(matching_parts[0], "pins")
                sym.pins = [
                    Pin(
                        id=f"{sym.id}/{entity_id(p, 'pin')}",
                        provenance=prov(p),
                        number=str_obs(p, "num"),
                        name=str_obs(p, "name"),
                        electrical_type=str_obs(p, "type"),
                        net=obs(None, p, MaturityState.UNKNOWN),
                    )
                    for p in children(pins_child, "pin")
                ]
                sym.pin_inventory = obs(True, matching_parts[0])

            for net in schematic_nets:
                for member in net.members:
                    if member.reference.value == sym.reference.value:
                        pin_obj = next((p for p in sym.pins if p.number.value == member.pin.value), None)
                        if not pin_obj:
                            pin_obj = Pin(
                                id=f"{sym.id}/pin/{member.pin.value}",
                                provenance=member.provenance,
                                number=member.pin,
                                name=obs(None, root, MaturityState.UNKNOWN),
                                electrical_type=obs(None, root, MaturityState.UNKNOWN),
                                net=obs(None, root, MaturityState.UNKNOWN),
                            )
                            sym.pins.append(pin_obj)
                        if pin_obj.net.value is not None and pin_obj.net.value != net.name.value:
                            pin_obj.net = obs(None, root, MaturityState.CONFLICTING)
                            issue("multiple_pin_nets", MaturityState.CONFLICTING, f"Pin {sym.reference.value}.{pin_obj.number.value} occurs in multiple nets", "Export again after resolving connectivity.")
                        elif pin_obj.net.state != MaturityState.CONFLICTING:
                            pin_obj.net = net.name

        issue(
            "unbound_export",
            MaturityState.PROVISIONAL,
            "Netlist is authoritative only for its exported snapshot; freshness against an external schematic is unproven",
            "Re-export from the current schematic and bind source hashes before claiming live parity.",
        )

        schematic = Schematic(
            id=f"{source_id}#schematic",
            provenance=prov(root),
            symbols=symbols,
            nets=schematic_nets,
            connectivity=obs(True, netlist_node or root, MaturityState.PROVISIONAL),
            hierarchy=[],
            unknown=unknown,
        )

        return Circuit(
            ir_version="1.0.0",
            units=Units(length="mm", angle="deg"),
            sources=[source],
            schematic=schematic,
            board=None,
            findings=findings,
        )

    # =========================================================================
    # 3. kicad_sch
    # =========================================================================
    lib_symbols_child = child(root, "lib_symbols")
    lib_symbols = children(lib_symbols_child, "symbol") if lib_symbols_child else []

    symbols = []
    for sym_node in children(root, "symbol"):
        ref_obs = property_obs(sym_node, "Reference")
        ref_val = ref_obs.value if ref_obs else None
        lib_id_obs = str_obs(sym_node, "lib_id")
        if (ref_val and ref_val.startswith("#")) or (lib_id_obs and lib_id_obs.value == "power:PWR_FLAG"):
            continue

        unit_obs = num_obs(sym_node, "unit")
        definitions = [lib for lib in lib_symbols if atoms(lib) and atoms(lib)[0] == lib_id_obs.value]

        pins: list[Pin] = []
        pin_inventory_obs = obs(None, sym_node, MaturityState.UNKNOWN)

        if len(definitions) == 1 and unit_obs.value is not None and not child(definitions[0], "extends"):
            def_pins: list[SExprNode] = []
            for part in children(definitions[0], "symbol"):
                match = re.search(r"_(\d+)_(\d+)$", atoms(part)[0] if atoms(part) else "")
                style = numeric(scalar(sym_node, "convert")) or 1.0
                if match and int(match.group(1)) in (0, int(unit_obs.value)) and int(match.group(2)) in (0, int(style)):
                    def_pins.extend(children(part, "pin"))

            pins = [
                Pin(
                    id=f"{entity_id(sym_node, 'symbol')}/{entity_id(p, 'pin')}",
                    provenance=prov(p),
                    number=str_obs(p, "number"),
                    name=str_obs(p, "name"),
                    electrical_type=obs(atoms(p)[0] if atoms(p) else None, p),
                    net=obs(None, p, MaturityState.UNKNOWN),
                )
                for p in def_pins
            ]
            pin_inventory_obs = obs(True if def_pins else None, definitions[0])
        else:
            issue("unknown_pin_inventory", MaturityState.UNKNOWN, "Symbol pin inventory could not be resolved from an embedded definition", "Provide an embedded library definition or netlist export.", sym_node)

        instances: list[Any] = []
        instances_node = child(sym_node, "instances")
        if instances_node:
            for proj in children(instances_node, "project"):
                for p_path in children(proj, "path"):
                    instances.append({
                        "project": atoms(proj)[0] if atoms(proj) else None,
                        "path": atoms(p_path)[0] if atoms(p_path) else None,
                        "reference": str_obs(p_path, "reference"),
                        "unit": num_obs(p_path, "unit"),
                        "provenance": prov(p_path),
                    })

        on_board_raw = scalar(sym_node, "on_board")
        on_board_val = True if on_board_raw == "yes" else (False if on_board_raw == "no" else None)

        symbols.append(
            Symbol(
                id=entity_id(sym_node, "symbol"),
                provenance=prov(sym_node),
                reference=property_obs(sym_node, "Reference"),
                value=property_obs(sym_node, "Value"),
                footprint=property_obs(sym_node, "Footprint"),
                library_id=lib_id_obs,
                unit=unit_obs,
                on_board=obs(on_board_val, sym_node),
                position=xy_obs(sym_node, "at", angle=True),
                pins=pins,
                pin_inventory=pin_inventory_obs,
                instances=instances,
                rule_metadata=obs(raw_construct(sym_node), sym_node, MaturityState.PROVISIONAL),
            )
        )

    hierarchy = [
        Sheet(
            id=entity_id(s_node, "sheet"),
            provenance=prov(s_node),
            name=property_obs(s_node, "Sheetname"),
            file=property_obs(s_node, "Sheetfile"),
            raw=raw_construct(s_node),
        )
        for s_node in children(root, "sheet")
    ]
    if hierarchy:
        issue("hierarchy_unresolved", MaturityState.UNKNOWN, "Child sheets are recorded but not traversed", "Inspect a flattened native netlist exported from the root schematic.")

    issue("connectivity_unresolved", MaturityState.UNKNOWN, "Schematic wire, label, bus and power semantics require a native netlist export", "Inspect a KiCad s-expression .net export alongside the PCB for pin/net parity.")

    from src.kicad.schematic_resolver import resolve_schematic_nets
    resolved_nets, is_resolved = resolve_schematic_nets(root, symbols=symbols, source_id=source_id)

    schematic = Schematic(
        id=f"{source_id}#schematic",
        provenance=prov(root),
        symbols=symbols,
        nets=resolved_nets,
        connectivity=obs(True if is_resolved else None, root, MaturityState.VERIFIED if is_resolved else MaturityState.UNKNOWN),
        hierarchy=hierarchy,
        unknown=unknown,
    )

    return Circuit(
        ir_version="1.0.0",
        units=Units(length="mm", angle="deg"),
        sources=[source],
        schematic=schematic,
        board=None,
        findings=findings,
    )


def read_file(path: str | Path, source_id: str | None = None) -> Circuit:
    """Read a KiCad file from disk and parse into Circuit IR model."""
    file_path = Path(path)
    if source_id is None:
        source_id = file_path.name
    with open(file_path, "rb") as f:
        bytes_data = f.read()
    text = bytes_data.decode("utf-8")
    return read_native(text, source_id=source_id, bytes_data=bytes_data)
