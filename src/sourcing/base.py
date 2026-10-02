"""Abstract base class and error types for component sourcing providers.

Defines PartSource interface, SourcingError hierarchy, and thread-safe RateLimiter utility.
"""

from __future__ import annotations

import threading
import time
from abc import ABC, abstractmethod
from typing import Any

from src.sourcing.types import (
    PartDetail,
    PartSearchQuery,
    PartSearchResult,
)


class SourcingError(Exception):
    """Base exception for all component sourcing errors."""

    pass


class ProviderNotConfiguredError(SourcingError):
    """Raised when a provider is queried without required credentials."""

    def __init__(self, provider: str, message: str | None = None) -> None:
        self.provider = provider
        msg = message or f"Provider '{provider}' is not configured with required credentials or environment variables."
        super().__init__(msg)


class MouserApiError(SourcingError):
    """Raised when Mouser API returns error messages in the response."""

    def __init__(self, errors: list[dict[str, Any]] | str) -> None:
        self.errors = errors if isinstance(errors, list) else []
        if isinstance(errors, list):
            msgs = [e.get("Message") or str(e) for e in errors if isinstance(e, dict)]
            msg = "; ".join(msgs) if msgs else str(errors)
        else:
            msg = str(errors)
        self.message = f"Mouser API error: {msg}"
        super().__init__(self.message)


class RateLimiter:
    """Thread-safe rate limiter implementing minimum request interval pacing.

    Args:
        requests_per_second: Maximum allowed sustained requests per second.
    """

    def __init__(self, requests_per_second: float) -> None:
        if requests_per_second <= 0:
            raise ValueError("requests_per_second must be positive")
        self.requests_per_second = requests_per_second
        self.interval = 1.0 / requests_per_second
        self._lock = threading.Lock()
        self._next_time = 0.0

    def acquire(self) -> float:
        """Block until the next request slot is available.

        Returns:
            Duration slept in seconds.
        """
        slept = 0.0
        with self._lock:
            now = time.monotonic()
            if self._next_time > now:
                sleep_duration = self._next_time - now
                time.sleep(sleep_duration)
                slept = sleep_duration
                now = time.monotonic()
            self._next_time = now + self.interval
        return slept


class PartSource(ABC):
    """Abstract base class for electronic component distributor sourcing clients."""

    name: str

    @abstractmethod
    def search(self, query: PartSearchQuery) -> PartSearchResult:
        """Search the distributor catalog for matching parts."""
        ...

    @abstractmethod
    def get_part(self, provider_part_id: str) -> PartDetail:
        """Fetch detailed information and pricing for a specific component ID."""
        ...

    def is_configured(self) -> bool:
        """Return True if required credentials/environment variables are present."""
        return True

    def check_configured(self) -> None:
        """Raise ProviderNotConfiguredError if provider is not configured."""
        if not self.is_configured():
            raise ProviderNotConfiguredError(self.name)
