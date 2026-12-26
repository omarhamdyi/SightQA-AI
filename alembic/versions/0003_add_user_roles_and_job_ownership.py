"""Add user roles and job ownership for authorization.

Revision ID: 0003_user_roles_job_ownership
Revises: 0002_create_users_table
Create Date: 2026-12-24
"""

from __future__ import annotations

from typing import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_user_roles_job_ownership"
down_revision: str | None = "0002_create_users_table"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add `role` to users and nullable `owner_id` FK to jobs."""
    with op.batch_alter_table("users") as batch_op:
        batch_op.add_column(
            sa.Column("role", sa.String(length=32), nullable=False, server_default="user")
        )

    with op.batch_alter_table("jobs") as batch_op:
        batch_op.add_column(sa.Column("owner_id", sa.Integer(), nullable=True))
        batch_op.create_index("ix_jobs_owner_id", ["owner_id"], unique=False)
        batch_op.create_foreign_key(
            "fk_jobs_owner_id_users",
            "users",
            ["owner_id"],
            ["id"],
            ondelete="CASCADE",
        )


def downgrade() -> None:
    """Remove `owner_id` from jobs and `role` from users."""
    with op.batch_alter_table("jobs") as batch_op:
        batch_op.drop_constraint("fk_jobs_owner_id_users", type_="foreignkey")
        batch_op.drop_index("ix_jobs_owner_id")
        batch_op.drop_column("owner_id")

    with op.batch_alter_table("users") as batch_op:
        batch_op.drop_column("role")
