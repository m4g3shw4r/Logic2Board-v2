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

logger = logging.getLogger(__name__)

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
                
        # LCSC code takes precedence for resolution if MPN is not directly a C-code?
        # Actually if we have LCSC code, it acts like MPN for lookup.
        resolved_mpn = mpn
        if lcsc_code:
            resolved_mpn = lcsc_code
            
        package = fp.library_id.value.split(":")[-1] if fp.library_id and fp.library_id.value else None
        
        ref_prefix = ref.rstrip("0123456789")
        
        item = {
            "ref": ref,
            "value": val,
            "package": package,
            "mpn": resolved_mpn,
            "is_fallback": False,
            "is_passive": False
        }
        
        if resolved_mpn:
            grouped_items[resolved_mpn].append(item)
        elif ref_prefix in {"R", "C", "L"} and val and package:
            item["is_passive"] = True
            grouped_items[(val, package, ref_prefix)].append(item)
        elif val and package:
            item["is_fallback"] = True
            grouped_items[(val, package, ref_prefix)].append(item)
        else:
            # Cannot group without MPN or Value+Package
            grouped_items[f"missing_{ref}"].append(item)
            
    # 2. Pricing and Reporting
    line_items: list[BomLineItem] = []
    missing = []
    warnings = []
    
    for key, items in grouped_items.items():
        refs = sorted(i["ref"] for i in items)
        first = items[0]
        val = first["value"]
        package = first["package"]
        mpn = first["mpn"]
        is_fallback = first["is_fallback"]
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
            # Query by MPN
            candidates = find_part_by_mpn(mpn)
            if candidates:
                # Select best based on preference
                if prefer_jlcpcb:
                    basic = [c for c in candidates if c.is_jlcpcb_basic]
                    if basic:
                        candidate = max(basic, key=lambda c: c.stock)
                
                if not candidate:
                    in_stock = [c for c in candidates if c.stock > 0]
                    if in_stock:
                        candidate = min(in_stock, key=lambda c: min((b.unit_price_usd for b in c.price_breaks), default=float("inf")))
                    else:
                        candidate = candidates[0]
        elif val and package:
            # Fallback heuristic search
            query = PartSearchQuery(
                keywords=f"{val} {package}",
                max_results=20
            )
            candidate = select_best_part(query, prefer_jlcpcb_basic=prefer_jlcpcb)
            if is_fallback:
                notes.append("MPN inferred from value+package; verify before ordering.")
                
        if not candidate:
            missing.extend(refs)
            if strict:
                pass # Will handle strict flag later
            line_items.append(BomLineItem(
                refs=refs,
                value=val,
                package=package,
                notes=notes
            ))
            continue
            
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
        
        line_items.append(BomLineItem(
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
        ))

    subtotal_usd = sum(item.extended_price_usd for item in line_items if item.extended_price_usd)
    
    assembly_setup_usd = 0.0
    has_extended = any(item.is_jlcpcb_basic is False for item in line_items)
    if has_extended:
        assembly_setup_usd = 3.0
        
    total_usd = subtotal_usd + assembly_setup_usd
    
    return BomReport(
        board_path=str(pcb_path),
        quantity=quantity,
        line_items=line_items,
        subtotal_usd=subtotal_usd,
        extended_usd=subtotal_usd,  # Per prompt "extended_usd" means total of extended prices
        assembly_setup_usd=assembly_setup_usd,
        total_usd=total_usd,
        missing=missing,
        warnings=warnings,
        generated_at=datetime.now(UTC).isoformat()
    )
