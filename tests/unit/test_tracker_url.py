import httpx
import pytest
from fastapi.testclient import TestClient

from keitaro_app.main import create_app


@pytest.mark.parametrize("suffix", ["", "/", "/admin_api/v1", "/admin_api/v1/"])
def test_tracker_url_uses_one_admin_api_path(monkeypatch: pytest.MonkeyPatch, suffix: str) -> None:
    """Send campaign requests to the same endpoint for both supported URL formats."""
    monkeypatch.setenv("KEITARO_URL", f"https://tracker.example.com{suffix}")
    monkeypatch.setenv("KEITARO_API_KEY", "test-key")
    monkeypatch.setenv("KEITARO_REPORT_TIMEZONE", "UTC")
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://keitaro@localhost/keitaro_test")

    def tracker_response(request: httpx.Request) -> httpx.Response:
        """Return a response only for the expected campaign endpoint."""
        assert request.url.copy_with(query=None) == "https://tracker.example.com/admin_api/v1/campaigns"
        return httpx.Response(200, json=[])

    with TestClient(create_app(tracker_transport=httpx.MockTransport(tracker_response))) as client:
        response = client.get("/api/campaigns")

    assert response.status_code == 200
    assert response.json() == []
