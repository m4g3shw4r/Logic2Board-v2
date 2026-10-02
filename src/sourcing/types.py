"""Shared data models for component sourcing providers.

Defines Pydantic v2 models for queries, candidates, pricing tiers, part details,
and EasyEDA component symbols/footprints.
"""

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class PriceBreak(BaseModel):
    """Volume pricing tier for a component."""

    model_config = ConfigDict(populate_by_name=True, extra="allow")

    quantity: int = Field(ge=1, description="Minimum quantity for this price break")
    unit_price_usd: float = Field(ge=0.0, description="Unit price in USD")


class PartAttribute(BaseModel):
    """Single parametric attribute with optional measurement unit."""

    model_config = ConfigDict(populate_by_name=True, extra="allow")

    name: str = Field(description="Attribute name (e.g. Resistance, Voltage Rating)")
    value: str = Field(description="Attribute value (e.g. 10k, 50V)")
    unit: str | None = Field(default=None, description="Optional unit of measurement")


class PartSearchQuery(BaseModel):
    """Standardized search query across all component sourcing providers."""

    model_config = ConfigDict(populate_by_name=True, extra="allow")

    keywords: str = Field(description="Search keywords or part number")
    category: str | None = Field(default=None, description="Category filter")
    package: str | None = Field(default=None, description="Package / footprint filter")
    min_stock: int = Field(default=0, ge=0, description="Minimum stock filter")
    max_results: int = Field(default=20, ge=1, le=100, description="Maximum number of results")
    parameters: dict[str, str] = Field(
        default_factory=dict,
        description="Parametric filter key-values (e.g. {'resistance': '10k', 'tolerance': '1%'})",
    )


class PartCandidate(BaseModel):
    """Component candidate returned by search queries."""

    model_config = ConfigDict(populate_by_name=True, extra="allow")

    provider: str = Field(description="Provider name (lcsc, mouser, octopart, digikey)")
    provider_part_id: str = Field(description="Provider-specific part ID (e.g. LCSC code, Mouser PN)")
    mpn: str = Field(description="Manufacturer Part Number")
    manufacturer: str = Field(description="Manufacturer name")
    description: str = Field(default="", description="Component description")
    package_code: str = Field(default="", description="Package code / case size (e.g. 0805, SOIC-8)")
    package_pin_count: int | None = Field(default=None, ge=1, description="Pin count if known")
    stock: int = Field(default=0, description="Available stock quantity")
    minimum_order_qty: int = Field(default=1, ge=1, description="Minimum order quantity")
    price_breaks: list[PriceBreak] = Field(default_factory=list, description="Volume pricing tiers")
    datasheet_url: str | None = Field(default=None, description="Datasheet URL if available")
    lifecycle_status: str | None = Field(
        default=None,
        description="Component lifecycle status (e.g. active, nrnd, obsolete, unknown)",
    )
    parameters: dict[str, str] = Field(default_factory=dict, description="Parametric specifications")
    is_jlcpcb_basic: bool | None = Field(
        default=None,
        description="Whether part is a JLCPCB Basic component (no setup fee charged during SMT assembly)",
    )


class PartDetail(PartCandidate):
    """Comprehensive component detail extending PartCandidate."""

    attributes: list[PartAttribute] = Field(default_factory=list, description="Detailed attributes")
    image_url: str | None = Field(default=None, description="Component image URL")
    compliance: list[str] = Field(default_factory=list, description="Compliance certifications (RoHS, REACH, etc.)")


class PartSearchResult(BaseModel):
    """Result envelope for provider search queries."""

    model_config = ConfigDict(populate_by_name=True, extra="allow")

    provider: str = Field(description="Provider name")
    results: list[PartCandidate] = Field(default_factory=list, description="List of matching candidates")
    query_time_ms: int = Field(default=0, ge=0, description="Query execution time in milliseconds")


class EasyedaComponent(BaseModel):
    """Schematic symbol and PCB footprint data fetched from EasyEDA."""

    model_config = ConfigDict(populate_by_name=True, extra="allow")

    lcsc_code: str = Field(description="LCSC part number (e.g. C25804)")
    symbol_json: dict[str, Any] = Field(default_factory=dict, description="EasyEDA schematic symbol JSON")
    footprint_json: dict[str, Any] = Field(default_factory=dict, description="EasyEDA PCB footprint JSON")
    model_3d_url: str | None = Field(default=None, description="3D model URL or identifier")
    raw_response: dict[str, Any] = Field(default_factory=dict, description="Raw API response JSON")
