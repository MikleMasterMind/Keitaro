from typing import Annotated, cast

from fastapi import APIRouter, Path, Request

from keitaro_app.api.schemas import (
    CampaignCatalogs,
    CampaignCreate,
    CampaignCreated,
    CampaignStreams,
    CampaignSummary,
    SaveOffers,
    StreamView,
)
from keitaro_app.integrations.keitaro import OfferAssignment, Tracker
from keitaro_app.services.campaigns import CampaignService, catalog_options
from keitaro_app.services.offers import OfferService

router = APIRouter(prefix="/api")
CampaignID = Annotated[int, Path(gt=0, description="Keitaro ID of the campaign.")]
StreamID = Annotated[int, Path(gt=0, description="Keitaro ID of the flow in this campaign.")]


@router.get("/catalogs", response_model=CampaignCatalogs)
def get_catalogs(request: Request) -> CampaignCatalogs:
    """Load the domains, campaign groups, traffic sources and offers for the creation form."""
    tracker = cast(Tracker, request.app.state.tracker)
    return catalog_options(tracker.catalogs(), tracker.offers())


@router.get("/campaigns", response_model=list[CampaignSummary])
def get_campaigns(request: Request) -> list[CampaignSummary]:
    """List campaigns available for selection in the offer editor."""
    tracker = cast(Tracker, request.app.state.tracker)
    return [
        CampaignSummary(id=row["id"], name=row["name"], state=row.get("state"))
        for row in tracker.campaigns()
        if row.get("state") != "deleted"
    ]


@router.post("/campaigns", status_code=201, response_model=CampaignCreated)
def create_campaign(command: CampaignCreate, request: Request) -> CampaignCreated:
    """Create a campaign and its two flows, or resume an earlier attempt with the same operation ID."""
    service = cast(CampaignService, request.app.state.campaign_service)
    return service.create(command)


@router.get("/campaigns/{campaign_id}/streams", response_model=CampaignStreams)
def get_streams(campaign_id: CampaignID, request: Request) -> CampaignStreams:
    """Load the campaign's flows, available offers and today's click counts."""
    service = cast(OfferService, request.app.state.offer_service)
    return service.list_streams(campaign_id)


@router.put("/campaigns/{campaign_id}/streams/{stream_id}/offers", response_model=StreamView)
def save_offers(
    campaign_id: CampaignID, stream_id: StreamID, command: SaveOffers, request: Request
) -> StreamView:
    """Apply the offer draft to the specified flow and return the saved state."""
    service = cast(OfferService, request.app.state.offer_service)
    changes: list[OfferAssignment] = [
        {"offer_id": item.offer_id, "state": item.state} for item in command.offers
    ]
    pins = {
        item.offer_id: item.pinned_share for item in command.offers if "pinned_share" in item.model_fields_set
    }
    return service.save(campaign_id, stream_id, command.version, changes, pins)
