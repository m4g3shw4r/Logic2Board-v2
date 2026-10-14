# `src/sourcing` — Multi-Provider Component Sourcing & Distributor Aggregator

The `src/sourcing` module aggregates component availability, live pricing, stock levels, and technical specifications across multiple electronic component distributors.

---

## Architecture & Providers

Logic2Board queries suppliers with automatic rate limiting, caching, and fallback:

```
PartSearchQuery / MPN
          │
          ▼
   [PartAggregator]
     ├── LCSC / JLCPCB Client  (public unauthenticated API)
     ├── EasyEDA Client        (public component & CAD API)
     ├── Digi-Key Client       (OAuth2 REST API v4)
     ├── Mouser Client         (REST Search API)
     └── Octopart Client       (Nexar GraphQL API)
          │
          ▼
   [SourcingCache] (SQLite TTL caching for stock & price breaks)
          │
          ▼
   Normalized PartCandidate list (ranked by cost, stock, JLCPCB basic status)
```

---

## Components

1. **Part Aggregator (`aggregator.py`)**:
   - Dispatches queries concurrently across all enabled providers.
   - Merges results, eliminates duplicate MPNs, and normalizes attributes.
   - `select_best_part()` picks the optimal candidate based on target quantity, stock threshold, and JLCPCB basic feeder fee minimization.

2. **Supplier Clients**:
   - `lcsc.py`: Live stock, volume pricing breaks, and JLCPCB assembly tags (`is_jlcpcb_basic`).
   - `easyeda.py`: Symbol and footprint payload retrieval.
   - `digikey.py`: Parametric filtering and packaging specs.
   - `mouser.py`: Global stock and distributor catalog info.
   - `octopart.py`: Multi-distributor pricing aggregation.

3. **Caching & Rate Limiting (`cache.py`, `base.py`)**:
   - `SourcingCache`: SQLite-backed cache storing query results with distinct TTLs (e.g., 2 hours for stock/pricing, 7 days for part details).
   - `RateLimiter`: Enforces per-provider token bucket limits to prevent IP throttling.

4. **Data Models (`types.py`)**:
   - Standardized Pydantic schemas: `PartCandidate`, `PriceBreak`, `PartSearchQuery`, `PartDetail`.

---

## Invariants & Design Principles

- **No Dummy Fallbacks**: Sourcing failures never emit hardcoded fake parts in production paths; if live sourcing fails, the system fails loudly.
- **Provider Transparency**: Every candidate records its origin `provider` and `provider_part_id`.
