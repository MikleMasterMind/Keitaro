from collections.abc import Iterator
from contextlib import contextmanager
from hashlib import blake2b
from typing import TypedDict
from uuid import UUID

from sqlalchemy import JSON, BigInteger, String, Uuid, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from keitaro_app.services.errors import ServiceError


class Base(DeclarativeBase):
    """Base class for the application's SQLAlchemy models."""

    pass


class CampaignParameters(TypedDict):
    """Validated creation parameters stored for a retry."""

    name: str
    country: str
    offer_id: int
    domain_id: int
    group_id: int
    source_id: int


class CampaignOperation(Base):
    """Durable progress and recovery state for a single campaign creation."""

    __tablename__ = "campaign_operations"

    id: Mapped[UUID] = mapped_column(
        Uuid, primary_key=True, doc="Client-generated ID for idempotent retries."
    )
    alias: Mapped[str] = mapped_column(
        String(64), unique=True, doc="Generated Keitaro alias used to find the campaign during recovery."
    )
    request: Mapped[CampaignParameters] = mapped_column(
        JSON, doc="Validated creation parameters used to resume the operation."
    )
    campaign_id: Mapped[int | None] = mapped_column(
        BigInteger, doc="Keitaro campaign ID once its creation is confirmed."
    )
    geo_stream_id: Mapped[int | None] = mapped_column(
        BigInteger, doc="Keitaro ID of the confirmed country redirect flow."
    )
    offer_stream_id: Mapped[int | None] = mapped_column(
        BigInteger, doc="Keitaro ID of the confirmed fallback offer flow."
    )
    pending_step: Mapped[str | None] = mapped_column(
        String(32), doc="Remote write that still needs confirmation, if any."
    )
    target_url: Mapped[str] = mapped_column(
        String(512), doc="Tracking URL calculated from the selected domain and generated alias."
    )
    campaign_url: Mapped[str | None] = mapped_column(
        String(512), default=None, doc="Tracking URL returned once activation is confirmed."
    )


class StreamOfferPins(Base):
    """Store the offer shares explicitly pinned in the editor for one Keitaro flow."""

    __tablename__ = "stream_offer_pins"

    stream_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, doc="Keitaro flow ID.")
    shares: Mapped[dict[str, int]] = mapped_column(
        JSON, doc="Pinned whole percentages keyed by the string form of the Keitaro offer ID."
    )


@contextmanager
def operation_lock(engine: Engine, namespace: str, identifier: object) -> Iterator[Session]:
    """Yield a database session under an advisory lock that survives journal commits.

    A competing request receives HTTP 409 immediately. Closing the context
    releases the lock before the connection returns to the pool.
    """
    digest = blake2b(f"{namespace}:{identifier}".encode(), digest_size=8).digest()
    params = {"key": int.from_bytes(digest, "big", signed=True)}
    with engine.connect() as connection:
        locked = connection.scalar(text("SELECT pg_try_advisory_lock(:key)"), params)
        connection.commit()
        if not locked:
            raise ServiceError(409, "Операция уже выполняется. Повторите запрос позже.")
        try:
            with Session(bind=connection, expire_on_commit=False) as session:
                yield session
        finally:
            try:
                connection.execute(text("SELECT pg_advisory_unlock(:key)"), params)
                connection.commit()
            except Exception:
                connection.invalidate()
                raise
