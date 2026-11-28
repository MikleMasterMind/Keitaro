"""Create campaign operation journal."""

import sqlalchemy as sa
from alembic import op

revision = "0001_campaign_operations"
down_revision = None


def upgrade() -> None:
    """Create the campaign operation journal table."""
    op.create_table(
        "campaign_operations",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("alias", sa.String(64), nullable=False, unique=True),
        sa.Column("request", sa.JSON(), nullable=False),
        sa.Column("campaign_id", sa.BigInteger()),
        sa.Column("geo_stream_id", sa.BigInteger()),
        sa.Column("offer_stream_id", sa.BigInteger()),
        sa.Column("pending_step", sa.String(32)),
        sa.Column("target_url", sa.String(512), nullable=False),
        sa.Column("campaign_url", sa.String(512)),
    )


def downgrade() -> None:
    """Drop the campaign operation journal table."""
    op.drop_table("campaign_operations")
