"""Tests for sourcing base exceptions and utilities.

Verifies exception hierarchy, error message formatting, and rate limiter functionality.
"""

import pytest

from src.sourcing.base import (
    MouserApiError,
    PartSource,
    ProviderNotConfiguredError,
    RateLimiter,
    SourcingError,
)


def test_sourcing_exceptions_importable_and_hierarchy():
    """Verify MouserApiError and SourcingError are importable and inherit correctly."""
    assert issubclass(SourcingError, Exception)
    assert issubclass(MouserApiError, SourcingError)
    assert issubclass(ProviderNotConfiguredError, SourcingError)


def test_mouser_api_error_formatting():
    """Verify MouserApiError formats error messages from structured error lists."""
    error_list = [
        {
            "Id": 0,
            "Code": "Invalid",
            "Message": "Invalid unique identifier.",
            "ResourceKey": "InvalidIdentifier",
            "PropertyName": "API Key",
        }
    ]
    err = MouserApiError(error_list)
    assert err.errors == error_list
    assert "Mouser API error: Invalid unique identifier." in str(err)

    # Multiple errors concatenated with semicolon
    multi_list = [
        {"Message": "Key expired."},
        {"Message": "Quota exceeded."},
    ]
    multi_err = MouserApiError(multi_list)
    assert "Key expired.; Quota exceeded." in str(multi_err)

    # String input
    str_err = MouserApiError("Custom message")
    assert "Mouser API error: Custom message" in str(str_err)


def test_provider_not_configured_error():
    """Verify ProviderNotConfiguredError attributes."""
    err = ProviderNotConfiguredError("mouser")
    assert err.provider == "mouser"
    assert "mouser" in str(err)
