"""Persist pinned traffic shares for individual offers in a flow."""

import sqlalchemy as sa
from alembic import op

revision = "0002_stream_offer_pins"
down_revision = "0001_campaign_operations"


def upgrade() -> None:
    """Create the table holding each flow's pinned offer percentages."""
    op.create_table(
        "stream_offer_pins",
        sa.Column("stream_id", sa.BigInteger(), primary_key=True),
        sa.Column("shares", sa.JSON(), nullable=False),
    )


def downgrade() -> None:
    """Drop the table holding the pinned percentages."""
    op.drop_table("stream_offer_pins")
