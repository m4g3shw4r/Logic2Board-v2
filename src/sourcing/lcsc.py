"""LCSC / JLCPCB sourcing client.

Unauthenticated public API client for querying component stock, pricing,
and specifications from LCSC / JLCPCB.
"""

from __future__ import annotations

import time
from typing import Any
import httpx

from src.sourcing.base import PartSource, RateLimiter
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

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Referer": "https://www.lcsc.com/",
    "Origin": "https://www.lcsc.com",
}

# Endpoints
LCSC_DETAIL_URL = "https://wmsc.lcsc.com/ftps/wm/product/detail"
LCSC_QUERY_LIST_URL = "https://wmsc.lcsc.com/ftps/wm/product/query/list"
LCSC_SEARCH_GLOBAL_URL = "https://wmsc.lcsc.com/wmsc/search/global"


def _parse_price_breaks(price_list: list[dict[str, Any]] | None) -> list[PriceBreak]:
    """Extract standard PriceBreak objects from LCSC productPriceList."""
    if not price_list:
        return []
    breaks: list[PriceBreak] = []
    for item in price_list:
        try:
            qty = int(item.get("ladder", 1))
            # usdPrice can be float or string
            usd = item.get("usdPrice")
            if usd is None:
                usd = item.get("productPrice")
            if usd is not None:
                price = float(usd)
                breaks.append(PriceBreak(quantity=max(1, qty), unit_price_usd=price))
        except (ValueError, TypeError):
            continue
    breaks.sort(key=lambda b: b.quantity)
    return breaks


def _parse_parameters(param_list: list[dict[str, Any]] | None) -> dict[str, str]:
    """Extract key-value parameters from paramVOList."""
    if not param_list:
        return {}
    params: dict[str, str] = {}
    for p in param_list:
        name = p.get("paramNameEn") or p.get("paramName")
        val = p.get("paramValueEn") or p.get("paramValue")
        if name and val is not None:
            params[str(name).strip()] = str(val).strip()
    return params


def _derive_jlcpcb_basic(item: dict[str, Any]) -> bool | None:
    """Heuristic determination of JLCPCB Basic vs. Extended component status.

    LCSC's public API does not provide a definitive JLCPCB Basic/Extended boolean
    on all endpoints. JLCPCB separates parts into 'Basic' (no feeder setup fee)
    and 'Extended' (setup fee per feeder). LCSC exposes related proxy flags
    such as `isHot`, `isHotSale`, and `isBasic`.

    Note: This is an empirical heuristic and flagged as an open question for Phase 7.
    """
    if "isBasic" in item and item["isBasic"] is not None:
        return bool(item["isBasic"])
    if "isHotSale" in item and item["isHotSale"] is not None:
        return bool(item["isHotSale"])
    if "isHot" in item and item["isHot"] is not None:
        return bool(item["isHot"])
    return None


class LcscClient(PartSource):
    """Client for querying LCSC / JLCPCB catalog without authentication."""

    name = "lcsc"

    def __init__(
        self,
        cache: SourcingCache | None = None,
        http_client: httpx.Client | None = None,
        rate_limiter: RateLimiter | None = None,
    ) -> None:
        self.cache = cache or get_default_cache()
        self.http_client = http_client or httpx.Client(
            timeout=10.0,
            follow_redirects=True,
            headers=DEFAULT_HEADERS,
        )
        # Limit to 5 requests per second max
        self.rate_limiter = rate_limiter or RateLimiter(requests_per_second=5.0)

    def is_configured(self) -> bool:
        """LCSC requires no authentication keys."""
        return True

    def search(self, query: PartSearchQuery) -> PartSearchResult:
        """Search LCSC catalog by keyword or part number."""
        self.check_configured()
        t0 = time.perf_counter()

        query_hash = hash_search_query(query)
        cached_data = self.cache.get_cached(self.name, query_hash, is_search=True)

        if cached_data is not None:
            candidates = self._parse_search_response(cached_data, query)
            elapsed_ms = int((time.perf_counter() - t0) * 1000)
            return PartSearchResult(
                provider=self.name,
                results=candidates,
                query_time_ms=elapsed_ms,
            )

        # Rate limit before outgoing HTTP request
        self.rate_limiter.acquire()

        # Primary search endpoint: POST /ftps/wm/product/query/list
        post_payload = {
            "keyword": query.keywords,
            "currentPage": 1,
            "pageSize": min(query.max_results * 2, 50),
        }

        try:
            resp = self.http_client.post(LCSC_QUERY_LIST_URL, json=post_payload)
            if resp.status_code == 200:
                raw_json = resp.json()
            else:
                # Fallback to legacy GET wmsc/search/global
                self.rate_limiter.acquire()
                get_url = f"{LCSC_SEARCH_GLOBAL_URL}?keyword={query.keywords}&currentPage=1&pageSize={query.max_results}"
                fallback_resp = self.http_client.get(get_url)
                fallback_resp.raise_for_status()
                raw_json = fallback_resp.json()
        except Exception as exc:
            # Check fallback if post raised
            try:
                self.rate_limiter.acquire()
                get_url = f"{LCSC_SEARCH_GLOBAL_URL}?keyword={query.keywords}&currentPage=1&pageSize={query.max_results}"
                fallback_resp = self.http_client.get(get_url)
                fallback_resp.raise_for_status()
                raw_json = fallback_resp.json()
            except Exception:
                raise RuntimeError(f"LCSC search failed for query '{query.keywords}': {exc}") from exc

        # Cache response
        self.cache.set_cached(
            self.name,
            query_hash,
            raw_json,
            ttl=TTL_STOCK_PRICING,
            is_search=True,
        )

        candidates = self._parse_search_response(raw_json, query)
        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        return PartSearchResult(
            provider=self.name,
            results=candidates,
            query_time_ms=elapsed_ms,
        )

    def _parse_search_response(
        self,
        raw_json: dict[str, Any],
        query: PartSearchQuery,
    ) -> list[PartCandidate]:
        """Convert raw LCSC search JSON into PartCandidate list."""
        candidates: list[PartCandidate] = []
        result = raw_json.get("result") or {}

        # Look for dataList in result (query/list endpoint)
        items = result.get("dataList") or []
        if not items:
            # Look for productSearchResultVO (search/global endpoint)
            p_res = result.get("productSearchResultVO") or {}
            items = p_res.get("productList") or []

        for item in items:
            code = item.get("productCode")
            mpn = item.get("productModel")
            mfr = item.get("brandNameEn") or item.get("brandName") or "Unknown"
            if not code or not mpn:
                continue

            stock = int(item.get("stockNumber") or item.get("stockSz") or 0)
            if query.min_stock > 0 and stock < query.min_stock:
                continue

            package_code = item.get("encapStandard") or ""
            if query.package and query.package.lower() not in package_code.lower():
                continue

            price_breaks = _parse_price_breaks(item.get("productPriceList"))
            desc = item.get("productIntroEn") or item.get("productDescEn") or ""
            datasheet = item.get("pdfUrl") or item.get("pdfLinkUrl")
            params = _parse_parameters(item.get("paramVOList"))
            min_order = int(item.get("minBuyNumber") or item.get("split") or 1)

            candidate = PartCandidate(
                provider=self.name,
                provider_part_id=code,
                mpn=mpn,
                manufacturer=mfr,
                description=desc,
                package_code=package_code,
                package_pin_count=None,
                stock=stock,
                minimum_order_qty=max(1, min_order),
                price_breaks=price_breaks,
                datasheet_url=datasheet,
                lifecycle_status="active" if stock > 0 else "unknown",
                parameters=params,
                is_jlcpcb_basic=_derive_jlcpcb_basic(item),
            )
            candidates.append(candidate)
            if len(candidates) >= query.max_results:
                break

        return candidates

    def get_part(self, provider_part_id: str) -> PartDetail:
        """Fetch detailed specifications and pricing for an LCSC part code."""
        self.check_configured()
        code = provider_part_id.strip()

        cached_data = self.cache.get_cached(self.name, code, is_search=False)
        if cached_data is not None:
            return self._parse_part_detail(cached_data)

        # Rate limit before outgoing HTTP request
        self.rate_limiter.acquire()

        url = f"{LCSC_DETAIL_URL}?productCode={code}"
        try:
            resp = self.http_client.get(url)
            resp.raise_for_status()
            raw_json = resp.json()
        except Exception as exc:
            raise RuntimeError(f"LCSC part detail fetch failed for '{code}': {exc}") from exc

        # Cache response
        self.cache.set_cached(
            self.name,
            code,
            raw_json,
            ttl=TTL_PART_DETAIL,
            is_search=False,
        )

        return self._parse_part_detail(raw_json)

    def _parse_part_detail(self, raw_json: dict[str, Any]) -> PartDetail:
        """Convert raw LCSC detail response into PartDetail."""
        res = raw_json.get("result") or {}
        code = res.get("productCode")
        mpn = res.get("productModel")
        if not code or not mpn:
            raise ValueError(f"Invalid LCSC detail payload: missing productCode or productModel")

        mfr = res.get("brandNameEn") or res.get("brandName") or "Unknown"
        package_code = res.get("encapStandard") or ""
        stock = int(res.get("stockNumber") or res.get("stockSz") or 0)
        desc = res.get("productIntroEn") or res.get("productDescEn") or ""
        datasheet = res.get("pdfUrl") or res.get("pdfLinkUrl")
        min_order = int(res.get("minBuyNumber") or res.get("split") or 1)
        price_breaks = _parse_price_breaks(res.get("productPriceList"))
        params = _parse_parameters(res.get("paramVOList"))

        # Convert paramVOList to PartAttribute list
        attributes: list[PartAttribute] = []
        for p in res.get("paramVOList") or []:
            name = p.get("paramNameEn") or p.get("paramName")
            val = p.get("paramValueEn") or p.get("paramValue")
            if name and val is not None:
                attributes.append(
                    PartAttribute(name=str(name).strip(), value=str(val).strip(), unit=None)
                )

        # Images
        image_url: str | None = None
        images = res.get("productImages")
        if images and isinstance(images, list) and len(images) > 0:
            image_url = images[0]
        elif res.get("productImageUrl"):
            image_url = res.get("productImageUrl")

        # Compliance
        compliance: list[str] = []
        if res.get("isRohsCert"):
            compliance.append("RoHS")
        if res.get("isEnvironment"):
            compliance.append("RoHS-Compliant")

        return PartDetail(
            provider=self.name,
            provider_part_id=code,
            mpn=mpn,
            manufacturer=mfr,
            description=desc,
            package_code=package_code,
            package_pin_count=None,
            stock=stock,
            minimum_order_qty=max(1, min_order),
            price_breaks=price_breaks,
            datasheet_url=datasheet,
            lifecycle_status="active" if stock > 0 else "unknown",
            parameters=params,
            is_jlcpcb_basic=_derive_jlcpcb_basic(res),
            attributes=attributes,
            image_url=image_url,
            compliance=compliance,
        )
