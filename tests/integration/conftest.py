import json
import os
from collections.abc import Iterator
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from keitaro_app.config import Settings
from keitaro_app.integrations.keitaro import TrackerRecord
from keitaro_app.main import create_app

ROOT = Path(__file__).resolve().parents[2]


class TrackerStub:
    """In-memory Keitaro API double with configurable write and report failures."""

    def __init__(self) -> None:
        """Initialize the simulated catalog, records and request log."""
        self.campaigns: dict[int, TrackerRecord] = {}
        self.streams: dict[int, TrackerRecord] = {}
        self.offers = {
            number: {"id": number, "name": f"Offer {number}", "state": "active"} for number in (11, 12, 13)
        }
        self.requests: list[tuple[str, str, TrackerRecord | None]] = []
        self.fail_create_offer: str | None = None
        self.report_unavailable = False
        self.report_rows: list[dict[str, int]] = []

    def dispatch(self, request: httpx.Request) -> httpx.Response:
        """Handle one simulated tracker request and record the call."""
        assert request.headers["Api-Key"] == "test-key"
        path = request.url.path.removeprefix("/admin_api/v1/")
        method = request.method
        payload = json.loads(request.content) if request.content else None
        self.requests.append((method, path, payload))

        def ok(value: object) -> httpx.Response:
            """Wrap a simulated API result in a successful JSON response."""
            return httpx.Response(200, json=value)

        catalogs = {
            "domains": [{"id": 8, "name": "clicks.test", "is_ssl": True}],
            "groups": [{"id": 4, "name": "Campaigns"}],
            "traffic_sources": [{"id": 6, "name": "Source"}],
        }
        if path in catalogs:
            return ok(catalogs[path])
        if path == "offers":
            return ok(list(self.offers.values()))
        if path.startswith("offers/"):
            offer = self.offers.get(int(path.split("/")[1]))
            return ok(offer) if offer else httpx.Response(404)
        if path == "campaigns":
            if method == "GET":
                return ok(list(self.campaigns.values()))
            assert payload is not None
            campaign_id = len(self.campaigns) + 20
            campaign = {**payload, "id": campaign_id}
            self.campaigns[campaign_id] = campaign
            return ok(campaign)
        if path.startswith("campaigns/"):
            parts = path.split("/")
            campaign_id = int(parts[1])
            if campaign_id not in self.campaigns:
                return httpx.Response(404)
            campaign = self.campaigns[campaign_id]
            if len(parts) == 2:
                return ok(campaign)
            if parts[2] == "streams":
                return ok(
                    [stream for stream in self.streams.values() if stream["campaign_id"] == campaign_id]
                )
            if parts[2] == "enable":
                campaign["state"] = "active"
                return ok(campaign)
        if path == "streams":
            assert payload is not None
            if payload["type"] == "default" and self.fail_create_offer == "rejected":
                self.fail_create_offer = None
                return httpx.Response(406)
            stream_id = len(self.streams) + 30
            created_stream = {**payload, "id": stream_id}
            self.streams[stream_id] = created_stream
            if payload["type"] == "default" and self.fail_create_offer == "timeout":
                self.fail_create_offer = None
                raise httpx.ReadTimeout("simulated timeout after write", request=request)
            if payload["type"] == "default" and self.fail_create_offer == "uncertain":
                del self.streams[stream_id]
                raise httpx.ReadTimeout("simulated timeout before visibility", request=request)
            return ok(created_stream)
        if path.startswith("streams/"):
            stream = self.streams.get(int(path.split("/")[1]))
            if stream is None:
                return httpx.Response(404)
            if method == "PUT":
                assert payload is not None and set(payload) == {"offers"}
                stream.update(payload)
            return ok(stream)
        if path == "report/build":
            assert payload is not None
            assert payload["range"] == {"interval": "today", "timezone": "Europe/Moscow"}
            assert payload["dimensions"] == ["stream_id"]
            assert payload["metrics"] == ["clicks"]
            assert payload["filters"][0]["name"] == "campaign_id"
            return httpx.Response(500) if self.report_unavailable else ok({"rows": self.report_rows})
        raise AssertionError(f"Unexpected tracker request: {method} {path}")


@pytest.fixture(scope="session")
def database() -> Iterator[str]:
    """Create an isolated PostgreSQL schema and apply the application's migrations."""
    raw_url = os.environ.get("TEST_DATABASE_URL")
    if not raw_url:
        pytest.skip("Set TEST_DATABASE_URL to run PostgreSQL integration tests")
    engine = create_engine(raw_url)
    schema = f"test_keitaro_{uuid4().hex}"
    url = (
        make_url(raw_url)
        .update_query_dict({"options": f"-csearch_path={schema}"})
        .render_as_string(hide_password=False)
    )
    with engine.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    try:
        with pytest.MonkeyPatch.context() as env:
            env.setenv("DATABASE_URL", url)
            config = Config(str(ROOT / "alembic.ini"))
            command.upgrade(config, "head")
            command.check(config)
        yield url
    finally:
        with engine.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        engine.dispose()


@pytest.fixture
def system(database: str) -> Iterator[tuple[TestClient, TrackerStub]]:
    """Run the app against PostgreSQL and a simulated Keitaro instance."""
    tracker = TrackerStub()
    settings = Settings("https://tracker.test", "test-key", database)
    app = create_app(settings, tracker_transport=httpx.MockTransport(tracker.dispatch))
    with TestClient(app) as client:
        yield client, tracker
