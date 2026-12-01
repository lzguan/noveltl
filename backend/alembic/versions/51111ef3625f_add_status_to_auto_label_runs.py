"""add status to auto label runs

Revision ID: 51111ef3625f
Revises: 161f78a08343
Create Date: 2026-11-30 07:24:45.869694+00:00

"""

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision = "51111ef3625f"
down_revision = "161f78a08343"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "auto_label_runs",
        sa.Column(
            "status",
            sa.Enum(
                "active",
                "paused",
                "cancelled",
                "complete",
                "failed",
                name="auto_label_run_status",
                native_enum=False,
                length=10,
            ),
            server_default="active",
            nullable=False,
        ),
    )
    op.execute("UPDATE auto_label_runs SET status = 'complete' WHERE ner_sync_status = 'done'")
    op.execute("UPDATE auto_label_runs SET status = 'failed' WHERE ner_sync_status = 'failed'")


def downgrade():
    op.drop_column("auto_label_runs", "status")
