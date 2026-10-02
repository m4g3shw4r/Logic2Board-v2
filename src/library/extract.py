import re
from pathlib import Path
from typing import Literal
from pydantic import BaseModel, Field

class PinDef(BaseModel):
    number: str
    name: str
    type: Literal["input", "output", "bidirectional", "power", "ground", "passive", "no_connect", "unknown"]
    description: str | None = None

class DatasheetData(BaseModel):
    mpn: str | None = None
    pin_table: list[PinDef] | None = None
    package: str | None = None
    package_dimensions_mm: dict[str, float] | None = None
    pin_count: int | None = None
    extraction_confidence: Literal["high", "medium", "low", "none"]
    extraction_notes: list[str] = Field(default_factory=list)

def extract_datasheet_data(pdf_path: Path) -> DatasheetData:
    try:
        import pypdf
    except ImportError:
        return DatasheetData(extraction_confidence="none", extraction_notes=["pypdf not installed"])

    text_pages = []
    try:
        with open(pdf_path, "rb") as f:
            reader = pypdf.PdfReader(f)
            for i in range(len(reader.pages)):
                page = reader.pages[i]
                text = page.extract_text()
                if text:
                    text_pages.append(text)
    except Exception as e:
        return DatasheetData(extraction_confidence="none", extraction_notes=[f"Failed to read PDF: {e}"])

    pin_keywords = ["pin", "pinout", "pin configuration", "pin description", "pin assignment"]
    relevant_pages = []
    
    # 1. Package extraction
    package_candidates = []
    package_pattern = re.compile(r"\b(SOIC|TSSOP|SSOP|QSOP|MSOP|QFN|LQFP|TQFP|DIP|DFN|BGA|LGA|WLCSP|TO|SOD|SOT)[-_]?(\d+)\b", re.IGNORECASE)
    
    for text in text_pages:
        lower_text = text.lower()
        if any(kw in lower_text for kw in pin_keywords):
            relevant_pages.append(text)
        
        matches = package_pattern.findall(text)
        for m in matches:
            package_candidates.append(f"{m[0].upper()}-{m[1]}")
            
    package = package_candidates[0] if package_candidates else None
    if not package:
        # Check SOT-23 and SOT-223 specifically
        if "SOT-23" in text_pages[0]: package = "SOT-23"
        elif "SOT-223" in text_pages[0]: package = "SOT-223"
            
    pin_table = []
    confidence = "none"
    notes = []
    
    def infer_type(name: str) -> str:
        u = name.upper()
        if u in ("VDD", "VCC", "VIN", "VBAT") or u.startswith("V+") or u.startswith("V-") and not u.endswith("IN"):
            return "power"
        if u in ("GND", "VSS", "AGND", "DGND", "PGND", "EP"):
            return "ground"
        if u == "NC" or u == "DNC":
            return "no_connect"
        if "IN" in u and "OUT" not in u and u not in ("VIN",):
            return "input"
        if "OUT" in u:
            return "output"
        if any(x in u for x in ("SDA", "SCL", "DIO", "IO", "RX", "TX", "MISO", "MOSI")):
            return "bidirectional"
        return "unknown"

    # Regex patterns
    pat1 = re.compile(r"^\s*(\d+|[A-Z]\d+)\s+([A-Z][A-Z0-9_/-]+)\s+(I|O|I/O|P|GND|VDD|VCC|NC)\s+(.+)$", re.MULTILINE | re.IGNORECASE)
    pat2 = re.compile(r"^\s*(\d+|[A-Z]\d+)\s+([A-Za-z][A-Za-z0-9_/-]*)\s+(.+)$", re.MULTILINE)
    
    extracted_pins = {}
    
    for text in relevant_pages:
        for m in pat1.finditer(text):
            num, name, t, desc = m.groups()
            if num not in extracted_pins:
                extracted_pins[num] = PinDef(number=num, name=name, type=infer_type(name), description=desc.strip())
                
        if not extracted_pins:
            for m in pat2.finditer(text):
                num, name, desc = m.groups()
                # filter out false positives
                if len(name) > 15 or len(num) > 4:
                    continue
                if num not in extracted_pins:
                    extracted_pins[num] = PinDef(number=num, name=name, type=infer_type(name), description=desc.strip())

    if extracted_pins:
        pin_table = list(extracted_pins.values())
        pin_table.sort(key=lambda p: int(p.number) if p.number.isdigit() else 999)
        
        # Determine pin count from package or max pin number
        max_pin = max((int(p.number) for p in pin_table if p.number.isdigit()), default=len(pin_table))
        pin_count = max_pin
        
        if package and "-" in package:
            try:
                pkg_pins = int(package.split("-")[1])
                pin_count = pkg_pins
            except ValueError:
                pass
                
        ratio = len(pin_table) / pin_count if pin_count > 0 else 0
        if ratio >= 0.8:
            confidence = "high"
        elif ratio >= 0.4:
            confidence = "medium"
            notes.append(f"Found {len(pin_table)} pins, expected {pin_count}.")
        else:
            confidence = "low"
            notes.append(f"Only found {len(pin_table)} pins.")
            
        return DatasheetData(
            pin_table=pin_table,
            package=package,
            pin_count=pin_count,
            extraction_confidence=confidence,
            extraction_notes=notes
        )
        
    return DatasheetData(
        pin_table=None,
        package=package,
        pin_count=int(package.split("-")[1]) if package and "-" in package and package.split("-")[1].isdigit() else None,
        extraction_confidence="none",
        extraction_notes=["No pin table found"]
    )
