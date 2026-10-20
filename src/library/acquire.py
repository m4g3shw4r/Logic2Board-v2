import logging
import re
import shutil
from datetime import UTC, datetime
from pathlib import Path

from src.library.datasheet import acquire_datasheet
from src.library.extract import extract_datasheet_data
from src.library.footprint_gen import generate_footprint
from src.library.manager import LibraryEntry, LibraryIndex, resolve_paths
from src.library.symbol_gen import generate_symbol
from src.sourcing.aggregator import find_part_by_mpn
from src.sourcing.identity import mpn_key, unambiguous_mpn_candidates
from src.sourcing.lcsc import LcscClient
from src.sourcing.types import PartCandidate, PartSearchQuery


def _resolve_lcsc_code(mpn: str, candidate: PartCandidate | None) -> str | None:
    """Resolve a supplier code only for the selected exact identity.

    Return None when no matching offer exists or lookup fails. Raise SourcingError
    when fresh exact offers conflict with the selected manufacturer/package identity.
    """
    selected = unambiguous_mpn_candidates(mpn, [candidate] if candidate else [])
    if not selected:
        return None
    if candidate.provider == "lcsc" and candidate.provider_part_id:
        return candidate.provider_part_id
    try:
        result = LcscClient().search(PartSearchQuery(keywords=mpn, max_results=5))
    except Exception as exc:
        logging.warning("LCSC code lookup failed for %s: %s", mpn, exc)
        return None
    compatible = unambiguous_mpn_candidates(mpn, [candidate, *result.results])
    return next((c.provider_part_id for c in compatible if c.provider == "lcsc" and c.provider_part_id), None)

def acquire_component(mpn_or_lcsc: str, library_root: Path, force: bool = False, no_easyeda: bool = False, verbose: bool = False) -> LibraryEntry:
    """Acquire cached or fresh library assets for an MPN or explicit LCSC code.

    Fresh MPN selection raises SourcingError for ambiguous/incomplete reported
    identities before downloads or asset generation. Invalid input raises ValueError.
    Existing MPN-only cache hits retain their historical, unqualified semantics.
    """
    mpn_key(mpn_or_lcsc)

    def _vprint(msg: str):
        if verbose:
            print(msg)
            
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
            res = index.search(lcsc_code)
            entry = res[0] if res else None
        if entry:
            return entry

    part = None
    # Resolve part info
    _vprint("[1/6] Querying for component details...")
    if is_lcsc:
        try:
            part = LcscClient().get_part(lcsc_code)
            if part:
                mpn = part.mpn
                manufacturer = part.manufacturer
                package = getattr(part, "package_code", None)
                _vprint(f"      found {lcsc_code} ({mpn}, {manufacturer})")
        except Exception as e:
            warnings.append(f"LCSC fetch failed: {e}")
    else:
        candidates = unambiguous_mpn_candidates(mpn, find_part_by_mpn(mpn))
        if candidates:
            # Supplier preference applies only after identity agreement.
            lcsc_candidates = [c for c in candidates if c.provider == "lcsc"]
            part = lcsc_candidates[0] if lcsc_candidates else candidates[0]
            mpn = part.mpn
            manufacturer = part.manufacturer
            package = part.package_code
            _vprint(f"      found exact match ({mpn}, {manufacturer}) via {part.provider}")
        else:
            _vprint(f"      no candidates found for MPN {mpn}")
            warnings.append(f"No candidates found for MPN {mpn}")

    if not mpn:
        mpn = mpn_or_lcsc
        
    if not is_lcsc and not lcsc_code:
        lcsc_code = _resolve_lcsc_code(mpn, part)
        if lcsc_code:
            _vprint(f"      resolved LCSC code: {lcsc_code}")

    paths = resolve_paths(library_root, mpn, package, manufacturer)
    
    # Acquire Datasheet
    _vprint("[2/6] Fetching datasheet...")
    datasheet_path = acquire_datasheet(mpn, library_root, lcsc_code, verbose_print=lambda m: _vprint(f"      {m}"), expected_candidate=part)
    if not datasheet_path:
        warnings.append(f"Failed to acquire datasheet for {mpn}")
        
    # Extract Datasheet
    data = None
    if datasheet_path:
        _vprint(f"[4/6] Extracting pin table from {datasheet_path.name}...")
        data = extract_datasheet_data(datasheet_path)
        warnings.extend(data.extraction_notes)
        if not package and data.package:
            package = data.package
            paths = resolve_paths(library_root, mpn, package, manufacturer)
        _vprint(f"      {len(data.pin_table) if data.pin_table else 0} pins, confidence={data.extraction_confidence}")
    else:
        _vprint("[4/6] Skipping pin table extraction (no datasheet).")
            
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
        _vprint(f"[5/6] Fetching EasyEDA symbol for {lcsc_code}...")
        try:
            from src.kicad.easyeda_converter import convert_both
            from src.sourcing.easyeda import fetch_easyeda_component
            comp = fetch_easyeda_component(lcsc_code)
            _vprint("      EasyEDA fetch successful")
            sym_dir = paths["symbol"].parent
            fp_dir = paths["footprint"].parent
            sym_dir.mkdir(parents=True, exist_ok=True)
            fp_dir.mkdir(parents=True, exist_ok=True)
            
            res = convert_both(comp, sym_dir, fp_dir)
            if getattr(res, "symbol_path", None):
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
            _vprint(f"      EasyEDA conversion failed: {e}")
    else:
        _vprint("[5/6] Skipping EasyEDA fetch.")
            
    if not symbol_path:
        from src.library.extract import DatasheetData
        d = data or DatasheetData(extraction_confidence="none")
        sym_p, prov = generate_symbol(d, mpn, manufacturer, paths["symbol"] if d.pin_table else paths["skeleton_symbol"])
        symbol_path = sym_p
        symbol_prov = prov
        if prov == "skeleton":
            warnings.append(f"Symbol for {mpn} is a skeleton — verify pin names against datasheet before use.")
            
    if not footprint_path:
        from src.library.extract import DatasheetData
        d = data or DatasheetData(extraction_confidence="none")
        if package:
            fp_p, prov = generate_footprint(d, mpn, package, paths["footprint"], None)
        else:
            fp_p, prov = generate_footprint(d, mpn, package, paths["skeleton_footprint"], None)
        footprint_path = fp_p
        footprint_prov = prov
        if prov == "skeleton":
            warnings.append(f"Footprint for {mpn} is a skeleton.")

    # Retrieve pin_count for the entry
    pin_count = None
    if symbol_path:
        # Check symbol AST to count pins
        try:
            from src.kicad.sexpr import parse_sexpression
            ast = parse_sexpression(symbol_path.read_text())
            def count_pins(node):
                if node.is_list and node.items and node.items[0].is_atom and node.items[0].value == "pin":
                    return 1
                c = 0
                if node.is_list:
                    for i in node.items:
                        c += count_pins(i)
                return c
            pin_count = count_pins(ast)
        except Exception:
            pass
            
    if pin_count is None and data and data.pin_count:
        pin_count = data.pin_count
        
    if pin_count is None:
        warnings.append(f"Could not determine pin_count for {mpn}")
            
    prov = "mixed" if symbol_prov != footprint_prov else symbol_prov
    
    _vprint(f"[6/6] Symbol acquired via {symbol_prov}, footprint via {footprint_prov}")
    
    def rel_path(p: Path | None) -> str | None:
        if not p:
            return None
        try:
            return str(p.relative_to(library_root))
        except ValueError:
            return str(p)
            
    entry = LibraryEntry(
        mpn=mpn,
        manufacturer=manufacturer,
        lcsc_code=lcsc_code,
        package=package,
        pin_count=pin_count,
        datasheet_path=rel_path(datasheet_path),
        symbol_path=rel_path(symbol_path),
        footprint_path=rel_path(footprint_path),
        provenance=prov,
        acquired_at=datetime.now(UTC).isoformat(),
        warnings=warnings
    )
    
    index.add(entry)
    return entry
