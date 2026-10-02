"""Octopart / Nexar component sourcing client.

Authenticates via OAuth2 client credentials (NEXAR_CLIENT_ID, NEXAR_CLIENT_SECRET).
Executes GraphQL queries against the Nexar Supply API.
"""

from __future__ import annotations

import os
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

NEXAR_TOKEN_URL = "https://identity.nexar.com/connect/token"
NEXAR_GRAPHQL_URL = "https://api.nexar.com/graphql"

GRAPHQL_SEARCH_QUERY = """
query SupSearch($query: String!, $limit: Int!) {
  supSearch(q: $query, limit: $limit) {
    hits
    results {
      part {
        id
        mpn
        manufacturer {
          name
        }
        shortDescription
        bestDatasheet {
          url
        }
        bestImage {
          url
        }
        specs {
          attribute {
            name
          }
          displayValue
        }
        sellers {
          company {
            name
          }
          offers {
            inventoryLevel
            prices {
              quantity
              price
              currency
            }
            clickUrl
          }
        }
      }
    }
  }
}
"""

GRAPHQL_MPN_QUERY = """
query SupSearchMpn($mpn: String!) {
  supSearchMpn(q: $mpn) {
    hits
    results {
      part {
        id
        mpn
        manufacturer {
          name
        }
        shortDescription
        bestDatasheet {
          url
        }
        bestImage {
          url
        }
        specs {
          attribute {
            name
          }
          displayValue
        }
        sellers {
          company {
            name
          }
          offers {
            inventoryLevel
            prices {
              quantity
              price
              currency
            }
            clickUrl
          }
        }
      }
    }
  }
}
"""


def _aggregate_offers(sellers: list[dict[str, Any]] | None) -> tuple[int, list[PriceBreak]]:
    """Sum inventory across all sellers and extract lowest price breaks."""
    if not sellers:
        return 0, []
    total_stock = 0
    all_prices: list[tuple[int, float]] = []

    for seller in sellers:
        for offer in seller.get("offers") or []:
            inv = offer.get("inventoryLevel")
            if inv:
                try:
                    total_stock += max(0, int(inv))
                except (ValueError, TypeError):
                    pass

            for p in offer.get("prices") or []:
                cur = p.get("currency")
                # Prefer USD or unstated currency
                if cur and cur.upper() != "USD":
                    continue
                try:
                    qty = int(p.get("quantity", 1))
                    price = float(p.get("price"))
                    all_prices.append((qty, price))
                except (ValueError, TypeError):
                    continue

    # Deduplicate price breaks by keeping minimum price per tier
    tier_map: dict[int, float] = {}
    for qty, price in all_prices:
        if qty not in tier_map or price < tier_map[qty]:
            tier_map[qty] = price

    breaks = [PriceBreak(quantity=q, unit_price_usd=p) for q, p in sorted(tier_map.items())]
    return total_stock, breaks


class OctopartClient(PartSource):
    """Client for querying Octopart / Nexar GraphQL supply catalog."""

    name = "octopart"

    def __init__(
        self,
        client_id: str | None = None,
        client_secret: str | None = None,
        cache: SourcingCache | None = None,
        http_client: httpx.Client | None = None,
        rate_limiter: RateLimiter | None = None,
    ) -> None:
        self.client_id = client_id or os.environ.get("NEXAR_CLIENT_ID")
        self.client_secret = client_secret or os.environ.get("NEXAR_CLIENT_SECRET")
        self.cache = cache or get_default_cache()
        self.http_client = http_client or httpx.Client(timeout=10.0)
        self.rate_limiter = rate_limiter or RateLimiter(requests_per_second=5.0)

        # In-memory OAuth2 token cache
        self._access_token: str | None = None
        self._token_expires_at: float = 0.0

    def is_configured(self) -> bool:
        """Return True if both NEXAR_CLIENT_ID and NEXAR_CLIENT_SECRET are set."""
        return bool(
            self.client_id
            and self.client_id.strip()
            and self.client_secret
            and self.client_secret.strip()
        )

    def _get_token(self, force_refresh: bool = False) -> str:
        """Fetch or refresh OAuth2 bearer token from identity.nexar.com."""
        now = time.time()
        if not force_refresh and self._access_token and self._token_expires_at > (now + 60.0):
            return self._access_token

        data = {
            "grant_type": "client_credentials",
            "client_id": self.client_id,
            "client_secret": self.client_secret,
            "scope": "supply.domain",
        }
        resp = self.http_client.post(NEXAR_TOKEN_URL, data=data)
        resp.raise_for_status()
        token_info = resp.json()
        token = token_info.get("access_token")
        if not token:
            raise RuntimeError("Nexar OAuth2 token response did not contain access_token")

        expires_in = float(token_info.get("expires_in", 3600))
        self._access_token = token
        self._token_expires_at = now + expires_in
        return token

    def _execute_graphql(self, query: str, variables: dict[str, Any]) -> dict[str, Any]:
        """Execute a GraphQL query with automatic token refresh on 401."""
        self.rate_limiter.acquire()
        token = self._get_token()
        headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
        payload = {"query": query, "variables": variables}

        resp = self.http_client.post(NEXAR_GRAPHQL_URL, json=payload, headers=headers)
        if resp.status_code == 401:
            token = self._get_token(force_refresh=True)
            headers["Authorization"] = f"Bearer {token}"
            resp = self.http_client.post(NEXAR_GRAPHQL_URL, json=payload, headers=headers)

        resp.raise_for_status()
        result = resp.json()
        if "errors" in result:
            raise RuntimeError(f"Nexar GraphQL error: {result['errors']}")
        return result

    def search(self, query: PartSearchQuery) -> PartSearchResult:
        """Search Nexar catalog by keyword."""
        self.check_configured()
        t0 = time.perf_counter()

        query_hash = hash_search_query(query)
        cached_data = self.cache.get_cached(self.name, query_hash, is_search=True)

        if cached_data is not None:
            candidates = self._parse_search_results(cached_data, query)
            elapsed_ms = int((time.perf_counter() - t0) * 1000)
            return PartSearchResult(
                provider=self.name,
                results=candidates,
                query_time_ms=elapsed_ms,
            )

        variables = {"query": query.keywords, "limit": min(query.max_results, 50)}
        try:
            raw_json = self._execute_graphql(GRAPHQL_SEARCH_QUERY, variables)
        except Exception as exc:
            raise RuntimeError(f"Octopart search failed for '{query.keywords}': {exc}") from exc

        self.cache.set_cached(self.name, query_hash, raw_json, ttl=TTL_STOCK_PRICING, is_search=True)
        candidates = self._parse_search_results(raw_json, query)
        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        return PartSearchResult(
            provider=self.name,
            results=candidates,
            query_time_ms=elapsed_ms,
        )

    def get_part(self, provider_part_id: str) -> PartDetail:
        """Retrieve part details by MPN or Nexar part ID."""
        self.check_configured()
        mpn = provider_part_id.strip()

        cached_data = self.cache.get_cached(self.name, mpn, is_search=False)
        if cached_data is not None:
            return self._build_part_detail(cached_data)

        variables = {"mpn": mpn}
        try:
            raw_json = self._execute_graphql(GRAPHQL_MPN_QUERY, variables)
        except Exception as exc:
            raise RuntimeError(f"Octopart part detail fetch failed for '{mpn}': {exc}") from exc

        results = raw_json.get("data", {}).get("supSearchMpn", {}).get("results") or []
        if not results:
            # Fallback to general keyword search
            kw_vars = {"query": mpn, "limit": 1}
            kw_res = self._execute_graphql(GRAPHQL_SEARCH_QUERY, kw_vars)
            results = kw_res.get("data", {}).get("supSearch", {}).get("results") or []

        if not results:
            raise ValueError(f"No Octopart/Nexar part found matching '{mpn}'")

        part_data = results[0].get("part") or {}
        self.cache.set_cached(self.name, mpn, part_data, ttl=TTL_PART_DETAIL, is_search=False)
        return self._build_part_detail(part_data)

    def _parse_search_results(
        self,
        raw_json: dict[str, Any],
        query: PartSearchQuery,
    ) -> list[PartCandidate]:
        """Convert GraphQL response into PartCandidate list."""
        candidates: list[PartCandidate] = []
        sup_search = raw_json.get("data", {}).get("supSearch") or {}
        results = sup_search.get("results") or []

        for r in results:
            part = r.get("part") or {}
            mpn = part.get("mpn")
            if not mpn:
                continue

            part_id = part.get("id") or mpn
            mfr_obj = part.get("manufacturer") or {}
            mfr = mfr_obj.get("name") or "Unknown"
            desc = part.get("shortDescription") or ""

            datasheet = None
            if part.get("bestDatasheet"):
                datasheet = part["bestDatasheet"].get("url")

            stock, price_breaks = _aggregate_offers(part.get("sellers"))
            if query.min_stock > 0 and stock < query.min_stock:
                continue

            # Parameters from specs
            params: dict[str, str] = {}
            package_code = ""
            for spec in part.get("specs") or []:
                attr = spec.get("attribute", {}).get("name")
                val = spec.get("displayValue")
                if attr and val:
                    params[str(attr)] = str(val)
                    if "case" in attr.lower() or "package" in attr.lower():
                        package_code = str(val)

            candidate = PartCandidate(
                provider=self.name,
                provider_part_id=part_id,
                mpn=mpn,
                manufacturer=mfr,
                description=desc,
                package_code=package_code,
                package_pin_count=None,
                stock=stock,
                minimum_order_qty=1,
                price_breaks=price_breaks,
                datasheet_url=datasheet,
                lifecycle_status="active" if stock > 0 else "unknown",
                parameters=params,
                is_jlcpcb_basic=None,
            )
            candidates.append(candidate)
            if len(candidates) >= query.max_results:
                break

        return candidates

    def _build_part_detail(self, part: dict[str, Any]) -> PartDetail:
        """Convert part dict into PartDetail."""
        mpn = part.get("mpn") or ""
        part_id = part.get("id") or mpn
        mfr = part.get("manufacturer", {}).get("name") or "Unknown"
        desc = part.get("shortDescription") or ""

        datasheet = None
        if part.get("bestDatasheet"):
            datasheet = part["bestDatasheet"].get("url")

        image_url = None
        if part.get("bestImage"):
            image_url = part["bestImage"].get("url")

        stock, price_breaks = _aggregate_offers(part.get("sellers"))

        params: dict[str, str] = {}
        attributes: list[PartAttribute] = []
        package_code = ""

        for spec in part.get("specs") or []:
            attr = spec.get("attribute", {}).get("name")
            val = spec.get("displayValue")
            if attr and val:
                s_attr = str(attr)
                s_val = str(val)
                params[s_attr] = s_val
                attributes.append(PartAttribute(name=s_attr, value=s_val, unit=None))
                if "case" in s_attr.lower() or "package" in s_attr.lower():
                    package_code = s_val

        compliance: list[str] = []
        if "rohs" in str(params).lower():
            compliance.append("RoHS")

        return PartDetail(
            provider=self.name,
            provider_part_id=part_id,
            mpn=mpn,
            manufacturer=mfr,
            description=desc,
            package_code=package_code,
            package_pin_count=None,
            stock=stock,
            minimum_order_qty=1,
            price_breaks=price_breaks,
            datasheet_url=datasheet,
            lifecycle_status="active" if stock > 0 else "unknown",
            parameters=params,
            is_jlcpcb_basic=None,
            attributes=attributes,
            image_url=image_url,
            compliance=compliance,
        )
