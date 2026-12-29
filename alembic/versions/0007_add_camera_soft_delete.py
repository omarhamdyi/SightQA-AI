"""Add soft-delete timestamp to cameras table.

Revision ID: 0007_camera_soft_delete
Revises: 0006_organizations_multitenancy
Create Date: 2026-12-30
"""

from __future__ import annotations

from typing import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007_camera_soft_delete"
down_revision: str | None = "0006_organizations_multitenancy"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add nullable deleted_at column and index to cameras."""
    op.add_column("cameras", sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ix_cameras_deleted_at", "cameras", ["deleted_at"])


def downgrade() -> None:
    """Remove deleted_at column and index from cameras."""
    op.drop_index("ix_cameras_deleted_at", table_name="cameras")
    op.drop_column("cameras", "deleted_at")
