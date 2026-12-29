"""batch-scoped retest rounds and revocable conclusions

Revision ID: d9e8f7c6b5a4
Revises: a0b1c2d3e4f5
Create Date: 2026-12-29
"""
from alembic import op
import sqlalchemy as sa


revision = "d9e8f7c6b5a4"
down_revision = "a0b1c2d3e4f5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("testing_plan_retest_rounds", sa.Column("target_vul_ids", sa.JSON(), nullable=True))
    op.add_column("testing_plan_retest_rounds", sa.Column("prev_status_map", sa.JSON(), nullable=True))
    op.add_column("vul_retest_records", sa.Column("round_id", sa.Integer(), nullable=True))
    op.add_column("vul_retest_records", sa.Column("conclusion", sa.String(length=16), nullable=True))
    op.add_column("vul_retest_records", sa.Column("revoked_at", sa.DateTime(), nullable=True))
    op.add_column("vul_retest_records", sa.Column("revoked_by_id", sa.Integer(), nullable=True))
    op.add_column(
        "vul_retest_records",
        sa.Column("revoke_reason", sa.Text(), nullable=False, server_default=""),
    )
    op.create_foreign_key(
        "fk_vul_retest_records_round_id",
        "vul_retest_records",
        "testing_plan_retest_rounds",
        ["round_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "fk_vul_retest_records_revoked_by_id",
        "vul_retest_records",
        "users",
        ["revoked_by_id"],
        ["id"],
    )
    op.create_index("ix_vul_retest_records_round_id", "vul_retest_records", ["round_id"])

    # 迁移前若同一工单存在多个未结束轮次，保留最新一轮，其余按当前时间收口。
    op.execute(
        sa.text(
            "UPDATE testing_plan_retest_rounds SET done_time = CURRENT_TIMESTAMP "
            "WHERE done_time IS NULL AND id NOT IN ("
            "  SELECT DISTINCT ON (plan_id) id FROM testing_plan_retest_rounds "
            "  WHERE done_time IS NULL ORDER BY plan_id, round_no DESC, id DESC"
            ")"
        )
    )
    # 回填进行中轮次的目标集合，保证存量在途批次可按批次口径继续处理。
    op.execute(
        sa.text(
            "UPDATE testing_plan_retest_rounds r SET target_vul_ids = COALESCE(("
            "  SELECT jsonb_agg(v.id) FROM vulns v WHERE v.testing_plan_id = r.plan_id"
            "  AND v.status IN (55, 60, 50) AND v.is_retest = true"
            "), '[]'::jsonb) WHERE r.done_time IS NULL"
        )
    )
    op.create_index(
        "uq_retest_round_active_plan",
        "testing_plan_retest_rounds",
        ["plan_id"],
        unique=True,
        postgresql_where=sa.text("done_time IS NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_retest_round_active_plan", table_name="testing_plan_retest_rounds")
    op.drop_index("ix_vul_retest_records_round_id", table_name="vul_retest_records")
    op.drop_constraint("fk_vul_retest_records_revoked_by_id", "vul_retest_records", type_="foreignkey")
    op.drop_constraint("fk_vul_retest_records_round_id", "vul_retest_records", type_="foreignkey")
    op.drop_column("vul_retest_records", "revoke_reason")
    op.drop_column("vul_retest_records", "revoked_by_id")
    op.drop_column("vul_retest_records", "revoked_at")
    op.drop_column("vul_retest_records", "conclusion")
    op.drop_column("vul_retest_records", "round_id")
    op.drop_column("testing_plan_retest_rounds", "prev_status_map")
    op.drop_column("testing_plan_retest_rounds", "target_vul_ids")
