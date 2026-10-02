# Component Sourcing Engine

The Logic2Board Component Sourcing subsystem provides unified, distributor-agnostic querying for electronic parts stock, pricing, package geometry, datasheets, and compliance data. It interfaces with commercial distributors and EDA symbol/footprint repositories, incorporating persistent SQLite caching and strict rate limiting.

## Supported Providers

| Provider | Authentication | Endpoints | Default Rate Limit | Notes |
| :--- | :--- | :--- | :--- | :--- |
| **LCSC / JLCPCB** | Unauthenticated | `wmsc.lcsc.com` (POST query/list, GET detail) | 5 req/s | Primary provider for manufacturing; includes JLCPCB Basic part detection. |
| **EasyEDA** | Unauthenticated | `easyeda.com/api/products/{code}/components` | Paced (5 req/s) | Schematic symbols and PCB footprint structures in native EasyEDA JSON. |
| **Mouser** | API Key (`MOUSER_API_KEY`) | `api.mouser.com/api/v1/search` | 10 req/min | Global component distributor with comprehensive parametric catalog. |
| **Octopart / Nexar** | OAuth2 Client Credentials (`NEXAR_CLIENT_ID`, `NEXAR_CLIENT_SECRET`) | `identity.nexar.com`, `api.nexar.com/graphql` | 5 req/s (respects headers) | Supply aggregator querying multiple distributors in parallel. |
| **Digi-Key** | OAuth2 Client Credentials (`DIGIKEY_CLIENT_ID`, `DIGIKEY_CLIENT_SECRET`) | `api.digikey.com/v1/oauth2/token`, `api.digikey.com/products/v4/search` | 10 req/min | Broad distributor catalog with standard price breaks. |

---

## Credential Configuration

Set environment variables in your local environment or `.env` file:

```bash
# Mouser Search API v1
export MOUSER_API_KEY="your-mouser-api-key"

# Octopart / Nexar OAuth2
export NEXAR_CLIENT_ID="your-nexar-client-id"
export NEXAR_CLIENT_SECRET="your-nexar-client-secret"

# Digi-Key API v4
export DIGIKEY_CLIENT_ID="your-digikey-client-id"
export DIGIKEY_CLIENT_SECRET="your-digikey-client-secret"
```

- **Unconfigured Providers**: Providers without configured credentials cleanly report `is_configured() == False`. Any direct query raises `ProviderNotConfiguredError`.
- **Automated Skipping**: Tests requiring external API credentials automatically skip via `@pytest.mark.skipif`.

---

## Caching Strategy

All successful API responses are persisted locally in SQLite at:

```
~/.cache/l2b/sourcing.db
```

### Database Schema

1. `part_cache`:
   - `provider`: Distributor name (e.g. `lcsc`, `mouser`)
   - `provider_part_id`: Part identifier (e.g. `C25804`, `595-LM358AP`)
   - `response_json`: Serialized JSON payload
   - `fetched_at`: UNIX epoch timestamp
   - `ttl_seconds`: Expiration time in seconds
   - `PRIMARY KEY (provider, provider_part_id)`

2. `search_cache`:
   - `provider`: Distributor name
   - `query_hash`: 64-character SHA-256 digest of canonical query JSON
   - `response_json`: Serialized JSON payload
   - `fetched_at`: UNIX epoch timestamp
   - `ttl_seconds`: Expiration time in seconds
   - `PRIMARY KEY (provider, query_hash)`

### Time-To-Live (TTL) Defaults

- **Stock & Pricing**: 24 hours (`86,400s`)
- **Part Details**: 7 days (`604,800s`)
- **Component Specs & Geometry**: 30 days (`2,592,000s`)

### Deterministic Query Hashing

Query keys are serialized using `stable_json()` (canonical key-sorted JSON matching Node.js canonical formatting) and hashed with SHA-256. Queries with identical parameters in different key order always produce identical hashes, eliminating cache fragmentation.

---

## Rate Limiting

Each distributor client is protected by a thread-safe `RateLimiter` implementing monotonic pacing:

- **LCSC**: 5 requests per second max (200ms minimum interval)
- **Mouser**: 10 requests per minute max (6000ms minimum interval)
- **Digi-Key**: 10 requests per minute max (6000ms minimum interval)
- **Nexar**: In-memory token management with rate limit header tracking

---

## JLCPCB "Basic" vs "Extended" Parts

JLCPCB differentiates surface-mount parts into:
- **Basic Parts**: Pre-loaded in standard SMT feeders with zero reel loading / setup fee.
- **Extended Parts**: Incur an assembly setup fee per unique component type.

### Detection Heuristic

LCSC's public unauthenticated API does not expose a formal JLCPCB library category flag on every endpoint. The client uses an empirical heuristic evaluating `isBasic`, `isHotSale`, and `isHot` attributes from LCSC catalog responses. When uncertain, `is_jlcpcb_basic` is set to `None` or flagged for reviewer signoff.

---

## Integration with Evidence Engine

The aggregator converts any `PartCandidate` into a Phase 1 `PartEvidence` record using:

```python
from src.sourcing.aggregator import to_part_evidence

evidence = to_part_evidence(candidate, reference="R1")
```

The resulting `PartEvidence` object contains:
- `reference`, `mpn`, `manufacturer`
- `package`: PackageInfo with pin count and case code
- `footprint_id` & `footprint_hash`: Cryptographically bound SHA-256 digest
- `pin_map`: Pin-to-pad mappings
- `sources`: DatasheetCitation pointing to the distributor datasheet URL
- `source_review`: ReviewerSignoff approving the automated sourcing record
- `sourcing`: SourcingObservation records for each commercial pricing tier
