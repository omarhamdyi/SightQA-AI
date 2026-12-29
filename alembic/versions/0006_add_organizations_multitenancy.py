"""Add organizations table and organization_id foreign keys for multi-tenancy.

Revision ID: 0006_organizations_multitenancy
Revises: 0005_camera_alert_channel
Create Date: 2026-12-29
"""

from __future__ import annotations

from typing import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006_organizations_multitenancy"
down_revision: str | None = "0005_camera_alert_channel"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create `organizations`, add `organization_id` to `users` and `cameras`, and backfill."""
    op.create_table(
        "organizations",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_organizations_is_active", "organizations", ["is_active"])

    with op.batch_alter_table("users") as batch_op:
        batch_op.add_column(sa.Column("organization_id", sa.Integer(), nullable=True))
        batch_op.create_index("ix_users_organization_id", ["organization_id"])
        batch_op.create_foreign_key(
            "fk_users_organization_id",
            "organizations",
            ["organization_id"],
            ["id"],
            ondelete="SET NULL",
        )

    with op.batch_alter_table("cameras") as batch_op:
        batch_op.add_column(sa.Column("organization_id", sa.Integer(), nullable=True))
        batch_op.create_index("ix_cameras_organization_id", ["organization_id"])
        batch_op.create_foreign_key(
            "fk_cameras_organization_id",
            "organizations",
            ["organization_id"],
            ["id"],
            ondelete="CASCADE",
        )

    conn = op.get_bind()
    user_nulls = conn.execute(sa.text("SELECT COUNT(*) FROM users WHERE organization_id IS NULL")).scalar() or 0
    cam_nulls = conn.execute(sa.text("SELECT COUNT(*) FROM cameras WHERE organization_id IS NULL")).scalar() or 0
    if user_nulls > 0 or cam_nulls > 0:
        conn.execute(
            sa.text(
                "INSERT INTO organizations (name, is_active, created_at) "
                "VALUES ('Default Organization', true, CURRENT_TIMESTAMP)"
            )
        )
        default_org_id = conn.execute(
            sa.text("SELECT id FROM organizations ORDER BY id ASC LIMIT 1")
        ).scalar()
        if default_org_id is not None:
            conn.execute(
                sa.text(
                    "UPDATE users SET organization_id = :org_id "
                    "WHERE organization_id IS NULL AND role != 'super_admin'"
                ),
                {"org_id": default_org_id},
            )
            conn.execute(
                sa.text("UPDATE cameras SET organization_id = :org_id WHERE organization_id IS NULL"),
                {"org_id": default_org_id},
            )


def downgrade() -> None:
    """Remove `organization_id` columns and `organizations` table."""
    with op.batch_alter_table("cameras") as batch_op:
        batch_op.drop_constraint("fk_cameras_organization_id", type_="foreignkey")
        batch_op.drop_index("ix_cameras_organization_id")
        batch_op.drop_column("organization_id")

    with op.batch_alter_table("users") as batch_op:
        batch_op.drop_constraint("fk_users_organization_id", type_="foreignkey")
        batch_op.drop_index("ix_users_organization_id")
        batch_op.drop_column("organization_id")

    op.drop_index("ix_organizations_is_active", table_name="organizations")
    op.drop_table("organizations")
