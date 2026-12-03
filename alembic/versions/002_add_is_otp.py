"""add is_otp column to events

Revision ID: 002_add_is_otp
Revises: 001_create_events
Create Date: 2026-12-03 18:20:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "002_add_is_otp"
down_revision: Union[str, Sequence[str], None] = "001_create_events"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add is_otp flag to events for fast OTP auto-deletion."""
    op.add_column(
        "events",
        sa.Column(
            "is_otp",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        if_not_exists=True,
    )


def downgrade() -> None:
    """Remove is_otp column from events."""
    op.drop_column("events", "is_otp", if_exists=True)
