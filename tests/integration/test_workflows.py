from __future__ import annotations

from typing import TYPE_CHECKING, cast
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from keitaro_app.api.schemas import StreamView

if TYPE_CHECKING:
    from conftest import TrackerStub


def campaign_request() -> dict[str, str | int]:
    """Build a valid creation request with a fresh operation ID."""
    return {
        "operation_id": str(uuid4()),
        "name": "test_efanov_company_01",
        "country": "de",
        "offer_id": 11,
        "domain_id": 8,
        "group_id": 4,
        "source_id": 6,
    }


def test_input_and_catalog_validation_precede_writes(system: tuple[TestClient, TrackerStub]) -> None:
    """Check that invalid form values cause no remote writes."""
    client, tracker = system
    payload = campaign_request()
    assert client.post("/api/campaigns", json={**payload, "country": "ZZ"}).status_code == 422
    assert client.post("/api/campaigns", json={**payload, "domain_id": 999}).status_code == 422
    assert client.post("/api/campaigns", json={**payload, "offer_id": 999}).status_code == 422
    assert not [item for item in tracker.requests if item[0] == "POST"]


@pytest.mark.parametrize(("failure", "status"), [("rejected", 502), ("timeout", 503)])
def test_retry_recovers_campaign_and_flows_without_duplicates(
    system: tuple[TestClient, TrackerStub], failure: str, status: int
) -> None:
    """Check recovery after a rejected write or a timeout after the write."""
    client, tracker = system
    tracker.fail_create_offer = failure
    payload = campaign_request()
    assert client.post("/api/campaigns", json=payload).status_code == status
    assert len(tracker.campaigns) == 1
    campaign = next(iter(tracker.campaigns.values()))
    assert campaign["state"] == "disabled"

    response = client.post("/api/campaigns", json=payload)
    assert response.status_code == 201, response.text
    assert response.json()["url"].startswith("https://clicks.test/kt-")
    assert campaign["state"] == "active"
    assert campaign["domain_id"] == 8 and campaign["group_id"] == "4" and campaign["traffic_source_id"] == 6
    assert len(tracker.campaigns) == 1
    geo, fallback = tracker.streams.values()
    assert geo["type"] == "regular"
    assert geo["action_payload"] == "https://www.google.com/"
    assert geo["filters"] == [{"name": "country", "mode": "accept", "payload": ["DE"]}]
    assert fallback["type"] == "default" and fallback["offers"] == [
        {"offer_id": 11, "state": "active", "share": 100}
    ]
    calls = list(tracker.requests)
    assert client.post("/api/campaigns", json=payload).json() == response.json()
    assert client.post("/api/campaigns", json={**payload, "country": "FR"}).status_code == 409
    assert tracker.requests == calls


def test_uncertain_write_with_no_visible_result_is_not_resent(system: tuple[TestClient, TrackerStub]) -> None:
    """Check that an unresolved attempt does not create a duplicate flow."""
    client, tracker = system
    tracker.fail_create_offer = "uncertain"
    payload = campaign_request()

    assert client.post("/api/campaigns", json=payload).status_code == 503
    assert client.post("/api/campaigns", json=payload).status_code == 503

    creates = [
        body
        for method, route, body in tracker.requests
        if method == "POST" and route == "streams" and body is not None
    ]
    assert [entry["type"] for entry in creates] == ["regular", "default"]
    assert next(iter(tracker.campaigns.values()))["state"] == "disabled"


def test_create_and_editor_entrypoints(system: tuple[TestClient, TrackerStub]) -> None:
    """Exercise campaign creation, reporting, offer edits and stale-version handling."""
    client, tracker = system
    page = client.get("/")
    assert page.status_code == 200 and 'id="save-offers"' in page.text
    assert client.get("/static/editor.js").status_code == 200
    tracker.offers[14] = {"id": 14, "name": "Disabled offer", "state": "disabled"}
    catalogs = client.get("/api/catalogs").json()
    assert catalogs["domains"] == [{"id": 8, "name": "clicks.test"}]
    assert catalogs["offers"] == [{"id": number, "name": f"Offer {number}"} for number in (11, 12, 13)]

    created = client.post("/api/campaigns", json=campaign_request()).json()
    campaign_id = created["id"]
    assert client.get("/api/campaigns").json()[0]["id"] == campaign_id

    list_path = f"/api/campaigns/{campaign_id}/streams"

    def load() -> StreamView:
        """Read the campaign's editable flow and its current version."""
        result = client.get(list_path).json()
        return StreamView.model_validate(next(stream for stream in result["streams"] if stream["editable"]))

    initial = load()
    assert initial.clicks_today == 0
    tracker.report_rows = [{"stream_id": initial.id, "clicks": 42}]
    assert load().clicks_today == 42
    tracker.report_unavailable = True
    assert load().clicks_today is None
    assert not any(method == "PUT" for method, _, _ in tracker.requests)

    path = f"{list_path}/{initial.id}/offers"

    def save(
        version: str, states: dict[int, str], pins: dict[int, int | None] | None = None
    ) -> httpx.Response:
        """Submit offer states and optional pin changes against a flow version."""
        pins = pins or {}
        body = {
            "version": version,
            "offers": [
                {
                    "offer_id": number,
                    "state": state,
                    **({"pinned_share": pins[number]} if number in pins else {}),
                }
                for number, state in states.items()
            ],
        }
        return cast(httpx.Response, client.put(path, json=body))

    added = save(initial.version, {11: "active", 12: "active", 13: "active"})
    assert added.status_code == 200, added.text
    assert [item["share"] for item in added.json()["offers"]] == [34, 33, 33]
    assert save(initial.version, {11: "disabled", 12: "active", 13: "active"}).status_code == 409
    assert save(added.json()["version"], {11: "active", 12: "active"}).status_code == 422
    assert save(added.json()["version"], {11: "disabled", 12: "disabled", 13: "disabled"}).status_code == 422

    disabled = save(added.json()["version"], {11: "disabled", 12: "active", 13: "active"})
    assert disabled.status_code == 200, disabled.text
    persisted = load()
    assert [(item.offer_id, item.share, item.state) for item in persisted.offers] == [
        (12, 50, "active"),
        (13, 50, "active"),
        (11, 0, "disabled"),
    ]
    restored = save(persisted.version, {12: "active", 13: "active", 11: "active"})
    assert restored.status_code == 200, restored.text
    assert [(item.offer_id, item.share) for item in load().offers] == [(12, 34), (13, 33), (11, 33)]

    states = {12: "active", 13: "active", 11: "active"}
    current = load()
    writes = sum(method == "PUT" for method, _, _ in tracker.requests)
    assert save(current.version, states, {12: 60, 13: 50}).status_code == 422
    assert save(current.version, states, {12: 101}).status_code == 422
    pinned = save(current.version, states, {12: 34})
    assert pinned.status_code == 200, pinned.text
    assert sum(method == "PUT" for method, _, _ in tracker.requests) == writes
    assert save(current.version, states, {12: None}).status_code == 409

    pinned = save(load().version, states, {12: 65})
    assert pinned.status_code == 200, pinned.text
    assert [(item.offer_id, item.share, item.pinned_share) for item in load().offers] == [
        (12, 65, 65),
        (13, 18, None),
        (11, 17, None),
    ]
    changed = save(load().version, {**states, 11: "disabled"})
    assert changed.status_code == 200, changed.text
    assert [(item.share, item.pinned_share) for item in load().offers] == [(65, 65), (35, None), (0, None)]
    changed = save(load().version, {**states, 12: "disabled"})
    assert changed.status_code == 200, changed.text
    assert [(item.share, item.pinned_share) for item in load().offers] == [(50, None), (50, None), (0, None)]
    active = {13: "active", 11: "active", 12: "disabled"}
    assert save(load().version, active, {13: 80}).status_code == 200
    assert save(load().version, active, {13: None}).status_code == 200
    assert [(item.share, item.pinned_share) for item in load().offers] == [(50, None), (50, None), (0, None)]


def test_operation_lock_survives_journal_commits(database: str) -> None:
    """Verify that a concurrent session cannot acquire the same operation lock."""
    from sqlalchemy import create_engine

    from keitaro_app.db.journal import operation_lock
    from keitaro_app.services.errors import ServiceError

    engine = create_engine(database)
    operation_id = uuid4()
    try:
        with operation_lock(engine, "campaign", operation_id) as session:
            session.commit()
            with pytest.raises(ServiceError) as conflict:
                with operation_lock(engine, "campaign", operation_id):
                    pytest.fail("Concurrent request acquired the same lock")
            assert conflict.value.status == 409
        with operation_lock(engine, "campaign", operation_id):
            pass
    finally:
        engine.dispose()
