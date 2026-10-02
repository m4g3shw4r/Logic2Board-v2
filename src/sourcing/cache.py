"""Persistent SQLite caching layer for component sourcing queries.

Stores raw API response payloads to avoid duplicate network requests.
Deterministic key hashing uses canonical JSON serialization from Phase 4.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from src.core.transactions import sha256_bytes, stable_json

# Default TTL durations in seconds
TTL_STOCK_PRICING: float = 86400.0  # 24 hours
TTL_PART_DETAIL: float = 604800.0  # 7 days
TTL_SPECS: float = 2592000.0  # 30 days

DEFAULT_CACHE_DIR = Path.home() / ".cache" / "l2b"
DEFAULT_DB_PATH = DEFAULT_CACHE_DIR / "sourcing.db"


def hash_search_query(query: Any) -> str:
    """Produce a deterministic SHA-256 hex digest for a search query using canonical JSON."""
    if hasattr(query, "model_dump"):
        data = query.model_dump(exclude_none=True)
    elif isinstance(query, dict):
        data = {k: v for k, v in query.items() if v is not None}
    else:
        data = query
    canonical_repr = stable_json(data)
    return sha256_bytes(canonical_repr)


class SourcingCache:
    """Thread-safe SQLite persistent cache for part details and search results."""

    def __init__(self, db_path: Path | str | None = None) -> None:
        if db_path is None:
            self.db_path = DEFAULT_DB_PATH
        else:
            self.db_path = Path(db_path).expanduser().resolve()

        self._lock = threading.Lock()
        self._ensure_schema()

    def _ensure_schema(self) -> None:
        """Create parent directory and SQLite tables if they do not exist."""
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock, sqlite3.connect(self.db_path, timeout=30.0) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS part_cache (
                    provider TEXT NOT NULL,
                    provider_part_id TEXT NOT NULL,
                    response_json TEXT NOT NULL,
                    fetched_at REAL NOT NULL,
                    ttl_seconds REAL NOT NULL,
                    PRIMARY KEY (provider, provider_part_id)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS search_cache (
                    provider TEXT NOT NULL,
                    query_hash TEXT NOT NULL,
                    response_json TEXT NOT NULL,
                    fetched_at REAL NOT NULL,
                    ttl_seconds REAL NOT NULL,
                    PRIMARY KEY (provider, query_hash)
                )
                """
            )
            conn.commit()

    def _get_connection(self) -> sqlite3.Connection:
        return sqlite3.connect(self.db_path, timeout=30.0)

    def get_cached(
        self,
        provider: str,
        key: str,
        is_search: bool | None = None,
        now: float | None = None,
    ) -> dict[str, Any] | None:
        """Retrieve unexpired cached response.

        Args:
            provider: Distributor name (lcsc, mouser, etc.)
            key: provider_part_id or query_hash
            is_search: If True checks search_cache, if False checks part_cache.
                       If None, checks part_cache then search_cache.
            now: Current timestamp (defaults to time.time()).

        Returns:
            Parsed JSON dict, or None if missing or expired.
        """
        current_time = time.time() if now is None else now
        with self._lock, self._get_connection() as conn:
            # Check part_cache if is_search is False or None
            if is_search is False or is_search is None:
                cursor = conn.execute(
                    """
                    SELECT response_json, fetched_at, ttl_seconds
                    FROM part_cache
                    WHERE provider = ? AND provider_part_id = ?
                    """,
                    (provider, key),
                )
                row = cursor.fetchone()
                if row:
                    response_json, fetched_at, ttl_seconds = row
                    if fetched_at + ttl_seconds > current_time:
                        return json.loads(response_json)

            # Check search_cache if is_search is True or None
            if is_search is True or is_search is None:
                cursor = conn.execute(
                    """
                    SELECT response_json, fetched_at, ttl_seconds
                    FROM search_cache
                    WHERE provider = ? AND query_hash = ?
                    """,
                    (provider, key),
                )
                row = cursor.fetchone()
                if row:
                    response_json, fetched_at, ttl_seconds = row
                    if fetched_at + ttl_seconds > current_time:
                        return json.loads(response_json)

        return None

    def set_cached(
        self,
        provider: str,
        key: str,
        data: Any,
        ttl: float = TTL_STOCK_PRICING,
        is_search: bool = False,
        now: float | None = None,
    ) -> None:
        """Cache response data under key.

        Args:
            provider: Distributor name
            key: provider_part_id or query_hash
            data: Data payload to store (dict, list, or primitive)
            ttl: Time-to-live in seconds
            is_search: True to store in search_cache, False for part_cache
            now: Timestamp override (defaults to time.time())
        """
        current_time = time.time() if now is None else now
        serialized = stable_json(data)

        with self._lock, self._get_connection() as conn:
            if is_search:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO search_cache
                    (provider, query_hash, response_json, fetched_at, ttl_seconds)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (provider, key, serialized, current_time, ttl),
                )
            else:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO part_cache
                    (provider, provider_part_id, response_json, fetched_at, ttl_seconds)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (provider, key, serialized, current_time, ttl),
                )
            conn.commit()

    def invalidate(self, provider: str, key: str | None = None) -> int:
        """Invalidate cached entries.

        Args:
            provider: Distributor name
            key: Optional specific part ID or query hash. If None, clears all for provider.

        Returns:
            Number of rows deleted.
        """
        deleted = 0
        with self._lock, self._get_connection() as conn:
            if key is None:
                c1 = conn.execute("DELETE FROM part_cache WHERE provider = ?", (provider,))
                c2 = conn.execute("DELETE FROM search_cache WHERE provider = ?", (provider,))
                deleted = c1.rowcount + c2.rowcount
            else:
                c1 = conn.execute(
                    "DELETE FROM part_cache WHERE provider = ? AND provider_part_id = ?",
                    (provider, key),
                )
                c2 = conn.execute(
                    "DELETE FROM search_cache WHERE provider = ? AND query_hash = ?",
                    (provider, key),
                )
                deleted = c1.rowcount + c2.rowcount
            conn.commit()
        return deleted

    def purge_expired(self, now: float | None = None) -> int:
        """Delete all expired cache entries across all providers.

        Returns:
            Total count of deleted rows.
        """
        current_time = time.time() if now is None else now
        with self._lock, self._get_connection() as conn:
            c1 = conn.execute(
                "DELETE FROM part_cache WHERE (fetched_at + ttl_seconds) <= ?",
                (current_time,),
            )
            c2 = conn.execute(
                "DELETE FROM search_cache WHERE (fetched_at + ttl_seconds) <= ?",
                (current_time,),
            )
            conn.commit()
            return c1.rowcount + c2.rowcount


# Module-level default singleton cache
_default_cache: SourcingCache | None = None
_default_cache_lock = threading.Lock()


def get_default_cache() -> SourcingCache:
    """Return the global singleton SourcingCache."""
    global _default_cache
    if _default_cache is None:
        with _default_cache_lock:
            if _default_cache is None:
                _default_cache = SourcingCache()
    return _default_cache


def get_cached(provider: str, key: str, is_search: bool | None = None) -> dict[str, Any] | None:
    """Convenience module function querying default cache."""
    return get_default_cache().get_cached(provider, key, is_search=is_search)


def set_cached(
    provider: str,
    key: str,
    data: Any,
    ttl: float = TTL_STOCK_PRICING,
    is_search: bool = False,
) -> None:
    """Convenience module function writing to default cache."""
    get_default_cache().set_cached(provider, key, data, ttl=ttl, is_search=is_search)


def invalidate(provider: str, key: str | None = None) -> int:
    """Convenience module function invalidating entries in default cache."""
    return get_default_cache().invalidate(provider, key=key)


def purge_expired() -> int:
    """Convenience module function purging expired entries in default cache."""
    return get_default_cache().purge_expired()
