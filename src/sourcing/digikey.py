"""Digi-Key component sourcing client.

Authenticates via OAuth2 client credentials (DIGIKEY_CLIENT_ID, DIGIKEY_CLIENT_SECRET).
Queries Digi-Key v4 Product Search API.
"""

from __future__ import annotations

import os
import re
import time
from typing import Any
import httpx

from src.sourcing.base import PartSource, ProviderNotConfiguredError, RateLimiter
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

DIGIKEY_TOKEN_URL = "https://api.digikey.com/v1/oauth2/token"
DIGIKEY_SEARCH_URL = "https://api.digikey.com/products/v4/search/keyword"
DIGIKEY_DETAIL_URL = "https://api.digikey.com/products/v4/search/{part_id}/productdetails"


def _parse_digikey_pricing(pricing_list: list[dict[str, Any]] | None) -> list[PriceBreak]:
    """Parse Digi-Key StandardPricing array."""
    if not pricing_list:
        return []
    breaks: list[PriceBreak] = []
    for tier in pricing_list:
        try:
            qty = int(tier.get("BreakQuantity", 1))
            price = float(tier.get("UnitPrice", 0.0))
            if qty >= 1 and price >= 0.0:
                breaks.append(PriceBreak(quantity=qty, unit_price_usd=price))
        except (ValueError, TypeError):
            continue
    breaks.sort(key=lambda b: b.quantity)
    return breaks


def _normalize_digikey_lifecycle(status_obj: Any) -> str:
    """Normalize Digi-Key ProductStatus."""
    if not status_obj:
        return "unknown"
    if isinstance(status_obj, dict):
        status_str = status_obj.get("Status", "")
    else:
        status_str = str(status_obj)
    s = status_str.lower()
    if "active" in s:
        return "active"
    if "nrnd" in s or "not recommended" in s:
        return "nrnd"
    if "obsolete" in s or "discontinued" in s:
        return "obsolete"
    return "unknown"


def _select_best_variation(variations: list[dict[str, Any]]) -> dict[str, Any]:
    """Select the best variation for prototyping, preferring 'Cut Tape (CT)'."""
    if not variations:
        return {}

    # Prefer Cut Tape (CT)
    for var in variations:
        pkg_type = var.get("PackageType")
        if isinstance(pkg_type, dict):
            pkg_name = pkg_type.get("Name", "")
        else:
            pkg_name = str(pkg_type or "")
        if "cut tape" in pkg_name.lower() or "(ct)" in pkg_name.lower():
            return var

    # Fallback to first variation
    return variations[0]


def _derive_package_from_desc(desc: str) -> tuple[str, int | None]:
    """Derive package code and pin count from description if recognizable."""
    if not desc:
        return "", None
    match = re.search(
        r"\b(\d+[-/][A-Z]+|[A-Z]+[-/]\d+|SOT-\d+|SOD-\d+|TO-\d+|\d{4})\b",
        desc,
        re.IGNORECASE,
    )
    if not match:
        return "", None
    code = match.group(1).upper()
    pin_count = None
    pin_match = re.match(r"^(\d+)[-/]", code)
    if pin_match:
        try:
            pin_count = int(pin_match.group(1))
        except ValueError:
            pass
    return code, pin_count


class DigiKeyClient(PartSource):
    """Client for Digi-Key v4 product search API."""

    name = "digikey"

    def __init__(
        self,
        client_id: str | None = None,
        client_secret: str | None = None,
        cache: SourcingCache | None = None,
        http_client: httpx.Client | None = None,
        rate_limiter: RateLimiter | None = None,
    ) -> None:
        self.client_id = client_id or os.environ.get("DIGIKEY_CLIENT_ID")
        self.client_secret = client_secret or os.environ.get("DIGIKEY_CLIENT_SECRET")
        self.cache = cache or get_default_cache()
        self.http_client = http_client or httpx.Client(timeout=10.0)
        # Digi-Key rate limit: 10 requests per minute
        self.rate_limiter = rate_limiter or RateLimiter(requests_per_second=10.0 / 60.0)

        # In-memory OAuth2 token cache
        self._access_token: str | None = None
        self._token_expires_at: float = 0.0

    def is_configured(self) -> bool:
        """Return True if both DIGIKEY_CLIENT_ID and DIGIKEY_CLIENT_SECRET are set."""
        return bool(
            self.client_id
            and self.client_id.strip()
            and self.client_secret
            and self.client_secret.strip()
        )

    def _get_token(self, force_refresh: bool = False) -> str:
        """Fetch or refresh OAuth2 bearer token from Digi-Key."""
        now = time.time()
        if not force_refresh and self._access_token and self._token_expires_at > (now + 60.0):
            return self._access_token

        data = {
            "grant_type": "client_credentials",
            "client_id": self.client_id,
            "client_secret": self.client_secret,
        }
        resp = self.http_client.post(DIGIKEY_TOKEN_URL, data=data)
        resp.raise_for_status()
        token_info = resp.json()
        token = token_info.get("access_token")
        if not token:
            raise RuntimeError("Digi-Key OAuth2 response missing access_token")

        expires_in = float(token_info.get("expires_in", 3600))
        self._access_token = token
        self._token_expires_at = now + expires_in
        return token

    def search(self, query: PartSearchQuery) -> PartSearchResult:
        """Search Digi-Key catalog by keyword."""
        self.check_configured()
        t0 = time.perf_counter()

        query_hash = hash_search_query(query)
        cached_data = self.cache.get_cached(self.name, query_hash, is_search=True)

        if cached_data is not None and isinstance(cached_data, dict):
            products = cached_data.get("Products") or []
            candidates = self._parse_products(products, query)
            elapsed_ms = int((time.perf_counter() - t0) * 1000)
            return PartSearchResult(
                provider=self.name,
                results=candidates,
                query_time_ms=elapsed_ms,
            )

        self.rate_limiter.acquire()
        token = self._get_token()
        headers = {
            "Authorization": f"Bearer {token}",
            "X-DIGIKEY-Client-Id": self.client_id or "",
            "Content-Type": "application/json",
        }
        payload = {
            "Keywords": query.keywords,
            "Limit": min(query.max_results, 50),
            "Offset": 0,
        }

        try:
            resp = self.http_client.post(DIGIKEY_SEARCH_URL, json=payload, headers=headers)
            if resp.status_code == 401:
                token = self._get_token(force_refresh=True)
                headers["Authorization"] = f"Bearer {token}"
                resp = self.http_client.post(DIGIKEY_SEARCH_URL, json=payload, headers=headers)
            resp.raise_for_status()
            raw_json = resp.json()
        except Exception as exc:
            raise RuntimeError(f"Digi-Key search failed for '{query.keywords}': {exc}") from exc

        # Check for errors in response
        if not isinstance(raw_json, dict) or raw_json.get("ErrorMessage") or raw_json.get("Errors"):
            error_msg = raw_json.get("ErrorMessage") or raw_json.get("Errors")
            raise RuntimeError(f"Digi-Key API returned error: {error_msg}")

        products = raw_json.get("Products") or []
        candidates = self._parse_products(products, query)

        # Cache only after successful parsing
        self.cache.set_cached(self.name, query_hash, raw_json, ttl=TTL_STOCK_PRICING, is_search=True)

        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        return PartSearchResult(
            provider=self.name,
            results=candidates,
            query_time_ms=elapsed_ms,
        )

    def get_part(self, provider_part_id: str) -> PartDetail:
        """Fetch detailed information for a Digi-Key part number."""
        self.check_configured()
        part_id = provider_part_id.strip()

        cached_data = self.cache.get_cached(self.name, part_id, is_search=False)
        if cached_data is not None and isinstance(cached_data, dict):
            return self._build_part_detail(cached_data)

        self.rate_limiter.acquire()
        token = self._get_token()
        headers = {
            "Authorization": f"Bearer {token}",
            "X-DIGIKEY-Client-Id": self.client_id or "",
        }

        url = DIGIKEY_DETAIL_URL.format(part_id=part_id)
        try:
            resp = self.http_client.get(url, headers=headers)
            if resp.status_code == 401:
                token = self._get_token(force_refresh=True)
                headers["Authorization"] = f"Bearer {token}"
                resp = self.http_client.get(url, headers=headers)

            if resp.status_code == 200:
                raw_json = resp.json()
                product_data = raw_json.get("Product") or raw_json
            else:
                # Fallback to search by keyword
                search_res = self.search(PartSearchQuery(keywords=part_id, max_results=1))
                if not search_res.results:
                    raise ValueError(f"No Digi-Key part found matching '{part_id}'")
                product_data = search_res.results[0].model_dump()
        except Exception as exc:
            raise RuntimeError(f"Digi-Key part detail fetch failed for '{part_id}': {exc}") from exc

        detail = self._build_part_detail(product_data)
        self.cache.set_cached(self.name, part_id, product_data, ttl=TTL_PART_DETAIL, is_search=False)
        return detail

    def _parse_products(
        self,
        products: list[dict[str, Any]],
        query: PartSearchQuery,
    ) -> list[PartCandidate]:
        """Convert Digi-Key Products list into PartCandidate objects."""
        candidates: list[PartCandidate] = []
        for p in products:
            # 1. MPN: ManufacturerProductNumber or ManufacturerPartNumber
            mpn = (
                p.get("ManufacturerProductNumber")
                or p.get("ManufacturerPartNumber")
                or p.get("mpn")
            )

            # 2. Manufacturer Name
            mfr_obj = p.get("Manufacturer") or {}
            mfr = mfr_obj.get("Name") if isinstance(mfr_obj, dict) else str(mfr_obj or "Unknown")

            # 3. Description
            desc_obj = p.get("Description") or {}
            if isinstance(desc_obj, dict):
                desc = desc_obj.get("ProductDescription") or desc_obj.get("DetailedDescription") or ""
            else:
                desc = str(desc_obj or p.get("description", ""))

            # 4. Variation selection (prefer Cut Tape)
            variations = p.get("ProductVariations") or []
            var = _select_best_variation(variations)

            # 5. Part number: variation DigiKeyProductNumber or top-level DigiKeyPartNumber
            part_id = (
                var.get("DigiKeyProductNumber")
                or p.get("DigiKeyPartNumber")
                or p.get("provider_part_id")
                or mpn
            )
            if not part_id or not mpn:
                continue

            # 6. Stock: variation QuantityAvailableforPackageType or top-level QuantityAvailable
            stock_val = (
                var.get("QuantityAvailableforPackageType")
                if var.get("QuantityAvailableforPackageType") is not None
                else p.get("QuantityAvailable", 0)
            )
            stock = int(stock_val or 0)
            if query.min_stock > 0 and stock < query.min_stock:
                continue

            # 7. Minimum Order Quantity
            moq = int(var.get("MinimumOrderQuantity") or p.get("MinimumOrderQuantity") or 1)

            # 8. Pricing: variation StandardPricing or top-level StandardPricing
            price_breaks = _parse_digikey_pricing(var.get("StandardPricing"))
            if not price_breaks:
                price_breaks = _parse_digikey_pricing(p.get("StandardPricing"))
            # Fallback to top-level UnitPrice if variation has no pricing
            if not price_breaks and p.get("UnitPrice") is not None:
                try:
                    price_breaks = [PriceBreak(quantity=1, unit_price_usd=float(p["UnitPrice"]))]
                except (ValueError, TypeError):
                    pass

            # 9. Datasheet and lifecycle
            datasheet = p.get("DatasheetUrl") or p.get("datasheet_url")
            lifecycle = _normalize_digikey_lifecycle(p.get("ProductStatus") or p.get("lifecycle_status"))

            # 10. Package / parameters
            pkg_code, pin_count = _derive_package_from_desc(desc)
            params: dict[str, str] = {}
            for param in p.get("Parameters") or []:
                name = param.get("ParameterText")
                val = param.get("ValueText")
                if name and val:
                    s_name = str(name).strip()
                    s_val = str(val).strip()
                    params[s_name] = s_val
                    if "package" in s_name.lower() or "case" in s_name.lower():
                        pkg_code = s_val

            candidate = PartCandidate(
                provider=self.name,
                provider_part_id=part_id,
                mpn=mpn,
                manufacturer=mfr or "Unknown",
                description=desc or "",
                package_code=pkg_code,
                package_pin_count=pin_count,
                stock=stock,
                minimum_order_qty=max(1, moq),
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

    def _build_part_detail(self, product: dict[str, Any]) -> PartDetail:
        """Convert Digi-Key product dict into PartDetail."""
        variations = product.get("ProductVariations") or []
        var = _select_best_variation(variations)

        part_id = (
            var.get("DigiKeyProductNumber")
            or product.get("DigiKeyPartNumber")
            or product.get("provider_part_id", "")
        )
        mpn = (
            product.get("ManufacturerProductNumber")
            or product.get("ManufacturerPartNumber")
            or product.get("mpn", part_id)
        )
        mfr_obj = product.get("Manufacturer") or product.get("manufacturer", "Unknown")
        mfr = mfr_obj.get("Name") if isinstance(mfr_obj, dict) else str(mfr_obj)

        desc_obj = product.get("Description") or product.get("description", "")
        if isinstance(desc_obj, dict):
            desc = desc_obj.get("ProductDescription") or desc_obj.get("DetailedDescription") or ""
        else:
            desc = str(desc_obj)

        stock_val = (
            var.get("QuantityAvailableforPackageType")
            if var.get("QuantityAvailableforPackageType") is not None
            else product.get("QuantityAvailable") or product.get("stock", 0)
        )
        stock = int(stock_val or 0)
        moq = int(var.get("MinimumOrderQuantity") or product.get("MinimumOrderQuantity") or product.get("minimum_order_qty", 1))

        price_breaks = _parse_digikey_pricing(var.get("StandardPricing"))
        if not price_breaks:
            price_breaks = _parse_digikey_pricing(product.get("StandardPricing"))
        if not price_breaks and product.get("UnitPrice") is not None:
            try:
                price_breaks = [PriceBreak(quantity=1, unit_price_usd=float(product["UnitPrice"]))]
            except (ValueError, TypeError):
                pass
        if not price_breaks and product.get("price_breaks"):
            price_breaks = [
                PriceBreak(**b) if isinstance(b, dict) else b for b in product.get("price_breaks", [])
            ]

        datasheet = product.get("DatasheetUrl") or product.get("datasheet_url")
        lifecycle = _normalize_digikey_lifecycle(product.get("ProductStatus") or product.get("lifecycle_status"))
        image_url = product.get("PhotoUrl") or product.get("PrimaryPhoto") or product.get("image_url")

        pkg_code, pin_count = _derive_package_from_desc(desc)
        params: dict[str, str] = {}
        attributes: list[PartAttribute] = []
        if product.get("package_code"):
            pkg_code = product["package_code"]
        if product.get("package_pin_count") is not None:
            pin_count = product["package_pin_count"]

        for param in product.get("Parameters") or []:
            name = param.get("ParameterText")
            val = param.get("ValueText")
            if name and val:
                s_name = str(name).strip()
                s_val = str(val).strip()
                params[s_name] = s_val
                attributes.append(PartAttribute(name=s_name, value=s_val, unit=None))
                if "package" in s_name.lower() or "case" in s_name.lower():
                    pkg_code = s_val

        compliance: list[str] = []
        if "rohs" in str(product).lower():
            compliance.append("RoHS")

        return PartDetail(
            provider=self.name,
            provider_part_id=part_id,
            mpn=mpn,
            manufacturer=mfr,
            description=desc,
            package_code=pkg_code,
            package_pin_count=pin_count,
            stock=stock,
            minimum_order_qty=max(1, moq),
            price_breaks=price_breaks,
            datasheet_url=datasheet,
            lifecycle_status=lifecycle,
            parameters=params,
            is_jlcpcb_basic=None,
            attributes=attributes,
            image_url=image_url,
            compliance=compliance,
        )
