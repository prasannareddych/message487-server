"""create events table

Revision ID: 001_create_events
Revises: 
Create Date: 2026-12-03 17:37:21.842721

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = '001_create_events'
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create events table and supporting indexes."""
    op.create_table(
        "events",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("event_id", sa.Text(), nullable=True),
        sa.Column("device_id", sa.Text(), nullable=True),
        sa.Column("message_type", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("sender", sa.Text(), nullable=True),
        sa.Column(
            "received_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        if_not_exists=True,
    )

    op.create_index(
        "idx_events_received_at",
        "events",
        [sa.text("received_at DESC")],
        if_not_exists=True,
    )
    op.create_index(
        "idx_events_sender_type",
        "events",
        ["message_type", "sender", sa.text("received_at DESC")],
        postgresql_where=sa.text("message_type = 'sms'"),
        if_not_exists=True,
    )
    op.create_index(
        "idx_events_event_device_unique",
        "events",
        ["event_id", "device_id"],
        unique=True,
        postgresql_where=sa.text("event_id IS NOT NULL AND device_id IS NOT NULL"),
        if_not_exists=True,
    )


def downgrade() -> None:
    """Drop events table and supporting indexes."""
    op.drop_index("idx_events_event_device_unique", table_name="events", if_exists=True)
    op.drop_index("idx_events_sender_type", table_name="events", if_exists=True)
    op.drop_index("idx_events_received_at", table_name="events", if_exists=True)
    op.drop_table("events", if_exists=True)
