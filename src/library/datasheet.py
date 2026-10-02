import httpx
from pathlib import Path
from src.sourcing.lcsc import LcscClient
from src.sourcing.aggregator import find_part_by_mpn

def acquire_datasheet(mpn: str, library_root: Path, lcsc_code: str | None = None) -> Path | None:
    safe_mpn = mpn.replace("/", "_").replace("\\", "_").replace(":", "_").replace(" ", "_")
    out_dir = library_root / "datasheets"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{safe_mpn}.pdf"

    if out_path.exists():
        return out_path

    url = None

    if lcsc_code:
        try:
            client = LcscClient()
            part = client.get_part(lcsc_code)
            if part and part.datasheet_url:
                url = part.datasheet_url
        except Exception:
            pass

    if not url:
        candidates = find_part_by_mpn(mpn)
        for c in candidates:
            if c.datasheet_url:
                url = c.datasheet_url
                break

    if not url:
        return None

    try:
        # httpx handles redirects by default if follow_redirects=True
        with httpx.Client(follow_redirects=True, timeout=10.0) as client:
            resp = client.get(url)
            resp.raise_for_status()
            
            content = resp.content
            if not content.startswith(b"%PDF-"):
                # Not a valid PDF
                return None
                
            out_path.write_bytes(content)
            return out_path
    except Exception:
        return None
