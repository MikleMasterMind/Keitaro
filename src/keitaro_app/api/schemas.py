from typing import Literal
from uuid import UUID

import pycountry
from pydantic import BaseModel, ConfigDict, Field, PositiveInt, field_validator


class Input(BaseModel):
    """Base for request bodies with strict field names and trimmed strings."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class CampaignCreate(Input):
    """Inputs for creating a campaign with a country redirect and an offer flow."""

    operation_id: UUID = Field(
        description="Client-generated ID to reuse when retrying the same campaign creation."
    )
    name: str = Field(min_length=1, max_length=255, description="Campaign name displayed in Keitaro.")
    country: str = Field(description="ISO 3166-1 alpha-2 country code for traffic redirected to Google.")
    offer_id: PositiveInt = Field(description="Keitaro offer ID for traffic outside the selected country.")
    domain_id: PositiveInt = Field(description="Keitaro tracking domain ID for the campaign link.")
    group_id: PositiveInt = Field(description="Keitaro campaign group ID.")
    source_id: PositiveInt = Field(description="Keitaro traffic source ID.")

    @field_validator("country")
    @classmethod
    def country_code(cls, value: str) -> str:
        """Normalize a valid two-letter country code to uppercase."""
        code = value.upper()
        if len(code) != 2 or pycountry.countries.get(alpha_2=code) is None:
            raise ValueError("Укажите двухбуквенный код страны ISO 3166-1.")
        return code


class OfferChange(Input):
    """Desired state of one offer association in a flow."""

    offer_id: PositiveInt = Field(description="Keitaro ID of the offer attached to the flow.")
    state: Literal["active", "disabled"] = Field(
        description="Whether the flow can route traffic to this offer."
    )
    pinned_share: int | None = Field(
        default=None,
        strict=True,
        ge=1,
        le=100,
        description="Fixed whole percentage for an active offer. Null returns it to automatic allocation; omission keeps an existing pin.",
    )


class SaveOffers(Input):
    """Complete offer draft submitted for an existing flow."""

    version: str = Field(
        pattern=r"^[a-f0-9]{64}$",
        description="Version returned when the flow was loaded, used to detect conflicting edits.",
    )
    offers: list[OfferChange] = Field(
        min_length=1,
        description="Ordered draft of offer associations, including active and disabled entries.",
    )


class CatalogEntry(BaseModel):
    """Named Keitaro record used in a selection list."""

    id: int = Field(description="Keitaro ID of the record.")
    name: str = Field(description="Display name from Keitaro.")


class CampaignCatalogs(BaseModel):
    """Available selections for campaign creation."""

    domains: list[CatalogEntry] = Field(description="Tracking domains available for a new campaign.")
    groups: list[CatalogEntry] = Field(description="Available campaign groups.")
    sources: list[CatalogEntry] = Field(description="Available traffic sources.")
    offers: list[CatalogEntry] = Field(description="Active offers available for a new campaign.")


class CampaignSummary(CatalogEntry):
    """Existing campaign available in the offer editor."""

    state: str | None = Field(description="Keitaro campaign status, or null when omitted by the tracker.")


class CampaignCreated(BaseModel):
    """Result returned once the campaign and both flows are active."""

    id: int = Field(description="Keitaro ID of the campaign.")
    url: str = Field(description="Tracking link on the selected campaign domain.")
    operation_id: UUID = Field(description="Creation operation ID supplied in the request.")


class OfferView(BaseModel):
    """Offer association as displayed in the editor."""

    offer_id: int = Field(description="Keitaro ID of the attached offer.")
    name: str = Field(description="Offer name, with an ID-based label if the catalog entry is unavailable.")
    state: str = Field(description="Keitaro status of the association, usually active or disabled.")
    share: int = Field(description="Effective traffic share as an integer percentage, zero when disabled.")
    pinned_share: int | None = Field(
        default=None, description="Saved fixed percentage, or null for automatic allocation."
    )


class StreamView(BaseModel):
    """Flow configuration and click data used by the editor."""

    id: int = Field(description="Keitaro ID of the flow.")
    name: str = Field(description="Flow name from Keitaro.")
    state: str | None = Field(description="Keitaro flow status, or null when omitted by the tracker.")
    editable: bool = Field(description="Whether the flow schema and status allow offer editing.")
    version: str = Field(description="Version to send back when saving offer changes.")
    offers: list[OfferView] = Field(
        description="Associated offers with active rows shown before disabled rows."
    )
    clicks_today: int | None = Field(
        description="Clicks for the current reporting day, or null if the report is unavailable or was not fetched.",
    )


class CampaignStreams(BaseModel):
    """Flows, offer selections and reporting context for an existing campaign."""

    streams: list[StreamView] = Field(description="Campaign flows visible in the editor.")
    catalog: list[CatalogEntry] = Field(description="Active Keitaro offers available for editing.")
    timezone: str = Field(description="IANA time zone used to determine the current reporting day.")
