from __future__ import annotations

import logging
from collections import defaultdict
from datetime import datetime, UTC
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from src.kicad.reader import read_file, children, atoms
from src.kicad.sexpr import parse_sexpression
from src.sourcing.aggregator import find_part_by_mpn, search_all, select_best_part
from src.sourcing.types import PartSearchQuery, PartCandidate
import re

logger = logging.getLogger(__name__)

def _normalize_package(lib_id: str | None) -> str | None:
    if not lib_id:
        return None
    name = lib_id.split(":")[-1] if ":" in lib_id else lib_id
    # Imperial size code: R_0402_1005Metric -> 0402
    m = re.search(r"[_A-Za-z](\d{4})[_A-Za-z]", name) or re.match(r"^(\d{4})", name)
    if m:
        return m.group(1)
    # SOT-223-3_TabPin2 -> SOT-223
    m = re.search(r"(SOT-\d+)", name)
    if m:
        return m.group(1)
    # SOIC-8, TSSOP-16, QFN-32, DFN-8, BGA-256, DIP-8, LQFP-64, TO-220, TO-252, SOD-323
    m = re.search(r"(SOIC|TSSOP|SSOP|QSOP|MSOP|QFN|LQFP|TQFP|DIP|DFN|BGA|LGA|WLCSP|TO|SOD|SOT)[-_]?(\d+)", name)
    if m:
        return f"{m.group(1)}-{m.group(2)}"
    return name


class BomLineItem(BaseModel):
    refs: list[str]
    value: str | None = None
    package: str | None = None
    mpn: str | None = None
    manufacturer: str | None = None
    provider: str | None = None
    provider_part_id: str | None = None
    stock: int | None = None
    unit_price_usd: float | None = None
    extended_price_usd: float | None = None
    is_jlcpcb_basic: bool | None = None
    datasheet_url: str | None = None
    symbol_path: str | None = None
    footprint_path: str | None = None
    notes: list[str] = Field(default_factory=list)

class BomReport(BaseModel):
    board_path: str
    quantity: int
    line_items: list[BomLineItem] = Field(default_factory=list)
    subtotal_usd: float = 0.0
    extended_usd: float = 0.0
    assembly_setup_usd: float = 0.0
    total_usd: float = 0.0
    missing: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    extended_refs: list[str] = Field(default_factory=list)
    generated_at: str

def get_footprint_properties(pcb_path: Path) -> dict[str, dict[str, str]]:
    text = pcb_path.read_text(encoding="utf-8")
    root = parse_sexpression(text)
    fp_props = {}
    for fp_node in children(root, "footprint"):
        props = {}
        ref = None
        for prop_node in children(fp_node, "property"):
            a = atoms(prop_node)
            if len(a) >= 2:
                name = a[0]
                val = a[1]
                props[name.lower()] = val
                if name == "Reference":
                    ref = val
        if ref:
            fp_props[ref] = props
    return fp_props

def generate_bom(
    pcb_path: Path,
    quantity: int = 1,
    prefer_jlcpcb: bool = True,
    cache_only: bool = False,
    strict: bool = False,
    library_root: Path | None = None,
) -> BomReport:
    circuit = read_file(pcb_path)
    
    if not circuit.board or not circuit.board.footprints:
        return BomReport(
            board_path=str(pcb_path),
            quantity=quantity,
            generated_at=datetime.now(UTC).isoformat(),
            warnings=["No footprints found in board"]
        )

    fp_props = get_footprint_properties(pcb_path)
    
    # 1. MPN Resolution & Initial Grouping
    mpn_keys = {"mpn", "manufacturer_part_number", "mfr part number", "part number"}
    lcsc_keys = {"lcsc", "lcsc part"}
    
    # groups: dict keyed by MPN or (value, package, ref_prefix)
    grouped_items: dict[str | tuple, list[dict]] = defaultdict(list)
    
    for fp in circuit.board.footprints:
        ref = fp.reference.value if fp.reference else None
        if not ref:
            continue
            
        val = fp.value.value if fp.value else None
        props = fp_props.get(ref, {})
        
        mpn = None
        lcsc_code = None
        
        for k, v in props.items():
            if k in lcsc_keys and v.startswith("C"):
                lcsc_code = v
            if k in mpn_keys and v:
                mpn = v
                
        package = _normalize_package(fp.library_id.value if fp.library_id else None)
        
        ref_prefix = ref.rstrip("0123456789")
        
        item = {
            "ref": ref,
            "value": val,
            "package": package,
            "mpn": mpn,
            "lcsc_code": lcsc_code,
            "is_passive": False
        }
        
        if mpn:
            grouped_items[mpn].append(item)
        elif lcsc_code:
            grouped_items[f"lcsc_{lcsc_code}"].append(item)
        elif ref_prefix in {"R", "C", "L"} and val and package:
            item["is_passive"] = True
            grouped_items[(val, package, ref_prefix)].append(item)
        elif val and package:
            grouped_items[(val, package, ref_prefix)].append(item)
        else:
            grouped_items[f"missing_{ref}"].append(item)
            
    # 2. Pricing and Reporting
    line_items: list[BomLineItem] = []
    missing = []
    warnings = []
    
    lib_index = None
    if library_root:
        from src.library.manager import LibraryIndex
        try:
            lib_index = LibraryIndex(library_root / "index.db")
        except Exception as e:
            logger.warning(f"Could not load library index: {e}")

    
    for key, items in grouped_items.items():
        refs = sorted(i["ref"] for i in items)
        first = items[0]
        val = first["value"]
        package = first["package"]
        mpn = first["mpn"]
        lcsc_code = first["lcsc_code"]
        is_passive = first["is_passive"]
        notes = []
        
        item_qty = len(refs)
        total_qty = item_qty * quantity
        
        candidate: PartCandidate | None = None
        
        if cache_only:
            from src.sourcing.cache import get_default_cache
            from src.sourcing.aggregator import get_default_aggregator
            aggregator = get_default_aggregator()
            for provider in aggregator.get_configured_providers().values():
                provider.cache = get_default_cache()
                provider.http_client = None # Force offline
                
        if mpn:
            candidates = find_part_by_mpn(mpn)
            exact_matches = [c for c in candidates if c.mpn.lower() == mpn.lower()]
            if exact_matches:
                if prefer_jlcpcb:
                    basic = [c for c in exact_matches if c.is_jlcpcb_basic]
                    if basic:
                        candidate = max(basic, key=lambda c: c.stock)
                
                if not candidate:
                    in_stock = [c for c in exact_matches if c.stock > 0]
                    if in_stock:
                        candidate = min(in_stock, key=lambda c: min((b.unit_price_usd for b in c.price_breaks), default=float("inf")))
                    else:
                        candidate = exact_matches[0]
            else:
                # No exact match, fallback to value+package
                if val and package:
                    query = PartSearchQuery(keywords=f"{val} {package}", max_results=20)
                    candidate = select_best_part(query, prefer_jlcpcb_basic=prefer_jlcpcb)
                    notes.append(f"No exact MPN match for {mpn}; used closest value+package result")

        elif lcsc_code:
            from src.sourcing.lcsc import LcscClient
            from src.sourcing.cache import get_default_cache
            from src.sourcing.base import SourcingError
            client = LcscClient(cache=get_default_cache() if cache_only else None)
            if cache_only:
                client.http_client = None
            try:
                candidate = client.get_part(lcsc_code)
            except Exception as exc:
                if strict:
                    raise SourcingError(f"Distributor lookup failed for LCSC code '{lcsc_code}': {exc}") from exc
                logger.warning(f"Could not load LCSC part {lcsc_code}: {exc}")
                
        elif not candidate and val and package:
            # Fallback heuristic search
            query = PartSearchQuery(keywords=f"{val} {package}", max_results=20)
            candidate = select_best_part(query, prefer_jlcpcb_basic=prefer_jlcpcb)
            notes.append("MPN inferred from value+package; verify before ordering.")
                
        if not candidate:
            missing.extend(refs)
            line_items.append(BomLineItem(
                refs=refs,
                value=val,
                package=package,
                notes=notes
            ))
            continue
            
        # Out-of-stock check
        if candidate.stock < total_qty:
            warn_msg = f"{','.join(refs)}: {candidate.mpn} has stock {candidate.stock} (requested {total_qty})"
            warnings.append(warn_msg)
            
            # Find alternative
            search_key = mpn or candidate.mpn
            alt_res = search_all(PartSearchQuery(keywords=search_key, max_results=10))
            alt_candidates = []
            for res in alt_res.values():
                for c in res.results:
                    c_pkg = _normalize_package(c.package_code)
                    if c.stock >= total_qty and c_pkg == package and c.mpn != candidate.mpn:
                        alt_candidates.append(c)
            if alt_candidates:
                alt = sorted(alt_candidates, key=lambda c: (min((b.unit_price_usd for b in c.price_breaks), default=float("inf"))))[0]
                alt_price = min((b.unit_price_usd for b in alt.price_breaks), default=0.0)
                notes.append(f"Alternative: {alt.mpn} (stock: {alt.stock}, price: ${alt_price:.4f})")

        # Quantity breaks
        unit_price = None
        if candidate.price_breaks:
            valid_breaks = [b for b in candidate.price_breaks if b.quantity <= total_qty]
            if valid_breaks:
                best_break = max(valid_breaks, key=lambda b: b.quantity)
                unit_price = best_break.unit_price_usd
            else:
                unit_price = candidate.price_breaks[0].unit_price_usd
                
        extended_price = unit_price * total_qty if unit_price is not None else None
        
        line_item = BomLineItem(
            refs=refs,
            value=val,
            package=package,
            mpn=candidate.mpn,
            manufacturer=candidate.manufacturer,
            provider=candidate.provider,
            provider_part_id=candidate.provider_part_id,
            stock=candidate.stock,
            unit_price_usd=unit_price,
            extended_price_usd=extended_price,
            is_jlcpcb_basic=candidate.is_jlcpcb_basic,
            datasheet_url=candidate.datasheet_url,
            notes=notes
        )
        
        if lib_index and candidate.mpn:
            entry = lib_index.get(candidate.mpn)
            if entry:
                line_item.symbol_path = entry.symbol_path
                line_item.footprint_path = entry.footprint_path
                
        line_items.append(line_item)

    subtotal_usd = sum(item.extended_price_usd for item in line_items if item.extended_price_usd)
    
    assembly_setup_usd = 0.0
    extended_refs = []
    for item in line_items:
        if item.is_jlcpcb_basic is False:
            extended_refs.extend(item.refs)
            
    if extended_refs:
        # Assuming $3 setup fee flat if any extended, but wait! The prompt says:
        # "when setup fee > 0, no indication of which Extended parts triggered it"
        # "assembly_setup_usd roughly (JLCPCB charges ~$3 per Extended part type)"
        # So it's 3.0 per line item that is extended. Wait, prompt 11 said: "roughly (JLCPCB charges ~$3 per Extended part type); if all are Basic, assembly_setup_usd = 0". So `assembly_setup_usd = len([i for i in line_items if i.is_jlcpcb_basic is False]) * 3.0`.
        # Let's check prompt 11. "assembly_setup_usd roughly (JLCPCB charges ~$3 per Extended part type)"
        extended_types = sum(1 for item in line_items if item.is_jlcpcb_basic is False)
        assembly_setup_usd = 3.0 * extended_types

        
    total_usd = subtotal_usd + assembly_setup_usd
    
    return BomReport(
        board_path=str(pcb_path),
        quantity=quantity,
        line_items=line_items,
        subtotal_usd=subtotal_usd,
        extended_usd=subtotal_usd,
        assembly_setup_usd=assembly_setup_usd,
        total_usd=total_usd,
        missing=missing,
        warnings=warnings,
        extended_refs=extended_refs,
        generated_at=datetime.now(UTC).isoformat()
    )
