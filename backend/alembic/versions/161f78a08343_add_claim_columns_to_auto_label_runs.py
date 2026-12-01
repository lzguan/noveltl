"""add claim columns to auto label runs

Revision ID: 161f78a08343
Revises: 42c80d6fd26b
Create Date: 2026-11-30 00:02:56.740857+00:00

"""

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision = "161f78a08343"
down_revision = "42c80d6fd26b"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("auto_label_runs", sa.Column("claim_token", sa.UUID(), nullable=True))
    op.add_column("auto_label_runs", sa.Column("claim_expires_at", sa.DateTime(), nullable=True))
    op.create_unique_constraint("uq_auto_label_runs_claim_token", "auto_label_runs", ["claim_token"])
    op.create_check_constraint(
        "ck_auto_label_runs_claim_token_expiration",
        "auto_label_runs",
        "(claim_token IS NULL AND claim_expires_at IS NULL) OR "
        "(claim_token IS NOT NULL AND claim_expires_at IS NOT NULL)",
    )


def downgrade():
    op.drop_constraint("ck_auto_label_runs_claim_token_expiration", "auto_label_runs", type_="check")
    op.drop_constraint("uq_auto_label_runs_claim_token", "auto_label_runs", type_="unique")
    op.drop_column("auto_label_runs", "claim_expires_at")
    op.drop_column("auto_label_runs", "claim_token")
