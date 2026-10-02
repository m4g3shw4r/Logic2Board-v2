"""EasyEDA schematic symbol and PCB footprint fetching client.

Queries the unauthenticated EasyEDA public API using an LCSC part number
to retrieve symbol and footprint JSON structures.
"""

from __future__ import annotations

import json
from typing import Any

import httpx

from src.sourcing.cache import (
    TTL_PART_DETAIL,
    SourcingCache,
    get_default_cache,
)
from src.sourcing.types import EasyedaComponent

EASYEDA_API_URL = "https://easyeda.com/api/products/{code}/components?version=6.5.44"
DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Referer": "https://easyeda.com/",
}


def _ensure_dict(val: Any) -> dict[str, Any]:
    """Parse JSON string into dict if needed."""
    if isinstance(val, dict):
        return val
    if isinstance(val, str):
        try:
            parsed = json.loads(val)
            if isinstance(parsed, dict):
                return parsed
        except Exception:
            return {}
    return {}


def fetch_easyeda_component(
    lcsc_code: str,
    cache: SourcingCache | None = None,
    http_client: httpx.Client | None = None,
) -> EasyedaComponent:
    """Fetch raw EasyEDA symbol and footprint data for an LCSC part number.

    Args:
        lcsc_code: LCSC part code (e.g. C25804)
        cache: Optional SourcingCache instance
        http_client: Optional httpx.Client instance

    Returns:
        EasyedaComponent instance containing parsed symbol and footprint dicts.
    """
    code = lcsc_code.strip()
    c = cache or get_default_cache()

    # Check cache first (using provider "easyeda")
    cached = c.get_cached("easyeda", code, is_search=False)
    if cached is not None:
        return _build_easyeda_component(code, cached)

    client = http_client or httpx.Client(
        timeout=10.0,
        follow_redirects=True,
        headers=DEFAULT_HEADERS,
    )

    url = EASYEDA_API_URL.format(code=code)
    try:
        resp = client.get(url)
        resp.raise_for_status()
        raw_response = resp.json()
    except Exception as exc:
        raise RuntimeError(f"EasyEDA component fetch failed for '{code}': {exc}") from exc

    # Cache raw response
    c.set_cached("easyeda", code, raw_response, ttl=TTL_PART_DETAIL, is_search=False)

    return _build_easyeda_component(code, raw_response)


def _build_easyeda_component(code: str, raw_response: dict[str, Any]) -> EasyedaComponent:
    """Extract symbol, footprint, and 3D model reference from EasyEDA response."""
    result = raw_response.get("result") or {}
    if not isinstance(result, dict):
        result = {}

    symbol_json = _ensure_dict(result.get("dataStr"))

    pkg_detail = result.get("packageDetail")
    footprint_json: dict[str, Any] = {}
    model_3d: str | None = None

    if isinstance(pkg_detail, dict):
        footprint_json = _ensure_dict(pkg_detail.get("dataStr"))
        # Check head.c_para for 3DModel
        c_para = footprint_json.get("head", {}).get("c_para", {})
        if isinstance(c_para, dict):
            model_3d = c_para.get("3DModel")
        if not model_3d:
            model_3d = pkg_detail.get("3DModel") or pkg_detail.get("model_3d")

    if not model_3d and isinstance(symbol_json.get("head", {}).get("c_para"), dict):
        model_3d = symbol_json["head"]["c_para"].get("3DModel")

    return EasyedaComponent(
        lcsc_code=code,
        symbol_json=symbol_json,
        footprint_json=footprint_json,
        model_3d_url=str(model_3d) if model_3d else None,
        raw_response=raw_response,
    )
