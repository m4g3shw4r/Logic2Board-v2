import re
from pathlib import Path
from datetime import datetime, UTC
import shutil

from src.library.manager import LibraryEntry, LibraryIndex, resolve_paths
from src.library.datasheet import acquire_datasheet
from src.library.extract import extract_datasheet_data
from src.library.symbol_gen import generate_symbol
from src.library.footprint_gen import generate_footprint
from src.sourcing.aggregator import find_part_by_mpn
from src.sourcing.lcsc import LcscClient

def acquire_component(mpn_or_lcsc: str, library_root: Path, force: bool = False, no_easyeda: bool = False) -> LibraryEntry:
    index = LibraryIndex(library_root / "index.db")
    
    mpn_or_lcsc = mpn_or_lcsc.strip()
    is_lcsc = bool(re.match(r"^C\d+$", mpn_or_lcsc, re.IGNORECASE))
    
    mpn = mpn_or_lcsc if not is_lcsc else None
    lcsc_code = mpn_or_lcsc if is_lcsc else None
    manufacturer = None
    package = None
    warnings = []
    
    # Check index if not force
    if not force:
        if not is_lcsc:
            entry = index.get(mpn_or_lcsc)
        else:
            # search for lcsc
            res = index.search(lcsc_code)
            entry = res[0] if res else None
        if entry:
            return entry

    # Resolve part info
    if is_lcsc:
        try:
            part = LcscClient().get_part(lcsc_code)
            if part:
                mpn = part.mpn
                manufacturer = part.manufacturer
                package = getattr(part, "package_code", None)
        except Exception as e:
            warnings.append(f"LCSC fetch failed: {e}")
    else:
        candidates = find_part_by_mpn(mpn)
        if candidates:
            # exact matches
            exact = [c for c in candidates if c.mpn.lower() == mpn.lower()]
            if exact:
                part = exact[0]
                mpn = part.mpn
                manufacturer = part.manufacturer
                package = getattr(part, "package_code", None)
            else:
                warnings.append(f"No exact match found for MPN {mpn}")
                
    if not mpn:
        mpn = mpn_or_lcsc # Fallback
        
    paths = resolve_paths(library_root, mpn, package, manufacturer)
    
    # Acquire Datasheet
    datasheet_path = acquire_datasheet(mpn, library_root, lcsc_code)
    if not datasheet_path:
        warnings.append(f"Failed to acquire datasheet for {mpn}")
        
    # Extract Datasheet
    data = None
    if datasheet_path:
        data = extract_datasheet_data(datasheet_path)
        warnings.extend(data.extraction_notes)
        if not package and data.package:
            package = data.package
            # Re-resolve paths in case package changed
            paths = resolve_paths(library_root, mpn, package, manufacturer)
            
    # Save extraction JSON
    if data:
        paths["extracted"].parent.mkdir(parents=True, exist_ok=True)
        paths["extracted"].write_text(data.model_dump_json(indent=2), encoding="utf-8")
        
    symbol_path = None
    footprint_path = None
    symbol_prov = None
    footprint_prov = None
    
    # Try EasyEDA first
    if not no_easyeda and lcsc_code:
        try:
            from src.sourcing.easyeda import fetch_easyeda_component
            from src.kicad.easyeda_converter import convert_both
            comp = fetch_easyeda_component(lcsc_code)
            sym_dir = paths["symbol"].parent
            fp_dir = paths["footprint"].parent
            sym_dir.mkdir(parents=True, exist_ok=True)
            fp_dir.mkdir(parents=True, exist_ok=True)
            
            res = convert_both(comp, sym_dir, fp_dir)
            if getattr(res, "symbol_path", None):
                # Move to standard name
                tmp_sym = Path(res.symbol_path)
                if tmp_sym.exists():
                    shutil.move(str(tmp_sym), str(paths["symbol"]))
                    symbol_path = paths["symbol"]
                    symbol_prov = "easyeda"
            
            if getattr(res, "footprint_path", None):
                tmp_fp = Path(res.footprint_path)
                if tmp_fp.exists():
                    shutil.move(str(tmp_fp), str(paths["footprint"]))
                    footprint_path = paths["footprint"]
                    footprint_prov = "easyeda"
            
            if hasattr(res, "warnings") and res.warnings:
                warnings.extend(res.warnings)
                
        except Exception as e:
            warnings.append(f"EasyEDA conversion failed: {e}")
            
    if not symbol_path:
        # Fallback to Datasheet / Skeleton
        from src.library.extract import DatasheetData
        d = data or DatasheetData(extraction_confidence="none")
        sym_p, prov = generate_symbol(d, mpn, manufacturer, paths["symbol"] if d.pin_table else paths["skeleton_symbol"])
        symbol_path = sym_p
        symbol_prov = prov
        if prov == "skeleton":
            warnings.append(f"Symbol for {mpn} is a skeleton — verify pin names against datasheet before use.")
            
    if not footprint_path:
        # Fallback to IPC-7351 / Datasheet / Skeleton
        from src.library.extract import DatasheetData
        d = data or DatasheetData(extraction_confidence="none")
        # For footprint, IPC7351 relies on package
        if package:
            fp_p, prov = generate_footprint(d, mpn, package, paths["footprint"], None)
        else:
            fp_p, prov = generate_footprint(d, mpn, package, paths["skeleton_footprint"], None)
        footprint_path = fp_p
        footprint_prov = prov
        if prov == "skeleton":
            warnings.append(f"Footprint for {mpn} is a skeleton.")
            
    prov = "mixed" if symbol_prov != footprint_prov else symbol_prov
    
    # Prepare relative paths for DB
    def rel_path(p: Path | None) -> str | None:
        if not p: return None
        try:
            return str(p.relative_to(library_root))
        except ValueError:
            return str(p)
            
    entry = LibraryEntry(
        mpn=mpn,
        manufacturer=manufacturer,
        lcsc_code=lcsc_code,
        package=package,
        pin_count=data.pin_count if data else None,
        datasheet_path=rel_path(datasheet_path),
        symbol_path=rel_path(symbol_path),
        footprint_path=rel_path(footprint_path),
        provenance=prov,
        acquired_at=datetime.now(UTC).isoformat(),
        warnings=warnings
    )
    
    index.add(entry)
    return entry
