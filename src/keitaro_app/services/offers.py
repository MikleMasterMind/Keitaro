import hashlib
import json
import logging
from collections.abc import Mapping, Sequence
from typing import TypeVar

from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from keitaro_app.api.schemas import CampaignStreams, CatalogEntry, OfferView, StreamView
from keitaro_app.db.journal import StreamOfferPins, operation_lock
from keitaro_app.integrations.keitaro import (
    OfferAssignment,
    OfferWithShare,
    Tracker,
    TrackerError,
    TrackerRecord,
)
from keitaro_app.services.campaigns import enabled
from keitaro_app.services.errors import ServiceError

logger = logging.getLogger(__name__)
OfferRow = TypeVar("OfferRow", bound=Mapping[str, object])


def ordered_offers(offers: Sequence[OfferRow]) -> list[OfferRow]:
    """Place active offers first while preserving the order within each status."""
    return sorted(offers, key=lambda item: item["state"] != "active")


def distribute_shares(
    offers: Sequence[OfferAssignment], pins: Mapping[int, int] | None = None
) -> list[OfferWithShare]:
    """Keep fixed percentages and split the remaining share among automatic offers.

    Shares use whole percentages. Assign remainder points in active offer
    order and give disabled offers zero.
    """
    ids = [offer["offer_id"] for offer in offers]
    if len(ids) != len(set(ids)):
        raise ServiceError(422, "Оффер можно добавить только один раз.")
    fixed = pins or {}
    active = [offer["offer_id"] for offer in offers if offer["state"] == "active"]
    if not active:
        raise ServiceError(422, "В потоке должен остаться хотя бы один активный оффер.")
    automatic = [offer_id for offer_id in active if offer_id not in fixed]
    remaining = 100 - sum(fixed.values())
    if remaining < 0:
        raise ServiceError(422, "Закреплённые доли в сумме превышают 100%.")
    if remaining and not automatic:
        raise ServiceError(422, "Если все доли закреплены, их сумма должна быть 100%.")
    share, remainder = divmod(remaining, len(automatic)) if automatic else (0, 0)
    shares = {**fixed}
    shares.update({offer_id: share + int(index < remainder) for index, offer_id in enumerate(automatic)})
    return [{**offer, "share": shares.get(offer["offer_id"], 0)} for offer in ordered_offers(offers)]


def confirmed_pins(stream: TrackerRecord, saved: Mapping[str, int]) -> dict[int, int]:
    """Read saved pins that still match the active percentages in Keitaro."""
    pins = {}
    for offer in stream.get("offers") or []:
        share = saved.get(str(offer["offer_id"]))
        if offer["state"] == "active" and share is not None and offer["share"] == share:
            pins[offer["offer_id"]] = share
    return pins


def stream_version(stream: TrackerRecord, pins: Mapping[int, int] | None = None) -> str:
    """Hash the flow identity, status and offer assignments for conflict detection."""
    config = {key: stream.get(key) for key in ("id", "campaign_id", "schema", "state", "updated_at")}
    config["offers"] = [
        {key: item.get(key) for key in ("offer_id", "state", "share")} for item in stream.get("offers") or []
    ]
    if pins:
        config["pinned_shares"] = dict(pins)
    return hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()


def editable(stream: Mapping[str, object]) -> bool:
    """Check whether the flow supports updating its offer associations."""
    return stream.get("schema") == "landings" and stream.get("state") != "deleted"


def stream_view(
    stream: TrackerRecord, names: Mapping[int, str], clicks: int | None, pins: Mapping[int, int]
) -> StreamView:
    """Build an editor view with effective shares, offer names and click counts."""
    offers = [
        {
            "offer_id": offer["offer_id"],
            "name": names.get(offer["offer_id"], f"Оффер #{offer['offer_id']}"),
            "state": offer["state"],
            "share": offer["share"] if offer["state"] == "active" else 0,
            "pinned_share": pins.get(offer["offer_id"]),
        }
        for offer in stream.get("offers") or []
    ]
    return StreamView(
        id=stream["id"],
        name=stream["name"],
        state=stream.get("state"),
        editable=editable(stream),
        version=stream_version(stream, pins),
        offers=[OfferView.model_validate(offer) for offer in ordered_offers(offers)],
        clicks_today=clicks,
    )


class OfferService:
    """Load and update offer associations through Keitaro."""

    def __init__(self, tracker: Tracker, engine: Engine, timezone: str) -> None:
        """Set the tracker client, database engine and time zone for the editor."""
        self.tracker = tracker
        self.engine = engine
        self.timezone = timezone

    def list_streams(self, campaign_id: int) -> CampaignStreams:
        """Load flow settings and catalog data even when the click report is unavailable."""
        streams = self.tracker.streams(campaign_id)
        catalog = self.tracker.offers()
        names = {offer["id"]: offer["name"] for offer in catalog}
        stream_ids = [stream["id"] for stream in streams if editable(stream)]
        saved_pins: dict[int, dict[str, int]] = {}
        if stream_ids:
            with Session(self.engine) as session:
                pins_query = select(StreamOfferPins).where(StreamOfferPins.stream_id.in_(stream_ids))
                saved_pins = {row.stream_id: row.shares for row in session.scalars(pins_query)}
        counts: dict[int, int] | None
        try:
            counts = self.tracker.clicks_today(campaign_id, self.timezone)
        except TrackerError as error:
            logger.warning("Keitaro report failed for campaign %s: %s", campaign_id, error)
            counts = None
        return CampaignStreams(
            streams=[
                stream_view(
                    stream,
                    names,
                    counts.get(stream["id"], 0) if counts is not None else None,
                    confirmed_pins(stream, saved_pins.get(stream["id"], {})),
                )
                for stream in streams
                if stream.get("state") != "deleted"
            ],
            catalog=[CatalogEntry(id=offer["id"], name=offer["name"]) for offer in catalog if enabled(offer)],
            timezone=self.timezone,
        )

    def save(
        self,
        campaign_id: int,
        stream_id: int,
        version: str,
        changes: Sequence[OfferAssignment],
        pin_changes: Mapping[int, int | None],
    ) -> StreamView:
        """Validate, apply and confirm a versioned offer update under a per-flow lock."""
        with operation_lock(self.engine, "stream", stream_id) as session:
            stream = self.tracker.stream(stream_id)
            if stream["campaign_id"] != campaign_id:
                raise ServiceError(404, "Поток не найден в этой кампании.")
            if not editable(stream):
                raise ServiceError(422, "Этот поток не поддерживает редактирование офферов.")
            saved_pins = session.get(StreamOfferPins, stream_id)
            previous_pins = confirmed_pins(stream, saved_pins.shares if saved_pins else {})
            if version != stream_version(stream, previous_pins):
                raise ServiceError(409, "Поток изменился. Загрузите актуальные данные.")
            catalog = self.tracker.offers()
            names = {offer["id"]: offer["name"] for offer in catalog}
            current = stream_view(stream, names, None, previous_pins)
            previous = {offer.offer_id: offer.state for offer in current.offers}
            pins = {}
            for offer in changes:
                offer_id = offer["offer_id"]
                if (
                    offer["state"] == "active"
                    and (fixed := pin_changes.get(offer_id, previous_pins.get(offer_id))) is not None
                ):
                    pins[offer_id] = fixed
            updated = distribute_shares(changes, pins)
            desired = {offer["offer_id"]: offer["state"] for offer in updated}
            if previous.keys() - desired.keys():
                raise ServiceError(422, "Деактивированные офферы должны остаться в списке.")
            available = {offer["id"] for offer in catalog if enabled(offer)}
            for offer_id, state in desired.items():
                if offer_id not in previous or (state == "active" and previous[offer_id] != state):
                    if offer_id not in available:
                        raise ServiceError(422, f"Оффер #{offer_id} недоступен в Keitaro.")
            if desired == previous and pins == previous_pins:
                return current

            actual = {item.offer_id: (item.state, item.share) for item in current.offers}
            expected = {item["offer_id"]: (item["state"], item["share"]) for item in updated}
            if actual != expected:
                self.tracker.save_offers(stream_id, updated)
                stream = self.tracker.stream(stream_id)
                confirmed = stream_view(stream, names, None, pins)
                if {item.offer_id: (item.state, item.share) for item in confirmed.offers} != expected:
                    raise ServiceError(
                        502, "Доли или статусы в Keitaro отличаются от запроса. Обновите список."
                    )
            if pins:
                shares = {str(offer_id): share for offer_id, share in pins.items()}
                session.merge(StreamOfferPins(stream_id=stream_id, shares=shares))
            elif saved_pins is not None:
                session.delete(saved_pins)
            session.commit()
            return stream_view(stream, names, None, pins)
