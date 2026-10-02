import httpx
import logging
from pathlib import Path
from src.sourcing.lcsc import LcscClient
from src.sourcing.aggregator import find_part_by_mpn

from typing import Callable

def acquire_datasheet(mpn: str, library_root: Path, lcsc_code: str | None = None, verbose_print: Callable[[str], None] = lambda x: None) -> Path | None:
    safe_mpn = mpn.replace("/", "_").replace("\\", "_").replace(":", "_").replace(" ", "_")
    out_dir = library_root / "datasheets"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{safe_mpn}.pdf"

    if out_path.exists():
        return out_path

    urls = []

    if lcsc_code:
        try:
            client = LcscClient()
            part = client.get_part(lcsc_code)
            if part and part.datasheet_url:
                urls.append(part.datasheet_url)
        except Exception as exc:
            logging.warning("Failed to get part from LCSC for %s: %s", lcsc_code, exc)

    candidates = find_part_by_mpn(mpn)
    for c in candidates:
        if c.datasheet_url and c.datasheet_url not in urls:
            urls.append(c.datasheet_url)

    urls = urls[:3]

    if not urls:
        return None

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Accept": "application/pdf,*/*;q=0.8",
        "Referer": "https://www.lcsc.com/"
    }

    for url in urls:
        try:
            with httpx.Client(follow_redirects=True, timeout=10.0, headers=headers) as client:
                resp = client.get(url)
                resp.raise_for_status()
                verbose_print(f"Fetching datasheet from {url} ... {resp.status_code} {resp.reason_phrase}, content-type={resp.headers.get('content-type')}")
                
                content = resp.content
                if not content.startswith(b"%PDF-"):
                    logging.warning("Non-PDF response from %s: status=%s content_type=%s preview=%r", url, resp.status_code, resp.headers.get("content-type"), content[:100])
                    verbose_print(f"Non-PDF response from {url}: status={resp.status_code}")
                    continue
                    
                out_path.write_bytes(content)
                verbose_print(f"Saved {out_path} ({len(content) / 1024 / 1024:.1f} MB)")
                return out_path
        except Exception as exc:
            logging.warning("Datasheet download failed for %s at %s: %s", mpn, url, exc)
            verbose_print(f"Datasheet download failed for {mpn} at {url}: {exc}")

    return None
