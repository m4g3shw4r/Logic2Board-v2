"""Mouser Electronics sourcing client.

Authenticates via MOUSER_API_KEY environment variable.
Enforces 10 requests/minute rate limit, persistent caching, and robust error handling.
"""

from __future__ import annotations

import os
import re
import time
from typing import Any
import httpx

from src.sourcing.base import (
    MouserApiError,
    PartSource,
    ProviderNotConfiguredError,
    RateLimiter,
)
from src.sourcing.cache import (
    TTL_PART_DETAIL,
    TTL_STOCK_PRICING,
    SourcingCache,
    get_default_cache,
    hash_search_query,
)
from src.sourcing.types import (
    PartAttribute,
    PartCandidate,
    PartDetail,
    PartSearchQuery,
    PartSearchResult,
    PriceBreak,
)

MOUSER_KEYWORD_URL = "https://api.mouser.com/api/v1/search/keyword"
MOUSER_PART_URL = "https://api.mouser.com/api/v1/search/partnumber"


def _parse_stock(item: dict[str, Any]) -> int:
    """Parse integer stock from Mouser availability fields."""
    stock_val = item.get("AvailabilityInStock")
    if stock_val is not None:
        try:
            return max(0, int(stock_val))
        except (ValueError, TypeError):
            pass
    avail_str = str(item.get("Availability") or "")
    digits = re.findall(r"\d+", avail_str.replace(",", ""))
    if digits:
        return int(digits[0])
    return 0


def _parse_price(val: Any) -> float | None:
    """Extract numeric USD price from string like '$0.12' or float."""
    if val is None:
        return None
    if isinstance(val, (int, float)):
        return float(val)
    cleaned = re.sub(r"[^\d.]", "", str(val))
    try:
        return float(cleaned)
    except ValueError:
        return None


def _parse_price_breaks(breaks_raw: list[dict[str, Any]] | None) -> list[PriceBreak]:
    """Parse Mouser PriceBreaks list."""
    if not breaks_raw:
        return []
    breaks: list[PriceBreak] = []
    for b in breaks_raw:
        qty = int(b.get("Quantity", 1))
        price = _parse_price(b.get("Price"))
        if price is not None and qty >= 1:
            breaks.append(PriceBreak(quantity=qty, unit_price_usd=price))
    breaks.sort(key=lambda x: x.quantity)
    return breaks


def _normalize_lifecycle(status: str | None) -> str:
    """Normalize distributor lifecycle strings to standard enum."""
    if not status:
        return "unknown"
    s = status.lower()
    if "active" in s or "new" in s:
        return "active"
    if "nrnd" in s or "not recommended" in s:
        return "nrnd"
    if "obsolete" in s or "end of life" in s or "eol" in s:
        return "obsolete"
    return "unknown"


class MouserClient(PartSource):
    """Client for querying the Mouser Search API v1."""

    name = "mouser"

    def __init__(
        self,
        api_key: str | None = None,
        cache: SourcingCache | None = None,
        http_client: httpx.Client | None = None,
        rate_limiter: RateLimiter | None = None,
    ) -> None:
        self.api_key = api_key or os.environ.get("MOUSER_API_KEY")
        self.cache = cache or get_default_cache()
        self.http_client = http_client or httpx.Client(timeout=10.0)
        # Mouser free tier rate limit: 10 requests per minute
        self.rate_limiter = rate_limiter or RateLimiter(requests_per_second=10.0 / 60.0)

    def is_configured(self) -> bool:
        """Return True if MOUSER_API_KEY is present."""
        return bool(self.api_key and self.api_key.strip())

    def search(self, query: PartSearchQuery) -> PartSearchResult:
        """Search Mouser catalog by keyword."""
        self.check_configured()
        t0 = time.perf_counter()

        query_hash = hash_search_query(query)
        cached_data = self.cache.get_cached(self.name, query_hash, is_search=True)

        if cached_data is not None and isinstance(cached_data, dict):
            # Verify cached data does not contain errors
            if not cached_data.get("Errors"):
                search_results = cached_data.get("SearchResults")
                if isinstance(search_results, dict):
                    candidates = self._parse_parts(search_results.get("Parts") or [], query)
                    elapsed_ms = int((time.perf_counter() - t0) * 1000)
                    return PartSearchResult(
                        provider=self.name,
                        results=candidates,
                        query_time_ms=elapsed_ms,
                    )

        self.rate_limiter.acquire()
        url = f"{MOUSER_KEYWORD_URL}?apiKey={self.api_key}"
        payload = {
            "SearchByKeywordRequest": {
                "keyword": query.keywords,
                "records": min(query.max_results, 50),
                "startingRecord": 0,
            }
        }

        try:
            resp = self.http_client.post(url, json=payload)
            resp.raise_for_status()
            raw_json = resp.json()
        except MouserApiError:
            raise
        except Exception as exc:
            raise RuntimeError(f"Mouser search failed for query '{query.keywords}': {exc}") from exc

        # 1. Check for API-level errors
        errors = raw_json.get("Errors") if isinstance(raw_json, dict) else None
        if errors and isinstance(errors, list) and len(errors) > 0:
            raise MouserApiError(errors)

        # 2. Defensive check for null or missing SearchResults
        search_results = raw_json.get("SearchResults") if isinstance(raw_json, dict) else None
        if search_results is None or not isinstance(search_results, dict):
            elapsed_ms = int((time.perf_counter() - t0) * 1000)
            return PartSearchResult(
                provider=self.name,
                results=[],
                query_time_ms=elapsed_ms,
            )

        # 3. Parse candidates
        parts_list = search_results.get("Parts") or []
        candidates = self._parse_parts(parts_list, query)

        # 4. Only cache successful, non-error responses
        self.cache.set_cached(self.name, query_hash, raw_json, ttl=TTL_STOCK_PRICING, is_search=True)
        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        return PartSearchResult(
            provider=self.name,
            results=candidates,
            query_time_ms=elapsed_ms,
        )

    def get_part(self, provider_part_id: str) -> PartDetail:
        """Fetch part details by Mouser part number."""
        self.check_configured()
        part_id = provider_part_id.strip()

        cached_data = self.cache.get_cached(self.name, part_id, is_search=False)
        if cached_data is not None and isinstance(cached_data, dict):
            if not cached_data.get("Errors"):
                return self._build_part_detail(cached_data)

        self.rate_limiter.acquire()
        url = f"{MOUSER_PART_URL}?apiKey={self.api_key}"
        payload = {
            "SearchByPartNumberRequest": {
                "mouserPartNumber": part_id,
                "partSearchOptions": "Exact",
            }
        }

        try:
            resp = self.http_client.post(url, json=payload)
            resp.raise_for_status()
            raw_json = resp.json()
        except MouserApiError:
            raise
        except Exception as exc:
            raise RuntimeError(f"Mouser part detail failed for '{part_id}': {exc}") from exc

        # Check errors
        errors = raw_json.get("Errors") if isinstance(raw_json, dict) else None
        if errors and isinstance(errors, list) and len(errors) > 0:
            raise MouserApiError(errors)

        search_results = raw_json.get("SearchResults") if isinstance(raw_json, dict) else None
        parts = search_results.get("Parts") if isinstance(search_results, dict) else []
        if not parts:
            # Fallback to keyword search
            self.rate_limiter.acquire()
            kw_url = f"{MOUSER_KEYWORD_URL}?apiKey={self.api_key}"
            kw_payload = {
                "SearchByKeywordRequest": {
                    "keyword": part_id,
                    "records": 5,
                    "startingRecord": 0,
                }
            }
            resp = self.http_client.post(kw_url, json=kw_payload)
            resp.raise_for_status()
            raw_json = resp.json()

            kw_errors = raw_json.get("Errors") if isinstance(raw_json, dict) else None
            if kw_errors and isinstance(kw_errors, list) and len(kw_errors) > 0:
                raise MouserApiError(kw_errors)

            kw_search_results = raw_json.get("SearchResults") if isinstance(raw_json, dict) else None
            parts = kw_search_results.get("Parts") if isinstance(kw_search_results, dict) else []

        if not parts:
            raise ValueError(f"No Mouser part found matching '{part_id}'")

        target_part = parts[0]
        detail = self._build_part_detail(target_part)
        # Only cache on success
        self.cache.set_cached(self.name, part_id, target_part, ttl=TTL_PART_DETAIL, is_search=False)
        return detail

    def _parse_parts(
        self,
        parts_list: list[dict[str, Any]],
        query: PartSearchQuery,
    ) -> list[PartCandidate]:
        """Convert Mouser Parts array into PartCandidate objects."""
        candidates: list[PartCandidate] = []
        for p in parts_list:
            part_id = p.get("MouserPartNumber")
            mpn = p.get("ManufacturerPartNumber") or part_id
            mfr = p.get("Manufacturer") or "Unknown"
            if not part_id or not mpn:
                continue

            stock = _parse_stock(p)
            if query.min_stock > 0 and stock < query.min_stock:
                continue

            price_breaks = _parse_price_breaks(p.get("PriceBreaks"))
            desc = p.get("Description") or ""
            datasheet = p.get("DataSheetUrl")
            lifecycle = _normalize_lifecycle(p.get("LifecycleStatus"))

            # Parameters from ProductAttributes
            params: dict[str, str] = {}
            for attr in p.get("ProductAttributes") or []:
                name = attr.get("AttributeName")
                val = attr.get("AttributeValue")
                if name and val:
                    params[str(name).strip()] = str(val).strip()

            candidate = PartCandidate(
                provider=self.name,
                provider_part_id=part_id,
                mpn=mpn,
                manufacturer=mfr,
                description=desc,
                package_code=params.get("Package / Case", ""),
                package_pin_count=None,
                stock=stock,
                minimum_order_qty=int(p.get("Min") or 1),
                price_breaks=price_breaks,
                datasheet_url=datasheet,
                lifecycle_status=lifecycle,
                parameters=params,
                is_jlcpcb_basic=None,
            )
            candidates.append(candidate)
            if len(candidates) >= query.max_results:
                break

        return candidates

    def _build_part_detail(self, part_data: dict[str, Any]) -> PartDetail:
        """Convert Mouser Part dictionary into PartDetail."""
        part_id = part_data.get("MouserPartNumber") or ""
        mpn = part_data.get("ManufacturerPartNumber") or part_id
        mfr = part_data.get("Manufacturer") or "Unknown"
        desc = part_data.get("Description") or ""
        stock = _parse_stock(part_data)
        price_breaks = _parse_price_breaks(part_data.get("PriceBreaks"))
        datasheet = part_data.get("DataSheetUrl")
        lifecycle = _normalize_lifecycle(part_data.get("LifecycleStatus"))
        image_url = part_data.get("ImagePath")

        params: dict[str, str] = {}
        attributes: list[PartAttribute] = []
        for attr in part_data.get("ProductAttributes") or []:
            name = attr.get("AttributeName")
            val = attr.get("AttributeValue")
            if name and val:
                s_name = str(name).strip()
                s_val = str(val).strip()
                params[s_name] = s_val
                attributes.append(PartAttribute(name=s_name, value=s_val, unit=None))

        compliance: list[str] = []
        rohs = part_data.get("ROHSStatus")
        if rohs and "rohs" in str(rohs).lower():
            compliance.append("RoHS")

        return PartDetail(
            provider=self.name,
            provider_part_id=part_id,
            mpn=mpn,
            manufacturer=mfr,
            description=desc,
            package_code=params.get("Package / Case", ""),
            package_pin_count=None,
            stock=stock,
            minimum_order_qty=int(part_data.get("Min") or 1),
            price_breaks=price_breaks,
            datasheet_url=datasheet,
            lifecycle_status=lifecycle,
            parameters=params,
            is_jlcpcb_basic=None,
            attributes=attributes,
            image_url=image_url,
            compliance=compliance,
        )
