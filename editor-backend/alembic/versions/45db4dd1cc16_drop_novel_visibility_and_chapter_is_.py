"""drop novel visibility and chapter is public

Revision ID: 45db4dd1cc16
Revises: 4a4ac77a8071
Create Date: 2026-12-15 09:01:53.228284+00:00

"""

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision = "45db4dd1cc16"
down_revision = "4a4ac77a8071"
branch_labels = None
depends_on = None


def upgrade():
    op.drop_column("chapters", "chapter_is_public")
    op.drop_column("novels", "novel_visibility")


def downgrade():
    op.add_column(
        "novels",
        sa.Column("novel_visibility", sa.INTEGER(), autoincrement=False, nullable=False, server_default=sa.text("0")),
    )
    op.alter_column("novels", "novel_visibility", server_default=None)
    op.add_column(
        "chapters",
        sa.Column(
            "chapter_is_public", sa.BOOLEAN(), autoincrement=False, nullable=False, server_default=sa.text("false")
        ),
    )
    op.alter_column("chapters", "chapter_is_public", server_default=None)
