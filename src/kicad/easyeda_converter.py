"""EasyEDA to KiCad converter.

Converts raw EasyEDA symbol and footprint JSON structures into KiCad 10
compatible `.kicad_sym` and `.kicad_mod` files using the project S-expression AST generator.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Sequence
from pydantic import BaseModel, Field

from src.kicad.sexpr import SExprNode, format_sexpr
from src.sourcing.types import EasyedaComponent

SCALE_FACTOR = 0.254  # 10 mil EasyEDA units to mm

# EasyEDA layer mapping to KiCad layers
LAYER_MAP: dict[str, str] = {
    "1": "F.Cu",
    "2": "B.Cu",
    "3": "F.SilkS",
    "4": "B.SilkS",
    "5": "F.Mask",
    "6": "B.Mask",
    "7": "*.Cu",
    "10": "F.Fab",
    "11": "F.Paste",
    "12": "B.Paste",
    "13": "Edge.Cuts",
    "99": "F.Fab",
    "100": "F.CrtYd",
    "101": "F.SilkS",
}

# Electrical pin type mapping
PIN_TYPE_MAP: dict[str, str] = {
    "0": "passive",
    "1": "input",
    "2": "output",
    "3": "bidirectional",
    "4": "power_in",
    "5": "power_out",
    "6": "open_collector",
    "7": "open_emitter",
    "8": "no_connect",
}


class EasyedaParseError(Exception):
    """Raised when EasyEDA JSON data is missing or malformed."""
    pass


class ConversionError(Exception):
    """Raised when conversion to KiCad S-expression fails."""
    pass


class ConversionResult(BaseModel):
    """Result of EasyEDA to KiCad symbol/footprint conversion."""
    symbol_path: Path | None = None
    footprint_path: Path | None = None
    warnings: list[str] = Field(default_factory=list)
    error: str | None = None


def _clean_name(name: str) -> str:
    """Sanitize name for KiCad symbol/footprint identifier."""
    cleaned = re.sub(r'[\/\\:;*?"<>| ]+', "_", name.strip())
    return cleaned or "Part"


def _atom(val: Any) -> SExprNode:
    return SExprNode(value=str(val))


def _list(*items: SExprNode | str | int | float) -> SExprNode:
    node_list: list[SExprNode] = []
    for it in items:
        if isinstance(it, SExprNode):
            node_list.append(it)
        else:
            node_list.append(_atom(it))
    return SExprNode(items=node_list)


def _validate_data_str(data: Any, context: str) -> dict[str, Any]:
    """Validate that input JSON has required dictionary and shape/head structure."""
    if not isinstance(data, dict) or not data:
        raise EasyedaParseError(f"Missing or empty {context} data")
    if "head" not in data or "shape" not in data:
        raise EasyedaParseError(f"{context} data missing required 'head' or 'shape' keys")
    if not isinstance(data["shape"], list):
        raise EasyedaParseError(f"{context} 'shape' must be a list")
    return data


def convert_symbol(
    easyeda: EasyedaComponent,
    output_path: Path,
    footprint_lib_id: str | None = None,
) -> ConversionResult:
    """Convert EasyedaComponent symbol JSON into a KiCad symbol library file (.kicad_sym).

    Args:
        easyeda: EasyedaComponent containing symbol_json
        output_path: Destination .kicad_sym file path
        footprint_lib_id: Optional KiCad footprint identifier (e.g. 'EasyEDA:C25804')

    Returns:
        ConversionResult with symbol_path, warnings, and error status.
    """
    warnings: list[str] = []
    try:
        sym_json = _validate_data_str(easyeda.symbol_json, "symbol_json")
    except EasyedaParseError as e:
        raise e
    except Exception as e:
        raise EasyedaParseError(f"Failed to parse symbol JSON: {e}") from e

    try:
        head = sym_json.get("head", {})
        c_para = head.get("c_para", {}) if isinstance(head.get("c_para"), dict) else {}

        raw_name = (
            c_para.get("name")
            or c_para.get("Manufacturer Part")
            or c_para.get("Supplier Part")
            or easyeda.lcsc_code
            or "Component"
        )
        sym_name = _clean_name(raw_name)
        ref_prefix = c_para.get("pre", "U?")
        val_name = c_para.get("Value") or raw_name
        description = c_para.get("Manufacturer", "") + " " + raw_name
        datasheet = c_para.get("link", "")
        supplier_part = c_para.get("Supplier Part", easyeda.lcsc_code)

        orig_x = float(head.get("x", 0.0))
        orig_y = float(head.get("y", 0.0))

        if footprint_lib_id is None:
            pkg_raw = c_para.get("package", "")
            footprint_lib_id = f"EasyEDA:{_clean_name(pkg_raw or sym_name)}" if pkg_raw else ""

        # Shapes and pins
        graphic_nodes: list[SExprNode] = []
        pin_nodes: list[SExprNode] = []

        for shape_raw in sym_json.get("shape", []):
            if not isinstance(shape_raw, str) or not shape_raw.strip():
                continue

            if shape_raw.startswith("P~"):
                # Pin definition
                pin_node = _parse_symbol_pin(shape_raw, orig_x, orig_y, warnings)
                if pin_node:
                    pin_nodes.append(pin_node)
            elif shape_raw.startswith("R~"):
                # Rectangle
                rect_node = _parse_symbol_rect(shape_raw, orig_x, orig_y, warnings)
                if rect_node:
                    graphic_nodes.append(rect_node)
            elif shape_raw.startswith("PL~"):
                # Polyline
                poly_node = _parse_symbol_polyline(shape_raw, orig_x, orig_y, warnings)
                if poly_node:
                    graphic_nodes.append(poly_node)
            elif shape_raw.startswith("C~") or shape_raw.startswith("E~"):
                # Circle / Ellipse
                circle_node = _parse_symbol_circle(shape_raw, orig_x, orig_y, warnings)
                if circle_node:
                    graphic_nodes.append(circle_node)

        # Build KiCad symbol AST
        # Unit 0 / Symbol graphical unit
        sub_unit_0 = _list(
            _atom("symbol"),
            _atom(f"{sym_name}_0_1"),
            *graphic_nodes,
        )
        # Unit 1 / Symbol pin unit
        sub_unit_1 = _list(
            _atom("symbol"),
            _atom(f"{sym_name}_1_1"),
            *pin_nodes,
        )

        sym_ast = _list(
            _atom("kicad_symbol_lib"),
            _list(_atom("version"), _atom("20231120")),
            _list(_atom("generator"), _atom("Logic2Board")),
            _list(_atom("generator_version"), _atom("2.0")),
            _list(
                _atom("symbol"),
                _atom(sym_name),
                _list(_atom("pin_numbers"), _list(_atom("hide"), _atom("no"))),
                _list(_atom("pin_names"), _list(_atom("offset"), _atom("1.016"))),
                _list(_atom("exclude_from_sim"), _atom("no")),
                _list(_atom("in_bom"), _atom("yes")),
                _list(_atom("on_board"), _atom("yes")),
                _list(
                    _atom("property"),
                    _atom("Reference"),
                    _atom(ref_prefix),
                    _list(_atom("at"), _atom("0"), _atom("2.54"), _atom("0")),
                    _list(_atom("effects"), _list(_atom("font"), _list(_atom("size"), _atom("1.27"), _atom("1.27")))),
                ),
                _list(
                    _atom("property"),
                    _atom("Value"),
                    _atom(val_name),
                    _list(_atom("at"), _atom("0"), _atom("-2.54"), _atom("0")),
                    _list(_atom("effects"), _list(_atom("font"), _list(_atom("size"), _atom("1.27"), _atom("1.27")))),
                ),
                _list(
                    _atom("property"),
                    _atom("Footprint"),
                    _atom(footprint_lib_id or ""),
                    _list(_atom("at"), _atom("0"), _atom("-5.08"), _atom("0")),
                    _list(
                        _atom("effects"),
                        _list(_atom("font"), _list(_atom("size"), _atom("1.27"), _atom("1.27"))),
                        _list(_atom("hide"), _atom("yes")),
                    ),
                ),
                _list(
                    _atom("property"),
                    _atom("Datasheet"),
                    _atom(datasheet or ""),
                    _list(_atom("at"), _atom("0"), _atom("0"), _atom("0")),
                    _list(
                        _atom("effects"),
                        _list(_atom("font"), _list(_atom("size"), _atom("1.27"), _atom("1.27"))),
                        _list(_atom("hide"), _atom("yes")),
                    ),
                ),
                _list(
                    _atom("property"),
                    _atom("Description"),
                    _atom(description.strip()),
                    _list(_atom("at"), _atom("0"), _atom("0"), _atom("0")),
                    _list(
                        _atom("effects"),
                        _list(_atom("font"), _list(_atom("size"), _atom("1.27"), _atom("1.27"))),
                        _list(_atom("hide"), _atom("yes")),
                    ),
                ),
                _list(
                    _atom("property"),
                    _atom("LCSC"),
                    _atom(supplier_part),
                    _list(_atom("at"), _atom("0"), _atom("0"), _atom("0")),
                    _list(
                        _atom("effects"),
                        _list(_atom("font"), _list(_atom("size"), _atom("1.27"), _atom("1.27"))),
                        _list(_atom("hide"), _atom("yes")),
                    ),
                ),
                sub_unit_0,
                sub_unit_1,
            ),
        )

        output_path.parent.mkdir(parents=True, exist_ok=True)
        sexpr_text = format_sexpr(sym_ast)
        output_path.write_text(sexpr_text, encoding="utf-8")

        return ConversionResult(symbol_path=output_path, warnings=warnings)
    except EasyedaParseError:
        raise
    except Exception as e:
        raise ConversionError(f"Symbol conversion failed: {e}") from e


def _parse_symbol_pin(
    raw: str,
    orig_x: float,
    orig_y: float,
    warnings: list[str],
) -> SExprNode | None:
    """Parse pipe-and-caret separated EasyEDA pin shape."""
    try:
        sections = raw.split("^^")
        p0 = sections[0].split("~")
        if len(p0) < 7:
            return None

        elec_code = p0[2]
        pin_type = PIN_TYPE_MAP.get(elec_code, "passive")
        pin_num = p0[3]

        px = float(p0[4])
        py = float(p0[5])
        rot = float(p0[6])

        # Centering and unit conversion (EasyEDA Y is up, KiCad Y is down)
        kicad_x = round((px - orig_x) * SCALE_FACTOR, 4)
        kicad_y = round(-(py - orig_y) * SCALE_FACTOR, 4)
        kicad_rot = int((rot + 180) % 360)

        # Pin name extraction from section 3 if available
        pin_name = ""
        if len(sections) > 3:
            p3 = sections[3].split("~")
            if len(p3) > 4:
                pin_name = p3[4]

        return _list(
            _atom("pin"),
            _atom(pin_type),
            _atom("line"),
            _list(_atom("at"), _atom(kicad_x), _atom(kicad_y), _atom(kicad_rot)),
            _list(_atom("length"), _atom("2.54")),
            _list(
                _atom("name"),
                _atom(pin_name),
                _list(_atom("effects"), _list(_atom("font"), _list(_atom("size"), _atom("1.27"), _atom("1.27")))),
            ),
            _list(
                _atom("number"),
                _atom(pin_num),
                _list(_atom("effects"), _list(_atom("font"), _list(_atom("size"), _atom("1.27"), _atom("1.27")))),
            ),
        )
    except Exception as exc:
        warnings.append(f"Failed to parse pin: {exc}")
        return None


def _parse_symbol_rect(
    raw: str,
    orig_x: float,
    orig_y: float,
    warnings: list[str],
) -> SExprNode | None:
    """Parse EasyEDA rectangle shape: R~x~y~...~w~h~..."""
    try:
        parts = raw.split("~")
        if len(parts) < 7:
            return None
        rx = float(parts[1])
        ry = float(parts[2])
        w = float(parts[5])
        h = float(parts[6])

        x1 = round((rx - orig_x) * SCALE_FACTOR, 4)
        y1 = round(-(ry - orig_y) * SCALE_FACTOR, 4)
        x2 = round((rx + w - orig_x) * SCALE_FACTOR, 4)
        y2 = round(-(ry + h - orig_y) * SCALE_FACTOR, 4)

        return _list(
            _atom("rectangle"),
            _list(_atom("start"), _atom(x1), _atom(y1)),
            _list(_atom("end"), _atom(x2), _atom(y2)),
            _list(_atom("stroke"), _list(_atom("width"), _atom("0.254")), _list(_atom("type"), _atom("default"))),
            _list(_atom("fill"), _list(_atom("type"), _atom("none"))),
        )
    except Exception as exc:
        warnings.append(f"Failed to parse rectangle: {exc}")
        return None


def _parse_symbol_polyline(
    raw: str,
    orig_x: float,
    orig_y: float,
    warnings: list[str],
) -> SExprNode | None:
    """Parse EasyEDA polyline shape: PL~coords~..."""
    try:
        parts = raw.split("~")
        if len(parts) < 2:
            return None
        coords = [float(v) for v in parts[1].split() if v.strip()]
        if len(coords) < 4:
            return None

        xy_nodes: list[SExprNode] = []
        for i in range(0, len(coords) - 1, 2):
            px = round((coords[i] - orig_x) * SCALE_FACTOR, 4)
            py = round(-(coords[i + 1] - orig_y) * SCALE_FACTOR, 4)
            xy_nodes.append(_list(_atom("xy"), _atom(px), _atom(py)))

        return _list(
            _atom("polyline"),
            _list(_atom("pts"), *xy_nodes),
            _list(_atom("stroke"), _list(_atom("width"), _atom("0.254")), _list(_atom("type"), _atom("default"))),
            _list(_atom("fill"), _list(_atom("type"), _atom("none"))),
        )
    except Exception as exc:
        warnings.append(f"Failed to parse polyline: {exc}")
        return None


def _parse_symbol_circle(
    raw: str,
    orig_x: float,
    orig_y: float,
    warnings: list[str],
) -> SExprNode | None:
    """Parse EasyEDA circle shape: C~cx~cy~r~... or E~..."""
    try:
        parts = raw.split("~")
        if len(parts) < 4:
            return None
        cx = round((float(parts[1]) - orig_x) * SCALE_FACTOR, 4)
        cy = round(-(float(parts[2]) - orig_y) * SCALE_FACTOR, 4)
        r = round(float(parts[3]) * SCALE_FACTOR, 4)

        return _list(
            _atom("circle"),
            _list(_atom("center"), _atom(cx), _atom(cy)),
            _list(_atom("radius"), _atom(r)),
            _list(_atom("stroke"), _list(_atom("width"), _atom("0.254")), _list(_atom("type"), _atom("default"))),
            _list(_atom("fill"), _list(_atom("type"), _atom("none"))),
        )
    except Exception as exc:
        warnings.append(f"Failed to parse circle: {exc}")
        return None


def convert_footprint(
    easyeda: EasyedaComponent,
    output_path: Path,
) -> ConversionResult:
    """Convert EasyedaComponent footprint JSON into a KiCad footprint file (.kicad_mod).

    Args:
        easyeda: EasyedaComponent containing footprint_json
        output_path: Destination .kicad_mod file path

    Returns:
        ConversionResult with footprint_path, warnings, and error status.
    """
    warnings: list[str] = []
    try:
        fp_json = _validate_data_str(easyeda.footprint_json, "footprint_json")
    except EasyedaParseError as e:
        raise e
    except Exception as e:
        raise EasyedaParseError(f"Failed to parse footprint JSON: {e}") from e

    try:
        head = fp_json.get("head", {})
        c_para = head.get("c_para", {}) if isinstance(head.get("c_para"), dict) else {}

        raw_pkg = c_para.get("package") or easyeda.lcsc_code or "Footprint"
        fp_name = _clean_name(raw_pkg)
        orig_x = float(head.get("x", 4000.0))
        orig_y = float(head.get("y", 3000.0))

        description = f"EasyEDA footprint for {fp_name} (LCSC {easyeda.lcsc_code})"
        model_3d = easyeda.model_3d_url or c_para.get("3DModel")

        pad_nodes: list[SExprNode] = []
        fp_graphic_nodes: list[SExprNode] = []
        has_thru_hole = False

        for shape_raw in fp_json.get("shape", []):
            if not isinstance(shape_raw, str) or not shape_raw.strip():
                continue

            if shape_raw.startswith("PAD~"):
                pad_node, is_th = _parse_footprint_pad(shape_raw, orig_x, orig_y, warnings)
                if pad_node:
                    pad_nodes.append(pad_node)
                    if is_th:
                        has_thru_hole = True
            elif shape_raw.startswith("TRACK~"):
                track_nodes = _parse_footprint_track(shape_raw, orig_x, orig_y, warnings)
                fp_graphic_nodes.extend(track_nodes)
            elif shape_raw.startswith("CIRCLE~"):
                circle_node = _parse_footprint_circle(shape_raw, orig_x, orig_y, warnings)
                if circle_node:
                    fp_graphic_nodes.append(circle_node)
            elif shape_raw.startswith("HOLE~"):
                hole_node = _parse_footprint_hole(shape_raw, orig_x, orig_y, warnings)
                if hole_node:
                    pad_nodes.append(hole_node)
                    has_thru_hole = True
            elif shape_raw.startswith("SOLIDREGION~"):
                poly_node = _parse_footprint_solidregion(shape_raw, orig_x, orig_y, warnings)
                if poly_node:
                    fp_graphic_nodes.append(poly_node)

        attr_node = _list(_atom("attr"), _atom("through_hole" if has_thru_hole else "smd"))

        footprint_items: list[SExprNode] = [
            _atom("footprint"),
            _atom(fp_name),
            _list(_atom("version"), _atom("20260206")),
            _list(_atom("generator"), _atom("Logic2Board")),
            _list(_atom("layer"), _atom("F.Cu")),
            _list(_atom("descr"), _atom(description)),
            _list(
                _atom("property"),
                _atom("Reference"),
                _atom("REF**"),
                _list(_atom("at"), _atom("0"), _atom("-1.5"), _atom("0")),
                _list(_atom("layer"), _atom("F.SilkS")),
                _list(_atom("effects"), _list(_atom("font"), _list(_atom("size"), _atom("1"), _atom("1")), _list(_atom("thickness"), _atom("0.15")))),
            ),
            _list(
                _atom("property"),
                _atom("Value"),
                _atom(fp_name),
                _list(_atom("at"), _atom("0"), _atom("1.5"), _atom("0")),
                _list(_atom("layer"), _atom("F.Fab")),
                _list(_atom("effects"), _list(_atom("font"), _list(_atom("size"), _atom("1"), _atom("1")), _list(_atom("thickness"), _atom("0.15")))),
            ),
            _list(
                _atom("property"),
                _atom("Footprint"),
                _atom(fp_name),
                _list(_atom("at"), _atom("0"), _atom("0"), _atom("0")),
                _list(_atom("layer"), _atom("F.SilkS")),
                _list(_atom("hide"), _atom("yes")),
                _list(_atom("effects"), _list(_atom("font"), _list(_atom("size"), _atom("1"), _atom("1")), _list(_atom("thickness"), _atom("0.15")))),
            ),
            attr_node,
        ]

        footprint_items.extend(fp_graphic_nodes)
        footprint_items.extend(pad_nodes)

        # 3D Model reference if available
        if model_3d:
            footprint_items.append(
                _list(
                    _atom("model"),
                    _atom(str(model_3d)),
                    _list(_atom("offset"), _list(_atom("xyz"), _atom("0"), _atom("0"), _atom("0"))),
                    _list(_atom("scale"), _list(_atom("xyz"), _atom("1"), _atom("1"), _atom("1"))),
                    _list(_atom("rotate"), _list(_atom("xyz"), _atom("0"), _atom("0"), _atom("0"))),
                )
            )

        footprint_ast = _list(*footprint_items)

        output_path.parent.mkdir(parents=True, exist_ok=True)
        sexpr_text = format_sexpr(footprint_ast)
        output_path.write_text(sexpr_text, encoding="utf-8")

        return ConversionResult(footprint_path=output_path, warnings=warnings)
    except EasyedaParseError:
        raise
    except Exception as e:
        raise ConversionError(f"Footprint conversion failed: {e}") from e


def _parse_footprint_pad(
    raw: str,
    orig_x: float,
    orig_y: float,
    warnings: list[str],
) -> tuple[SExprNode | None, bool]:
    """Parse EasyEDA PAD shape: PAD~shape~x~y~width~height~layer~net~num~hole_radius~..."""
    try:
        parts = raw.split("~")
        if len(parts) < 7:
            return None, False

        shape_type = parts[1].upper()
        px = float(parts[2])
        py = float(parts[3])
        w = float(parts[4])
        h = float(parts[5])
        layer_id = parts[6]
        pad_num = parts[8] if len(parts) > 8 else ""
        hole_radius = float(parts[9]) if len(parts) > 9 and parts[9].strip() else 0.0
        rot = float(parts[11]) if len(parts) > 11 and parts[11].strip() else 0.0

        # KiCad coordinates: EasyEDA Y is flipped
        kicad_x = round((px - orig_x) * SCALE_FACTOR, 4)
        kicad_y = round(-(py - orig_y) * SCALE_FACTOR, 4)
        size_w = round(w * SCALE_FACTOR, 4)
        size_h = round(h * SCALE_FACTOR, 4)
        kicad_rot = round((-rot) % 360, 2)

        # Pad shape
        kicad_shape = "rect"
        if shape_type in ("OVAL", "ELLIPSE"):
            kicad_shape = "oval"
        elif shape_type in ("ROUND", "CIRCLE"):
            kicad_shape = "circle"

        # Check thru-hole vs SMD
        is_thru_hole = hole_radius > 0 or layer_id in ("7", "11", "12")
        layers: list[str]

        if is_thru_hole:
            drill_dia = round(hole_radius * 2 * SCALE_FACTOR, 4) if hole_radius > 0 else round(min(size_w, size_h) * 0.5, 4)
            pad_type = "thru_hole"
            layers = ["*.Cu", "*.Mask"]
            pad_node = _list(
                _atom("pad"),
                _atom(pad_num),
                _atom(pad_type),
                _atom(kicad_shape),
                _list(_atom("at"), _atom(kicad_x), _atom(kicad_y), _atom(kicad_rot)) if kicad_rot != 0 else _list(_atom("at"), _atom(kicad_x), _atom(kicad_y)),
                _list(_atom("size"), _atom(size_w), _atom(size_h)),
                _list(_atom("drill"), _atom(drill_dia)),
                _list(_atom("layers"), *[_atom(l) for l in layers]),
            )
        else:
            pad_type = "smd"
            if layer_id == "2":
                layers = ["B.Cu", "B.Mask", "B.Paste"]
            else:
                layers = ["F.Cu", "F.Mask", "F.Paste"]

            pad_node = _list(
                _atom("pad"),
                _atom(pad_num),
                _atom(pad_type),
                _atom(kicad_shape),
                _list(_atom("at"), _atom(kicad_x), _atom(kicad_y), _atom(kicad_rot)) if kicad_rot != 0 else _list(_atom("at"), _atom(kicad_x), _atom(kicad_y)),
                _list(_atom("size"), _atom(size_w), _atom(size_h)),
                _list(_atom("layers"), *[_atom(l) for l in layers]),
            )

        return pad_node, is_thru_hole
    except Exception as exc:
        warnings.append(f"Failed to parse footprint pad: {exc}")
        return None, False


def _parse_footprint_track(
    raw: str,
    orig_x: float,
    orig_y: float,
    warnings: list[str],
) -> list[SExprNode]:
    """Parse EasyEDA TRACK shape: TRACK~width~layer~net~coords~id~..."""
    try:
        parts = raw.split("~")
        if len(parts) < 5:
            return []
        width = round(float(parts[1]) * SCALE_FACTOR, 4)
        layer_id = parts[2]
        layer_name = LAYER_MAP.get(layer_id, "F.SilkS")
        coords = [float(v) for v in parts[4].split() if v.strip()]
        if len(coords) < 4:
            return []

        lines: list[SExprNode] = []
        for i in range(0, len(coords) - 3, 2):
            x1 = round((coords[i] - orig_x) * SCALE_FACTOR, 4)
            y1 = round(-(coords[i + 1] - orig_y) * SCALE_FACTOR, 4)
            x2 = round((coords[i + 2] - orig_x) * SCALE_FACTOR, 4)
            y2 = round(-(coords[i + 3] - orig_y) * SCALE_FACTOR, 4)

            lines.append(
                _list(
                    _atom("fp_line"),
                    _list(_atom("start"), _atom(x1), _atom(y1)),
                    _list(_atom("end"), _atom(x2), _atom(y2)),
                    _list(_atom("stroke"), _list(_atom("width"), _atom(width)), _list(_atom("type"), _atom("solid"))),
                    _list(_atom("layer"), _atom(layer_name)),
                )
            )
        return lines
    except Exception as exc:
        warnings.append(f"Failed to parse track: {exc}")
        return []


def _parse_footprint_circle(
    raw: str,
    orig_x: float,
    orig_y: float,
    warnings: list[str],
) -> SExprNode | None:
    """Parse EasyEDA CIRCLE shape: CIRCLE~cx~cy~radius~width~layer~..."""
    try:
        parts = raw.split("~")
        if len(parts) < 6:
            return None
        cx = round((float(parts[1]) - orig_x) * SCALE_FACTOR, 4)
        cy = round(-(float(parts[2]) - orig_y) * SCALE_FACTOR, 4)
        r = round(float(parts[3]) * SCALE_FACTOR, 4)
        width = round(float(parts[4]) * SCALE_FACTOR, 4)
        layer_name = LAYER_MAP.get(parts[5], "F.SilkS")

        return _list(
            _atom("fp_circle"),
            _list(_atom("center"), _atom(cx), _atom(cy)),
            _list(_atom("end"), _atom(round(cx + r, 4)), _atom(cy)),
            _list(_atom("stroke"), _list(_atom("width"), _atom(width)), _list(_atom("type"), _atom("solid"))),
            _list(_atom("layer"), _atom(layer_name)),
        )
    except Exception as exc:
        warnings.append(f"Failed to parse circle: {exc}")
        return None


def _parse_footprint_hole(
    raw: str,
    orig_x: float,
    orig_y: float,
    warnings: list[str],
) -> SExprNode | None:
    """Parse EasyEDA HOLE shape: HOLE~x~y~radius~..."""
    try:
        parts = raw.split("~")
        if len(parts) < 4:
            return None
        hx = round((float(parts[1]) - orig_x) * SCALE_FACTOR, 4)
        hy = round(-(float(parts[2]) - orig_y) * SCALE_FACTOR, 4)
        dia = round(float(parts[3]) * 2 * SCALE_FACTOR, 4)

        return _list(
            _atom("pad"),
            _atom(""),
            _atom("np_thru_hole"),
            _atom("circle"),
            _list(_atom("at"), _atom(hx), _atom(hy)),
            _list(_atom("size"), _atom(dia), _atom(dia)),
            _list(_atom("drill"), _atom(dia)),
            _list(_atom("layers"), _atom("*.Cu"), _atom("*.Mask")),
        )
    except Exception as exc:
        warnings.append(f"Failed to parse hole: {exc}")
        return None


def _parse_footprint_solidregion(
    raw: str,
    orig_x: float,
    orig_y: float,
    warnings: list[str],
) -> SExprNode | None:
    """Parse EasyEDA SOLIDREGION shape: SOLIDREGION~layer~net~path~type~..."""
    try:
        parts = raw.split("~")
        if len(parts) < 4:
            return None
        layer_id = parts[1]
        layer_name = LAYER_MAP.get(layer_id, "F.CrtYd")
        path_str = parts[3].strip()

        # Parse SVG path tokens M x y L x y ... Z
        tokens = path_str.replace(",", " ").split()
        pts: list[tuple[float, float]] = []
        i = 0
        while i < len(tokens):
            tok = tokens[i]
            if tok in ("M", "L") and i + 2 < len(tokens):
                try:
                    px = float(tokens[i + 1])
                    py = float(tokens[i + 2])
                    pts.append((px, py))
                    i += 3
                    continue
                except ValueError:
                    pass
            elif tok == "Z":
                i += 1
                continue
            i += 1

        if len(pts) < 3:
            return None

        xy_nodes: list[SExprNode] = []
        for px, py in pts:
            kx = round((px - orig_x) * SCALE_FACTOR, 4)
            ky = round(-(py - orig_y) * SCALE_FACTOR, 4)
            xy_nodes.append(_list(_atom("xy"), _atom(kx), _atom(ky)))

        return _list(
            _atom("fp_poly"),
            _list(_atom("pts"), *xy_nodes),
            _list(_atom("stroke"), _list(_atom("width"), _atom("0")), _list(_atom("type"), _atom("solid"))),
            _list(_atom("fill"), _list(_atom("type"), _atom("solid"))),
            _list(_atom("layer"), _atom(layer_name)),
        )
    except Exception as exc:
        warnings.append(f"Failed to parse solidregion: {exc}")
        return None


def convert_both(
    easyeda: EasyedaComponent,
    symbol_dir: Path,
    footprint_dir: Path,
) -> ConversionResult:
    """Convert both symbol and footprint for an EasyedaComponent.

    Ensures the generated symbol references the generated footprint library ID.

    Args:
        easyeda: EasyedaComponent
        symbol_dir: Directory to save .kicad_sym file
        footprint_dir: Directory to save .kicad_mod file

    Returns:
        Combined ConversionResult
    """
    warnings: list[str] = []
    symbol_path: Path | None = None
    footprint_path: Path | None = None

    c_para = (
        easyeda.footprint_json.get("head", {}).get("c_para", {})
        if isinstance(easyeda.footprint_json, dict)
        else {}
    )
    raw_pkg = (
        c_para.get("package")
        or easyeda.symbol_json.get("head", {}).get("c_para", {}).get("package")
        or easyeda.lcsc_code
        or "Part"
    )
    fp_name = _clean_name(raw_pkg)
    footprint_file = footprint_dir / f"{fp_name}.kicad_mod"
    footprint_lib_id = f"EasyEDA:{fp_name}"

    raw_sym_name = (
        easyeda.symbol_json.get("head", {}).get("c_para", {}).get("name")
        or easyeda.lcsc_code
        or "Part"
    )
    sym_name = _clean_name(raw_sym_name)
    symbol_file = symbol_dir / f"{sym_name}.kicad_sym"

    # Convert symbol
    sym_res = convert_symbol(easyeda, symbol_file, footprint_lib_id=footprint_lib_id)
    symbol_path = sym_res.symbol_path
    warnings.extend(sym_res.warnings)

    # Convert footprint
    fp_res = convert_footprint(easyeda, footprint_file)
    footprint_path = fp_res.footprint_path
    warnings.extend(fp_res.warnings)

    return ConversionResult(
        symbol_path=symbol_path,
        footprint_path=footprint_path,
        warnings=warnings,
    )
