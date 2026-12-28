"""Add optional alert_channel column to cameras table.

Revision ID: 0005_camera_alert_channel
Revises: 0004_cameras_and_violations
Create Date: 2026-12-28
"""

from __future__ import annotations

from typing import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005_camera_alert_channel"
down_revision: str | None = "0004_cameras_and_violations"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add nullable `alert_channel` to `cameras`."""
    with op.batch_alter_table("cameras") as batch_op:
        batch_op.add_column(sa.Column("alert_channel", sa.String(length=500), nullable=True))


def downgrade() -> None:
    """Drop `alert_channel` from `cameras`."""
    with op.batch_alter_table("cameras") as batch_op:
        batch_op.drop_column("alert_channel")
