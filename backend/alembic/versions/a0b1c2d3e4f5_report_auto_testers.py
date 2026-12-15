"""report auto testers and claim order

Revision ID: a0b1c2d3e4f5
Revises: a2b3c4d5e6f7
Create Date: 2026-12-15
"""
from alembic import op
import sqlalchemy as sa


revision = "a0b1c2d3e4f5"
down_revision = "a2b3c4d5e6f7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 历史认领顺序不可还原：保持 NULL，不做任何数据回填
    op.add_column(
        "testing_plan_testers",
        sa.Column("claim_order", sa.Integer(), nullable=True),
    )
    op.create_unique_constraint(
        "uq_testing_plan_tester_order",
        "testing_plan_testers",
        ["testing_plan_id", "claim_order"],
    )
    # 历史报告自动为 false；仅本次改动后的新报告显式写入 true
    op.add_column(
        "reports",
        sa.Column(
            "auto_testers",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )


def downgrade() -> None:
    op.drop_column("reports", "auto_testers")
    op.drop_constraint(
        "uq_testing_plan_tester_order",
        "testing_plan_testers",
        type_="unique",
    )
    op.drop_column("testing_plan_testers", "claim_order")
