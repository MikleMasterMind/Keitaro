import json
from collections.abc import Callable, Mapping
from functools import partial
from typing import Literal, TypeAlias, cast
from urllib.parse import quote, urlsplit

from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from keitaro_app.api.schemas import CampaignCatalogs, CampaignCreate, CampaignCreated
from keitaro_app.db.journal import CampaignOperation, CampaignParameters, operation_lock
from keitaro_app.integrations.keitaro import Tracker, TrackerCatalogs, TrackerError, TrackerRecord
from keitaro_app.services.errors import ServiceError

FlowIDField: TypeAlias = Literal["geo_stream_id", "offer_stream_id"]

GOOGLE_URL = "https://www.google.com/"


def enabled(record: Mapping[str, object]) -> bool:
    """Treat active records and records with no status as available."""
    return record.get("state", "active") == "active"


def catalog_options(catalogs: TrackerCatalogs, offers: list[TrackerRecord]) -> CampaignCatalogs:
    """Prepare available Keitaro records for the campaign form's selection lists."""
    return CampaignCatalogs.model_validate(
        {
            key: [{"id": int(item["id"]), "name": item["name"]} for item in items if enabled(item)]
            for key, items in {**catalogs, "offers": offers}.items()
        }
    )


class CampaignService:
    """Create and verify campaigns while journaling progress across retries."""

    def __init__(self, tracker: Tracker, engine: Engine) -> None:
        """Set the tracker client and database engine used for campaign operations."""
        self.tracker = tracker
        self.engine = engine

    def create(self, command: CampaignCreate) -> CampaignCreated:
        """Start or resume campaign creation under the client-supplied operation ID."""
        request = cast(CampaignParameters, command.model_dump(exclude={"operation_id"}))
        with operation_lock(self.engine, "campaign", command.operation_id) as session:
            operation = session.get(CampaignOperation, command.operation_id)
            if operation is None:
                domain = self._validate(command)
                alias = f"kt-{command.operation_id.hex}"
                domain_name = domain["name"]
                parsed = urlsplit(domain_name if "://" in domain_name else f"//{domain_name}")
                if not parsed.hostname or parsed.username or parsed.password:
                    raise ServiceError(422, "Домен Keitaro имеет неверный адрес.")
                scheme = parsed.scheme or (
                    "https" if domain.get("is_ssl") or domain.get("ssl_redirect") else "http"
                )
                if scheme not in {"http", "https"}:
                    raise ServiceError(422, "Домен Keitaro должен использовать HTTP или HTTPS.")
                url = f"{scheme}://{parsed.netloc}/{quote(alias, safe='')}"
                operation = CampaignOperation(
                    id=command.operation_id, alias=alias, request=request, target_url=url
                )
                session.add(operation)
                session.commit()
            elif operation.request != request:
                raise ServiceError(409, "Для этого идентификатора уже сохранены другие параметры.")
            elif operation.campaign_url:
                return self._result(operation)
            self._complete(operation, session)
            return self._result(operation)

    @staticmethod
    def _result(operation: CampaignOperation) -> CampaignCreated:
        """Return the confirmed campaign ID, tracking URL and operation ID."""
        assert operation.campaign_id is not None and operation.campaign_url is not None
        return CampaignCreated(
            id=operation.campaign_id, url=operation.campaign_url, operation_id=operation.id
        )

    def _validate(self, command: CampaignCreate) -> TrackerRecord:
        """Check campaign selections against Keitaro before making any remote writes."""
        catalogs = self.tracker.catalogs()
        selections = (
            ("domains", "domain_id", command.domain_id),
            ("groups", "group_id", command.group_id),
            ("sources", "source_id", command.source_id),
        )
        selected: dict[str, TrackerRecord] = {}
        for key, field, selected_id in selections:
            item = next(
                (row for row in catalogs[key] if int(row["id"]) == selected_id and enabled(row)), None
            )
            if item is None:
                raise ServiceError(422, f"Недоступное значение поля {field}.")
            selected[key] = item
        try:
            offer = self.tracker.offer(command.offer_id)
        except TrackerError as error:
            if error.status == 404:
                raise ServiceError(422, "Оффер с указанным ID не найден.") from error
            raise
        if not enabled(offer):
            raise ServiceError(422, "Оффер деактивирован или удалён.")
        return selected["domains"]

    def _complete(self, operation: CampaignOperation, session: Session) -> None:
        """Record and verify both flows before enabling the campaign."""
        request = operation.request
        if operation.campaign_id is None:
            payload = {
                "alias": operation.alias,
                "name": request["name"],
                "state": "disabled",
                "type": "position",
                "domain_id": request["domain_id"],
                "group_id": str(request["group_id"]),
                "traffic_source_id": request["source_id"],
            }
            campaign = self._step(
                session,
                operation,
                "campaign",
                lambda: next(
                    (item for item in self.tracker.campaigns() if item.get("alias") == operation.alias), None
                ),
                lambda: self.tracker.create_campaign(payload),
            )
            operation.campaign_id = campaign["id"]
            operation.pending_step = None
            session.commit()

        campaign_id = operation.campaign_id
        assert campaign_id is not None
        self._verify_campaign(operation, campaign_id)

        for field, payload in self._flow_specs(operation, campaign_id):
            if getattr(operation, field) is None:
                stream = self._step(
                    session,
                    operation,
                    field,
                    partial(self._find_flow, campaign_id, payload),
                    partial(self.tracker.create_stream, payload),
                )
                setattr(operation, field, stream["id"])
                operation.pending_step = None
                session.commit()

        self._verify_flows(operation, campaign_id)
        campaign = self._verify_campaign(operation, campaign_id)
        if campaign.get("state") != "active":
            # Enabling an already active campaign has the same effect.
            operation.pending_step = "enable"
            session.commit()
            self.tracker.enable_campaign(campaign_id)
            campaign = self._verify_campaign(operation, campaign_id)
        if campaign.get("state") != "active":
            raise ServiceError(502, "Keitaro не подтвердил включение кампании.")
        operation.campaign_url = operation.target_url
        operation.pending_step = None
        session.commit()

    def _verify_campaign(self, operation: CampaignOperation, campaign_id: int) -> TrackerRecord:
        """Confirm campaign settings and guard against unexpected status changes."""
        campaign = self.tracker.campaign(campaign_id)
        request = operation.request
        if campaign.get("state") != "disabled" and not (
            campaign.get("state") == "active" and operation.pending_step == "enable"
        ):
            raise ServiceError(409, "Статус создаваемой кампании был изменён в Keitaro.")
        expected = {
            "alias": operation.alias,
            "name": request["name"],
            "type": "position",
            "group_id": request["group_id"],
            "traffic_source_id": request["source_id"],
        }
        if campaign.get("domain_id") is not None:
            expected["domain_id"] = request["domain_id"]
        if any(str(campaign.get(field)) != str(value) for field, value in expected.items()):
            raise ServiceError(409, "Keitaro не подтвердил параметры создаваемой кампании.")
        return campaign

    @staticmethod
    def _step(
        session: Session,
        operation: CampaignOperation,
        step: str,
        reconcile: Callable[[], TrackerRecord | None],
        write: Callable[[], TrackerRecord],
    ) -> TrackerRecord:
        """Record intent before a remote write or look for the outcome of an earlier attempt.

        A definite rejection clears the pending step so a retry can send it
        again. An uncertain write stays pending until Keitaro confirms it.
        """
        if operation.pending_step == step:
            recovered = reconcile()
            if recovered is None:
                raise ServiceError(503, f"Keitaro пока не подтвердил запись. ID операции: {operation.id}.")
            return recovered
        operation.pending_step = step
        session.commit()
        try:
            return write()
        except TrackerError as error:
            if error.rejected:
                operation.pending_step = None
                session.commit()
                raise
            raise ServiceError(
                503, f"Ответ на запись не получен. Повторите проверку операции {operation.id}."
            ) from error

    @staticmethod
    def _flow_specs(
        operation: CampaignOperation, campaign_id: int
    ) -> tuple[tuple[FlowIDField, TrackerRecord], ...]:
        """Build the country redirect and fallback offer flow for the operation."""
        common = {"campaign_id": campaign_id, "state": "active", "collect_clicks": True}
        return (
            (
                "geo_stream_id",
                {
                    **common,
                    "name": "Гео → Google",
                    "position": 1,
                    "type": "regular",
                    "schema": "redirect",
                    "action_type": "http",
                    "action_payload": GOOGLE_URL,
                    "filters": [
                        {"name": "country", "mode": "accept", "payload": [operation.request["country"]]}
                    ],
                },
            ),
            (
                "offer_stream_id",
                {
                    **common,
                    "name": "Офферы",
                    "position": 2,
                    "type": "default",
                    "schema": "landings",
                    "action_type": "",
                    "offers": [{"offer_id": operation.request["offer_id"], "state": "active", "share": 100}],
                },
            ),
        )

    def _find_flow(self, campaign_id: int, payload: TrackerRecord) -> TrackerRecord | None:
        """Find the unique flow matching the expected name and type during recovery."""
        matches = [
            item
            for item in self.tracker.streams(campaign_id)
            if (item.get("name"), item.get("type")) == (payload["name"], payload["type"])
        ]
        if len(matches) > 1:
            raise ServiceError(409, "В Keitaro найдено несколько совпадающих потоков.")
        return next(iter(matches), None)

    def _verify_flows(self, operation: CampaignOperation, campaign_id: int) -> None:
        """Confirm the country redirect and fallback offer match the requested settings."""
        streams = {item["id"]: item for item in self.tracker.streams(campaign_id)}
        if len(streams) != 2:
            raise ServiceError(409, "Для активации нужны ровно два настроенных потока.")
        for field, expected in self._flow_specs(operation, campaign_id):
            stream = streams.get(getattr(operation, field), {})
            for key in ("name", "type", "schema", "state", "collect_clicks"):
                if stream.get(key) != expected[key]:
                    raise ServiceError(409, "Keitaro не подтвердил параметры потока.")
            if "filters" in expected:
                filters = stream.get("filters") or []
                if (
                    stream.get("action_type") != "http"
                    or stream.get("action_payload") != GOOGLE_URL
                    or (len(filters) != 1 or not self._matches_filter(filters[0], expected["filters"][0]))
                ):
                    raise ServiceError(409, "Keitaro не подтвердил геофильтр или адрес редиректа.")
            else:
                offers = stream.get("offers") or []
                fields = expected["offers"][0]
                if (
                    len(offers) != 1
                    or any(offers[0].get(key) != value for key, value in fields.items())
                    or (stream.get("filters") or stream.get("landings"))
                ):
                    raise ServiceError(409, "Keitaro не подтвердил поток по умолчанию с выбранным оффером.")

    @staticmethod
    def _matches_filter(actual: Mapping[str, object], expected: Mapping[str, object]) -> bool:
        """Compare the country filter after normalizing the tracker's payload format."""
        payload = actual.get("payload")
        if isinstance(payload, str):
            try:
                payload = json.loads(payload)
            except ValueError:
                payload = payload.split()
        return (
            actual.get("name") == expected["name"]
            and actual.get("mode") == expected["mode"]
            and payload == expected["payload"]
        )
