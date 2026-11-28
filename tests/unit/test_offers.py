import pytest

from keitaro_app.integrations.keitaro import OfferAssignment
from keitaro_app.services.errors import ServiceError
from keitaro_app.services.offers import distribute_shares, stream_version


def offer(offer_id: int, state: str = "active") -> OfferAssignment:
    """Build an offer association with a given ID and state."""
    return {"offer_id": offer_id, "state": state}


def test_active_offers_share_all_traffic_and_disabled_offers_move_down() -> None:
    """Check effective shares and the ordering of disabled offers."""
    updated = distribute_shares([offer(1), offer(2, "disabled"), offer(3), offer(4)])
    assert [(item["offer_id"], item["share"]) for item in updated] == [(1, 34), (3, 33), (4, 33), (2, 0)]


def test_fixed_share_is_preserved_while_automatic_offers_split_the_remainder() -> None:
    """Keep the pin and distribute the remaining whole percentages in order."""
    updated = distribute_shares([offer(1), offer(2), offer(3), offer(4, "disabled")], {2: 35})
    assert [(item["offer_id"], item["share"]) for item in updated] == [(1, 33), (2, 35), (3, 32), (4, 0)]


@pytest.mark.parametrize("pins", [{1: 60, 2: 50}, {1: 40, 2: 50}])
def test_invalid_pinned_totals(pins: dict[int, int]) -> None:
    """Reject overflow and unused traffic when all active offers are pinned."""
    with pytest.raises(ServiceError) as error:
        distribute_shares([offer(1), offer(2)], pins)
    assert error.value.status == 422


@pytest.mark.parametrize("offers", [[offer(1, "disabled")], [offer(1), offer(1)]])
def test_invalid_offer_sets(offers: list[OfferAssignment]) -> None:
    """Check that duplicate and all-disabled offer lists are rejected."""
    with pytest.raises(ServiceError) as error:
        distribute_shares(offers)
    assert error.value.status == 422


def test_version_changes_when_offer_status_changes() -> None:
    """Check that a state change produces a new editor version."""
    stream = {"id": 1, "offers": [{**offer(2), "share": 100}]}
    changed = {**stream, "offers": [{**offer(2, "disabled"), "share": 100}]}
    assert stream_version(stream) != stream_version(changed)
