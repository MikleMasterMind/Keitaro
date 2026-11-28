from collections.abc import Iterator, Mapping
from typing import Any, TypeAlias, TypedDict, overload

import httpx

# Keitaro records vary by endpoint and tracker version.
TrackerRecord: TypeAlias = dict[str, Any]
TrackerCatalogs: TypeAlias = dict[str, list[TrackerRecord]]
QueryParams: TypeAlias = Mapping[str, str | int]


class OfferAssignment(TypedDict):
    """Desired state of an offer association in a Keitaro flow."""

    offer_id: int
    state: str


class OfferWithShare(OfferAssignment):
    """Desired state and calculated traffic share sent to Keitaro."""

    share: int


class TrackerError(Exception):
    """Failure reported by Keitaro or detected while reading its response."""

    def __init__(self, message: str, status: int | None = None) -> None:
        """Store the message and upstream HTTP status, if one was received."""
        super().__init__(message)
        self.status = status

    @property
    def rejected(self) -> bool:
        """Indicate whether the upstream status explicitly rejected the request."""
        return self.status in {400, 401, 402, 403, 404, 405, 406, 422, 429}


class Tracker:
    """HTTP adapter for the Keitaro Admin API endpoints used by the app."""

    def __init__(self, client: httpx.Client) -> None:
        """Accept a configured HTTP client pointed at the Admin API base URL."""
        self.client = client

    @overload
    def _request(
        self,
        method: str,
        path: str,
        expected: type[dict[str, Any]],
        *,
        params: QueryParams | None = None,
        json: object = None,
    ) -> TrackerRecord: ...

    @overload
    def _request(
        self,
        method: str,
        path: str,
        expected: type[list[TrackerRecord]],
        *,
        params: QueryParams | None = None,
        json: object = None,
    ) -> list[TrackerRecord]: ...

    def _request(
        self,
        method: str,
        path: str,
        expected: type[dict[str, Any]] | type[list[TrackerRecord]],
        *,
        params: QueryParams | None = None,
        json: object = None,
    ) -> TrackerRecord | list[TrackerRecord]:
        """Send an Admin API request and validate the expected JSON response shape."""
        try:
            response = self.client.request(method, path, params=params, json=json)
            response.raise_for_status()
            data = response.json()
        except httpx.HTTPStatusError as error:
            raise TrackerError(
                f"Keitaro вернул HTTP {error.response.status_code}.", error.response.status_code
            ) from error
        except httpx.TimeoutException as error:
            raise TrackerError("Истекло время ожидания ответа Keitaro.") from error
        except (httpx.RequestError, ValueError) as error:
            raise TrackerError("Не удалось получить корректный ответ Keitaro.") from error
        if not isinstance(data, expected) or (
            expected is list and any(not isinstance(item, dict) for item in data)
        ):
            raise TrackerError("Keitaro вернул неожиданный формат данных.")
        return data

    def catalogs(self) -> TrackerCatalogs:
        """Fetch tracking domains, campaign groups and traffic sources."""
        return {
            "domains": self._request("GET", "domains", list),
            "groups": self._request("GET", "groups", list, params={"type": "campaigns"}),
            "sources": self._request("GET", "traffic_sources", list),
        }

    def offers(self) -> list[TrackerRecord]:
        """List the offers returned by the tracker catalog."""
        return self._request("GET", "offers", list)

    def offer(self, offer_id: int) -> TrackerRecord:
        """Fetch one offer by its Keitaro ID."""
        return self._request("GET", f"offers/{offer_id}", dict)

    def campaigns(self) -> Iterator[TrackerRecord]:
        """Yield campaign records across all pages and detect repeated pages."""
        offset = 0
        limit = 100
        previous_page = None
        while True:
            page = self._request("GET", "campaigns", list, params={"offset": offset, "limit": limit})
            ids = [item["id"] for item in page]
            if ids and ids == previous_page:
                raise TrackerError("Keitaro повторил страницу списка кампаний.")
            yield from page
            if len(page) < limit:
                break
            offset += len(page)
            previous_page = ids

    def campaign(self, campaign_id: int) -> TrackerRecord:
        """Read one campaign by its Keitaro ID."""
        return self._request("GET", f"campaigns/{campaign_id}", dict)

    def create_campaign(self, payload: Mapping[str, object]) -> TrackerRecord:
        """Post the supplied campaign settings to Keitaro."""
        return self._request("POST", "campaigns", dict, json=payload)

    def enable_campaign(self, campaign_id: int) -> TrackerRecord:
        """Activate an existing campaign in Keitaro."""
        return self._request("POST", f"campaigns/{campaign_id}/enable", dict)

    def streams(self, campaign_id: int) -> list[TrackerRecord]:
        """List the flows belonging to a campaign."""
        return self._request("GET", f"campaigns/{campaign_id}/streams", list)

    def stream(self, stream_id: int) -> TrackerRecord:
        """Read the current settings of a single flow."""
        return self._request("GET", f"streams/{stream_id}", dict)

    def create_stream(self, payload: Mapping[str, object]) -> TrackerRecord:
        """Create a flow using the supplied routing settings."""
        return self._request("POST", "streams", dict, json=payload)

    def save_offers(self, stream_id: int, offers: list[OfferWithShare]) -> TrackerRecord:
        """Replace the flow's offer associations with the submitted list."""
        return self._request("PUT", f"streams/{stream_id}", dict, json={"offers": offers})

    def clicks_today(self, campaign_id: int, timezone: str) -> dict[int, int]:
        """Fetch click counts keyed by flow ID for the current reporting day."""
        response = self._request(
            "POST",
            "report/build",
            dict,
            json={
                "range": {"interval": "today", "timezone": timezone},
                "dimensions": ["stream_id"],
                "metrics": ["clicks"],
                "filters": [{"name": "campaign_id", "operator": "EQUALS", "expression": campaign_id}],
            },
        )
        try:
            rows = response["rows"]
            if not isinstance(rows, list):
                raise TypeError
            clicks = {}
            for row in rows:
                stream_id = int(row["stream_id"])
                count = int(row["clicks"])
                if count < 0 or stream_id in clicks:
                    raise ValueError
                clicks[stream_id] = count
            return clicks
        except (KeyError, TypeError, ValueError) as error:
            raise TrackerError("Keitaro вернул неожиданный формат отчёта.") from error
