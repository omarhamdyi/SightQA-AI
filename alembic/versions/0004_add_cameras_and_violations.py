"""Add cameras and violations tables plus nullable jobs.camera_id.

Revision ID: 0004_cameras_and_violations
Revises: 0003_user_roles_job_ownership
Create Date: 2026-12-28
"""

from __future__ import annotations

from typing import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004_cameras_and_violations"
down_revision: str | None = "0003_user_roles_job_ownership"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create `cameras` and `violations` tables and link `jobs.camera_id`."""
    op.create_table(
        "cameras",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("branch_name", sa.String(length=120), nullable=False),
        sa.Column("rtsp_url", sa.String(length=500), nullable=False),
        sa.Column("rules_enabled", sa.JSON(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("shadow_mode", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_cameras_is_active", "cameras", ["is_active"], unique=False)

    with op.batch_alter_table("jobs") as batch_op:
        batch_op.add_column(sa.Column("camera_id", sa.Integer(), nullable=True))
        batch_op.create_index("ix_jobs_camera_id", ["camera_id"], unique=False)
        batch_op.create_foreign_key(
            "fk_jobs_camera_id_cameras",
            "cameras",
            ["camera_id"],
            ["id"],
            ondelete="SET NULL",
        )

    op.create_table(
        "violations",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("camera_id", sa.Integer(), nullable=False),
        sa.Column("job_id", sa.Integer(), nullable=True),
        sa.Column("rule_type", sa.String(length=32), nullable=False),
        sa.Column("label", sa.String(length=64), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False, server_default="high"),
        sa.Column("snapshot_path", sa.String(length=500), nullable=False),
        sa.Column(
            "status",
            sa.String(length=32),
            nullable=False,
            server_default="pending_review",
        ),
        sa.Column("reviewed_by", sa.Integer(), nullable=True),
        sa.Column("staff_note", sa.Text(), nullable=True),
        sa.Column("manager_action", sa.String(length=32), nullable=False, server_default="none"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(["camera_id"], ["cameras.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["job_id"], ["jobs.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["reviewed_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_violations_camera_id", "violations", ["camera_id"], unique=False)
    op.create_index("ix_violations_job_id", "violations", ["job_id"], unique=False)
    op.create_index("ix_violations_rule_type", "violations", ["rule_type"], unique=False)
    op.create_index("ix_violations_status", "violations", ["status"], unique=False)
    op.create_index("ix_violations_created_at", "violations", ["created_at"], unique=False)


def downgrade() -> None:
    """Drop `violations`, `jobs.camera_id`, and `cameras`."""
    op.drop_index("ix_violations_created_at", table_name="violations")
    op.drop_index("ix_violations_status", table_name="violations")
    op.drop_index("ix_violations_rule_type", table_name="violations")
    op.drop_index("ix_violations_job_id", table_name="violations")
    op.drop_index("ix_violations_camera_id", table_name="violations")
    op.drop_table("violations")

    with op.batch_alter_table("jobs") as batch_op:
        batch_op.drop_constraint("fk_jobs_camera_id_cameras", type_="foreignkey")
        batch_op.drop_index("ix_jobs_camera_id")
        batch_op.drop_column("camera_id")

    op.drop_index("ix_cameras_is_active", table_name="cameras")
    op.drop_table("cameras")
