"""phase_10_5_recovery_confirmations

Revision ID: 926c3e7d38d1
Revises: b6acff44cf0d
Create Date: 2026-11-18 19:55:23.493841

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "926c3e7d38d1"
down_revision: str | Sequence[str] | None = "b6acff44cf0d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "recovery_requests",
        sa.Column(
            "requester_confirmed_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
    )
    op.add_column(
        "recovery_requests",
        sa.Column(
            "recipient_confirmed_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("recovery_requests", "recipient_confirmed_at")
    op.drop_column("recovery_requests", "requester_confirmed_at")
