"""report round snapshots and retest branches

Revision ID: e0f1a2b3c4d5
Revises: d9e8f7c6b5a4
Create Date: 2026-12-30
"""
from alembic import op
import sqlalchemy as sa


revision = "e0f1a2b3c4d5"
down_revision = "d9e8f7c6b5a4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("reports", sa.Column("round_id", sa.Integer(), nullable=True))
    op.add_column(
        "reports",
        sa.Column("snapshot_frozen", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_foreign_key(
        "fk_reports_round_id", "reports", "testing_plan_retest_rounds",
        ["round_id"], ["id"], ondelete="SET NULL",
    )
    op.create_index("ix_reports_round_id", "reports", ["round_id"])
    op.add_column(
        "testing_plan_retest_rounds",
        sa.Column("is_branch", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.execute(
        sa.text(
            "UPDATE reports SET round_id = r.id "
            "FROM testing_plan_retest_rounds r WHERE r.report_id = reports.id"
        )
    )
    op.execute(
        sa.text(
            "UPDATE reports SET snapshot_frozen = true WHERE round_id IN ("
            "  SELECT id FROM testing_plan_retest_rounds WHERE done_time IS NOT NULL"
            ")"
        )
    )


def downgrade() -> None:
    op.drop_column("testing_plan_retest_rounds", "is_branch")
    op.drop_index("ix_reports_round_id", table_name="reports")
    op.drop_constraint("fk_reports_round_id", "reports", type_="foreignkey")
    op.drop_column("reports", "snapshot_frozen")
    op.drop_column("reports", "round_id")
