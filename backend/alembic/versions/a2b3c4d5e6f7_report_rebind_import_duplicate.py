"""report rebind provenance and import duplicate fingerprints

Revision ID: a2b3c4d5e6f7
Revises: f4a5b6c7d8e9
Create Date: 2026-12-11
"""
from alembic import op
import sqlalchemy as sa


revision = "a2b3c4d5e6f7"
down_revision = "f4a5b6c7d8e9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "import_batches",
        sa.Column("file_sha256", sa.String(length=64), nullable=False, server_default=""),
    )
    op.add_column(
        "import_batches",
        sa.Column("report_fingerprint", sa.String(length=64), nullable=False, server_default=""),
    )
    op.add_column(
        "import_batches",
        sa.Column("duplicate_acknowledged", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_index("ix_import_batches_file_sha256", "import_batches", ["file_sha256"])
    op.create_index(
        "ix_import_batches_report_fingerprint", "import_batches", ["report_fingerprint"],
    )

    op.add_column(
        "testing_plans",
        sa.Column("origin", sa.String(length=16), nullable=False, server_default="manual"),
    )
    op.add_column(
        "testing_plans", sa.Column("source_import_batch_id", sa.Integer(), nullable=True),
    )
    op.create_index(
        "ix_testing_plans_source_import_batch_id", "testing_plans", ["source_import_batch_id"],
    )
    op.create_foreign_key(
        "fk_testing_plans_source_import_batch_id",
        "testing_plans",
        "import_batches",
        ["source_import_batch_id"],
        ["id"],
        ondelete="SET NULL",
    )

    op.add_column("reports", sa.Column("source_import_batch_id", sa.Integer(), nullable=True))
    op.create_index(
        "ix_reports_source_import_batch_id", "reports", ["source_import_batch_id"],
    )
    op.create_foreign_key(
        "fk_reports_source_import_batch_id",
        "reports",
        "import_batches",
        ["source_import_batch_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint("fk_reports_source_import_batch_id", "reports", type_="foreignkey")
    op.drop_index("ix_reports_source_import_batch_id", table_name="reports")
    op.drop_column("reports", "source_import_batch_id")

    op.drop_constraint(
        "fk_testing_plans_source_import_batch_id", "testing_plans", type_="foreignkey",
    )
    op.drop_index("ix_testing_plans_source_import_batch_id", table_name="testing_plans")
    op.drop_column("testing_plans", "source_import_batch_id")
    op.drop_column("testing_plans", "origin")

    op.drop_index("ix_import_batches_report_fingerprint", table_name="import_batches")
    op.drop_index("ix_import_batches_file_sha256", table_name="import_batches")
    op.drop_column("import_batches", "duplicate_acknowledged")
    op.drop_column("import_batches", "report_fingerprint")
    op.drop_column("import_batches", "file_sha256")
