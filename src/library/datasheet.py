import logging
from pathlib import Path
from typing import Callable

import httpx

from src.sourcing.aggregator import find_part_by_mpn
from src.sourcing.base import SourcingError
from src.sourcing.identity import exact_mpn_candidates, mpn_key, unambiguous_mpn_candidates
from src.sourcing.lcsc import LcscClient
from src.sourcing.types import PartCandidate


def acquire_datasheet(mpn: str, library_root: Path, lcsc_code: str | None = None, verbose_print: Callable[[str], None] = lambda x: None, *, expected_candidate: PartCandidate | None = None) -> Path | None:
    """Return a local document or download from compatible exact catalog offers.

    Existing files are preserved without verification. Fresh conflicting/incomplete
    identities return None before HTTP, or raise SourcingError when an acquisition
    supplies expected_candidate. expected_candidate constrains a fresh lookup
    to the acquisition caller's selected identity. Invalid MPNs raise ValueError.
    This does not verify document revision, applicability, or component qualification.
    """
    mpn_key(mpn)
    safe_mpn = mpn.replace("/", "_").replace("\\", "_").replace(":", "_").replace(" ", "_")
    out_dir = library_root / "datasheets"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{safe_mpn}.pdf"

    if out_path.exists():
        return out_path

    candidates = []
    if lcsc_code:
        try:
            part = LcscClient().get_part(lcsc_code)
            if part:
                candidates.extend(exact_mpn_candidates(mpn, [part]))
        except Exception as exc:
            logging.warning("Failed to get part from LCSC for %s: %s", lcsc_code, exc)

    candidates.extend(find_part_by_mpn(mpn))
    if expected_candidate is not None:
        if not exact_mpn_candidates(mpn, [expected_candidate]):
            raise SourcingError(f"Selected candidate MPN does not match {mpn}; resolve the identity before acquisition.")
        candidates.insert(0, expected_candidate)
    try:
        exact = unambiguous_mpn_candidates(mpn, candidates)
    except SourcingError as exc:
        if expected_candidate is not None:
            raise
        logging.warning("Datasheet lookup refused: %s", exc)
        return None

    urls = []
    for candidate in exact:
        if candidate.datasheet_url and candidate.datasheet_url not in urls:
            urls.append(candidate.datasheet_url)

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
