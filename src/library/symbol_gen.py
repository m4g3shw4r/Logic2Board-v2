from pathlib import Path
from src.library.extract import DatasheetData
from src.kicad.sexpr import SExprNode
import datetime

def Atom(v) -> SExprNode: return SExprNode(value=str(v))
def SExpression(items) -> SExprNode: return SExprNode(items=items)

def generate_symbol(data: DatasheetData, mpn: str, manufacturer: str | None, out_path: Path) -> tuple[Path, str]:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    
    is_skeleton = False
    if not data.pin_table or data.extraction_confidence in ("low", "none"):
        is_skeleton = True
        
    pin_count = data.pin_count or 8
    if is_skeleton:
        pins = []
        for i in range(1, pin_count + 1):
            pins.append({
                "number": str(i),
                "name": f"PIN_{i}",
                "type": "unknown",
                "x": -5.08 if i <= pin_count // 2 else 5.08,
                "y": (pin_count // 2 * 2.54) / 2 - (i - 1 if i <= pin_count // 2 else i - 1 - pin_count // 2) * 2.54,
                "angle": 0 if i <= pin_count // 2 else 180
            })
    else:
        # Layout logic: power top, ground bottom, input left, output right, bidir right
        top, bottom, left, right = [], [], [], []
        for p in data.pin_table:
            if p.type == "power": top.append(p)
            elif p.type == "ground": bottom.append(p)
            elif p.type == "input": left.append(p)
            elif p.type == "no_connect": pass
            else: right.append(p)
            
        pins = []
        
        # Place left
        y = (len(left) * 2.54) / 2
        for p in left:
            pins.append({"number": p.number, "name": p.name, "type": p.type, "x": -7.62, "y": y, "angle": 0})
            y -= 2.54
            
        # Place right
        y = (len(right) * 2.54) / 2
        for p in right:
            pins.append({"number": p.number, "name": p.name, "type": p.type, "x": 7.62, "y": y, "angle": 180})
            y -= 2.54
            
        # Place top
        x = -(len(top) * 2.54) / 2
        for p in top:
            pins.append({"number": p.number, "name": p.name, "type": p.type, "x": x, "y": 7.62, "angle": 270})
            x += 2.54
            
        # Place bottom
        x = -(len(bottom) * 2.54) / 2
        for p in bottom:
            pins.append({"number": p.number, "name": p.name, "type": p.type, "x": x, "y": -7.62, "angle": 90})
            x += 2.54

    # Build S-expression
    sym_name = mpn
    
    props = [
        SExpression([Atom("property"), Atom("Reference"), Atom("U"), SExpression([Atom("at"), Atom(0), Atom(10.16), Atom(0)])]),
        SExpression([Atom("property"), Atom("Value"), Atom(sym_name), SExpression([Atom("at"), Atom(0), Atom(7.62), Atom(0)])]),
        SExpression([Atom("property"), Atom("Footprint"), Atom(""), SExpression([Atom("at"), Atom(0), Atom(-7.62), Atom(0)])]),
        SExpression([Atom("property"), Atom("Datasheet"), Atom(""), SExpression([Atom("at"), Atom(0), Atom(-10.16), Atom(0)])]),
    ]
    
    graphics = SExpression([Atom("symbol"), Atom(f"{sym_name}_0_1"),
        SExpression([Atom("rectangle"), 
            SExpression([Atom("start"), Atom(-7.62), Atom(7.62)]), 
            SExpression([Atom("end"), Atom(7.62), Atom(-7.62)]),
            SExpression([Atom("stroke"), SExpression([Atom("width"), Atom(0.254)]), SExpression([Atom("type"), Atom("default")])]),
            SExpression([Atom("fill"), SExpression([Atom("type"), Atom("background")])])
        ])
    ])
    
    kicad_pins = []
    for p in pins:
        # Map generic type to KiCad pin type
        t_map = {
            "power": "power_in", "ground": "power_in",
            "input": "input", "output": "output",
            "bidirectional": "bidirectional", "passive": "passive",
            "unknown": "unspecified", "no_connect": "no_connect"
        }
        kicad_t = t_map.get(p["type"], "unspecified")
        
        pin_expr = SExpression([Atom("pin"), Atom(kicad_t), Atom("line"), 
            SExpression([Atom("at"), Atom(p["x"]), Atom(p["y"]), Atom(p["angle"])]),
            SExpression([Atom("length"), Atom(2.54)]),
            SExpression([Atom("name"), Atom(p["name"]), SExpression([Atom("effects"), SExpression([Atom("font"), SExpression([Atom("size"), Atom(1.27), Atom(1.27)])])])]),
            SExpression([Atom("number"), Atom(p["number"]), SExpression([Atom("effects"), SExpression([Atom("font"), SExpression([Atom("size"), Atom(1.27), Atom(1.27)])])])])
        ])
        kicad_pins.append(pin_expr)
        
    pin_sym = SExpression([Atom("symbol"), Atom(f"{sym_name}_1_1"), *kicad_pins])
    
    root = SExpression([Atom("kicad_symbol_lib"),
        SExpression([Atom("version"), Atom("20211014")]),
        SExpression([Atom("generator"), Atom("l2b_lib_manager")]),
        SExpression([Atom("symbol"), Atom(sym_name),
            *props,
            graphics,
            pin_sym
        ])
    ])
    
    from src.kicad.sexpr import format_sexpr
    text = format_sexpr(root)
    out_path.write_text(text, encoding="utf-8")
    
    prov = "skeleton" if is_skeleton else "datasheet_parsed"
    return out_path, prov
