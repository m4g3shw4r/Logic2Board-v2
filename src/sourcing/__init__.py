"""Logic2Board Component Sourcing Subsystem.

Provides unified distributor clients (LCSC, Mouser, Octopart/Nexar, Digi-Key),
symbol/footprint retrieval (EasyEDA), SQLite response caching, rate limiting,
multi-provider aggregation, and evidence model generation.
"""

from src.sourcing.aggregator import (
    AggregateSearchResult,
    ConvertedPart,
    PartAggregator,
    fetch_and_convert_part,
    find_part_by_mpn,
    get_default_aggregator,
    search_all,
    select_best_part,
    to_part_evidence,
)
from src.sourcing.base import (
    MouserApiError,
    PartSource,
    ProviderNotConfiguredError,
    RateLimiter,
    SourcingError,
)
from src.sourcing.cache import (
    TTL_PART_DETAIL,
    TTL_SPECS,
    TTL_STOCK_PRICING,
    SourcingCache,
    get_cached,
    get_default_cache,
    hash_search_query,
    invalidate,
    purge_expired,
    set_cached,
)
from src.sourcing.digikey import DigiKeyClient
from src.sourcing.easyeda import fetch_easyeda_component
from src.sourcing.lcsc import LcscClient
from src.sourcing.mouser import MouserClient
from src.sourcing.octopart import OctopartClient
from src.sourcing.types import (
    EasyedaComponent,
    PartAttribute,
    PartCandidate,
    PartDetail,
    PartSearchQuery,
    PartSearchResult,
    PriceBreak,
)

__all__ = [
    # Types
    "PriceBreak",
    "PartAttribute",
    "PartSearchQuery",
    "PartCandidate",
    "PartDetail",
    "PartSearchResult",
    "EasyedaComponent",
    # Base
    "PartSource",
    "SourcingError",
    "ProviderNotConfiguredError",
    "MouserApiError",
    "RateLimiter",
    # Cache
    "SourcingCache",
    "get_cached",
    "set_cached",
    "invalidate",
    "purge_expired",
    "hash_search_query",
    "get_default_cache",
    "TTL_STOCK_PRICING",
    "TTL_PART_DETAIL",
    "TTL_SPECS",
    # Clients
    "LcscClient",
    "EasyedaComponent",
    "fetch_easyeda_component",
    "MouserClient",
    "OctopartClient",
    "DigiKeyClient",
    # Aggregator
    "AggregateSearchResult",
    "PartAggregator",
    "get_default_aggregator",
    "search_all",
    "find_part_by_mpn",
    "select_best_part",
    "to_part_evidence",
    "ConvertedPart",
    "fetch_and_convert_part",
]
