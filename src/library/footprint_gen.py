import json
from pathlib import Path
from src.library.extract import DatasheetData
from src.kicad.sexpr import SExprNode
import datetime

def Atom(v) -> SExprNode: return SExprNode(value=str(v))
def SExpression(items) -> SExprNode: return SExprNode(items=items)

def _load_ipc7351() -> dict:
    ipc_file = Path(__file__).parent / "ipc7351.json"
    if ipc_file.exists():
        return json.loads(ipc_file.read_text(encoding="utf-8"))
    return {}

def generate_footprint(data: DatasheetData, mpn: str, package: str | None, out_path: Path, easyeda_lcsc: str | None = None) -> tuple[Path, str]:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    
    if easyeda_lcsc:
        try:
            from src.sourcing.easyeda import fetch_easyeda_component
            from src.kicad.easyeda_converter import convert_footprint
            comp = fetch_easyeda_component(easyeda_lcsc)
            if comp.footprint_json:
                res = convert_footprint(comp, out_path.parent)
                if getattr(res, "footprint_path", None):
                    # We might want to rename it to out_path.name
                    # But convert_footprint creates its own name based on the package name
                    fp_path = Path(res.footprint_path)
                    if fp_path.exists():
                        # Read contents and write to our out_path
                        out_path.write_text(fp_path.read_text(encoding="utf-8"), encoding="utf-8")
                        fp_path.unlink() # Cleanup
                        return out_path, "easyeda"
        except Exception:
            pass
            
    ipc_data = _load_ipc7351()
    
    if package and package in ipc_data:
        spec = ipc_data[package]
        # Basic generation using sexpr
        fp_name = package
        
        # Pads
        pads = []
        pw = spec["pad_size_mm"]["width"]
        ph = spec["pad_size_mm"]["height"]
        pad_count = spec["pad_count"]
        
        if spec["type"] == "chip":
            pitch = spec["pad_pitch_mm"]
            pads.append(SExpression([Atom("pad"), Atom("1"), Atom("smd"), Atom("rect"), 
                SExpression([Atom("at"), Atom(-pitch/2), Atom(0)]), 
                SExpression([Atom("size"), Atom(pw), Atom(ph)]), 
                SExpression([Atom("layers"), Atom("F.Cu"), Atom("F.Paste"), Atom("F.Mask")])]))
            pads.append(SExpression([Atom("pad"), Atom("2"), Atom("smd"), Atom("rect"), 
                SExpression([Atom("at"), Atom(pitch/2), Atom(0)]), 
                SExpression([Atom("size"), Atom(pw), Atom(ph)]), 
                SExpression([Atom("layers"), Atom("F.Cu"), Atom("F.Paste"), Atom("F.Mask")])]))
                
        elif spec["type"] == "sot":
            pitch = spec["pad_pitch_mm"]
            row = spec["row_pitch_mm"]
            # Simplified generic logic for SOT
            pins_per_side = pad_count // 2 + (pad_count % 2)
            for i in range(1, pins_per_side + 1):
                y = (pins_per_side - 1) * pitch / 2 - (i - 1) * pitch
                pads.append(SExpression([Atom("pad"), Atom(str(i)), Atom("smd"), Atom("rect"), 
                    SExpression([Atom("at"), Atom(-row/2), Atom(y)]), 
                    SExpression([Atom("size"), Atom(pw), Atom(ph)]), 
                    SExpression([Atom("layers"), Atom("F.Cu"), Atom("F.Paste"), Atom("F.Mask")])]))
            
            start_right = pins_per_side + 1
            for i in range(start_right, pad_count + 1):
                idx = i - start_right
                y = -((pad_count - start_right) * pitch / 2) + idx * pitch
                pads.append(SExpression([Atom("pad"), Atom(str(i)), Atom("smd"), Atom("rect"), 
                    SExpression([Atom("at"), Atom(row/2), Atom(y)]), 
                    SExpression([Atom("size"), Atom(pw), Atom(ph)]), 
                    SExpression([Atom("layers"), Atom("F.Cu"), Atom("F.Paste"), Atom("F.Mask")])]))
                    
        elif spec["type"] == "gullwing":
            pitch = spec["pad_pitch_mm"]
            row = spec["row_pitch_mm"]
            pins_per_side = pad_count // 2
            
            for i in range(1, pins_per_side + 1):
                y = (pins_per_side - 1) * pitch / 2 - (i - 1) * pitch
                pads.append(SExpression([Atom("pad"), Atom(str(i)), Atom("smd"), Atom("rect"), 
                    SExpression([Atom("at"), Atom(-row/2), Atom(y)]), 
                    SExpression([Atom("size"), Atom(pw), Atom(ph)]), 
                    SExpression([Atom("layers"), Atom("F.Cu"), Atom("F.Paste"), Atom("F.Mask")])]))
                    
            for i in range(pins_per_side + 1, pad_count + 1):
                idx = i - (pins_per_side + 1)
                y = -((pins_per_side - 1) * pitch / 2) + idx * pitch
                pads.append(SExpression([Atom("pad"), Atom(str(i)), Atom("smd"), Atom("rect"), 
                    SExpression([Atom("at"), Atom(row/2), Atom(y)]), 
                    SExpression([Atom("size"), Atom(pw), Atom(ph)]), 
                    SExpression([Atom("layers"), Atom("F.Cu"), Atom("F.Paste"), Atom("F.Mask")])]))
                    
        cw = spec["courtyard_mm"]["width"]
        ch = spec["courtyard_mm"]["height"]
        courtyard = SExpression([Atom("fp_rect"),
            SExpression([Atom("start"), Atom(-cw/2), Atom(-ch/2)]),
            SExpression([Atom("end"), Atom(cw/2), Atom(ch/2)]),
            SExpression([Atom("stroke"), SExpression([Atom("width"), Atom(0.05)]), SExpression([Atom("type"), Atom("solid")])]),
            SExpression([Atom("layer"), Atom("F.CrtYd")])])
            
        root = SExpression([Atom("footprint"), Atom(fp_name),
            SExpression([Atom("version"), Atom("20211014")]),
            SExpression([Atom("generator"), Atom("l2b_lib_manager")]),
            SExpression([Atom("layer"), Atom("F.Cu")]),
            courtyard,
            *pads
        ])
        
        from src.kicad.sexpr import format_sexpr
        text = format_sexpr(root)
        out_path.write_text(text, encoding="utf-8")
        return out_path, "ipc7351"
        
    # Skeleton footprint
    pad_count = data.pin_count or 8
    pads = []
    for i in range(1, pad_count + 1):
        pads.append(SExpression([Atom("pad"), Atom(str(i)), Atom("thru_hole"), Atom("circle"), 
            SExpression([Atom("at"), Atom(i * 2.54), Atom(0)]), 
            SExpression([Atom("size"), Atom(1.5), Atom(1.5)]), 
            SExpression([Atom("drill"), Atom(0.8)]), 
            SExpression([Atom("layers"), Atom("*.Cu"), Atom("*.Mask")])]))
            
    root = SExpression([Atom("footprint"), Atom(f"{mpn}_Skeleton"),
        SExpression([Atom("version"), Atom("20211014")]),
        SExpression([Atom("generator"), Atom("l2b_lib_manager")]),
        SExpression([Atom("layer"), Atom("F.Cu")]),
        *pads
    ])
    
    from src.kicad.sexpr import format_sexpr
    text = format_sexpr(root)
    out_path.write_text(text, encoding="utf-8")
    return out_path, "skeleton"
