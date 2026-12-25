"""drop filters tables

Revision ID: a3960d3dea4a
Revises: 9b9945a35e59
Create Date: 2026-12-18 05:18:27.105978+00:00

"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

# revision identifiers, used by Alembic.
revision = "a3960d3dea4a"
down_revision = "9b9945a35e59"
branch_labels = None
depends_on = None


def upgrade():
    op.drop_index(op.f("ix_group_assignments_grouping_value"), table_name="group_assignments")
    op.drop_table("group_assignments")
    op.drop_index(op.f("ix_workflow_label_groups_label_group_id"), table_name="workflow_label_groups")
    op.drop_table("workflow_label_groups")
    op.drop_index(op.f("ix_workflow_novels_novel_id"), table_name="workflow_novels")
    op.drop_table("workflow_novels")
    op.drop_index(op.f("ix_groupings_workflow_id"), table_name="groupings")
    op.drop_table("groupings")
    op.drop_index(op.f("ix_instances_workflow_id"), table_name="instances")
    op.drop_table("instances")
    op.drop_table("function_definitions")
    op.drop_table("workflows")


def downgrade():
    op.create_table(
        "workflows",
        sa.Column(
            "workflow_id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), autoincrement=False, nullable=False
        ),
        sa.Column("workflow_name", sa.VARCHAR(length=100), autoincrement=False, nullable=True),
        sa.Column(
            "use_case",
            sa.VARCHAR(length=10),
            server_default=sa.text("'advanced'::character varying"),
            autoincrement=False,
            nullable=False,
        ),
        sa.Column("schema", postgresql.JSONB(astext_type=sa.Text()), autoincrement=False, nullable=False),
        sa.Column("job_id", sa.UUID(), autoincrement=False, nullable=True),
        sa.Column("workflow_status", sa.VARCHAR(length=10), autoincrement=False, nullable=False),
        sa.Column("workflow_message", sa.TEXT(), autoincrement=False, nullable=True),
        sa.Column("created_at", postgresql.TIMESTAMP(), autoincrement=False, nullable=False),
        sa.Column("updated_at", postgresql.TIMESTAMP(), autoincrement=False, nullable=False),
        sa.PrimaryKeyConstraint("workflow_id", name=op.f("pk_workflows")),
    )
    op.create_table(
        "function_definitions",
        sa.Column(
            "function_definition_id",
            sa.UUID(),
            server_default=sa.text("gen_random_uuid()"),
            autoincrement=False,
            nullable=False,
        ),
        sa.Column("namespace", sa.VARCHAR(length=100), autoincrement=False, nullable=False),
        sa.Column("function_name", sa.VARCHAR(length=100), autoincrement=False, nullable=False),
        sa.Column("function_definition", postgresql.JSONB(astext_type=sa.Text()), autoincrement=False, nullable=False),
        sa.Column("created_at", postgresql.TIMESTAMP(), autoincrement=False, nullable=False),
        sa.Column("updated_at", postgresql.TIMESTAMP(), autoincrement=False, nullable=False),
        sa.PrimaryKeyConstraint("function_definition_id", name=op.f("pk_function_definitions")),
        sa.UniqueConstraint(
            "namespace",
            "function_name",
            name=op.f("uq_function_definitions_namespace_function_name"),
            postgresql_include=[],
            postgresql_nulls_not_distinct=False,
        ),
    )
    op.create_table(
        "instances",
        sa.Column(
            "instance_id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), autoincrement=False, nullable=False
        ),
        sa.Column("workflow_id", sa.UUID(), autoincrement=False, nullable=False),
        sa.Column("value", postgresql.JSONB(astext_type=sa.Text()), autoincrement=False, nullable=False),
        sa.Column("created_at", postgresql.TIMESTAMP(), autoincrement=False, nullable=False),
        sa.Column("updated_at", postgresql.TIMESTAMP(), autoincrement=False, nullable=False),
        sa.ForeignKeyConstraint(["workflow_id"], ["workflows.workflow_id"], name=op.f("fk_instances_workflow_id")),
        sa.PrimaryKeyConstraint("instance_id", name=op.f("pk_instances")),
    )
    op.create_index(op.f("ix_instances_workflow_id"), "instances", ["workflow_id"], unique=False)
    op.create_table(
        "groupings",
        sa.Column(
            "grouping_id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), autoincrement=False, nullable=False
        ),
        sa.Column("workflow_id", sa.UUID(), autoincrement=False, nullable=False),
        sa.Column("function_definition_id", sa.UUID(), autoincrement=False, nullable=False),
        sa.Column("job_id", sa.UUID(), autoincrement=False, nullable=True),
        sa.Column("grouping_status", sa.VARCHAR(length=10), autoincrement=False, nullable=False),
        sa.Column("grouping_message", sa.TEXT(), autoincrement=False, nullable=True),
        sa.Column("created_at", postgresql.TIMESTAMP(), autoincrement=False, nullable=False),
        sa.Column("updated_at", postgresql.TIMESTAMP(), autoincrement=False, nullable=False),
        sa.ForeignKeyConstraint(
            ["function_definition_id"],
            ["function_definitions.function_definition_id"],
            name=op.f("fk_groupings_function_definition_id"),
        ),
        sa.ForeignKeyConstraint(["workflow_id"], ["workflows.workflow_id"], name=op.f("fk_groupings_workflow_id")),
        sa.PrimaryKeyConstraint("grouping_id", name=op.f("pk_groupings")),
        sa.UniqueConstraint(
            "workflow_id",
            "function_definition_id",
            name=op.f("uq_groupings_workflow_id_function_definition_id"),
            postgresql_include=[],
            postgresql_nulls_not_distinct=False,
        ),
    )
    op.create_index(op.f("ix_groupings_workflow_id"), "groupings", ["workflow_id"], unique=False)
    op.create_table(
        "workflow_novels",
        sa.Column("workflow_id", sa.UUID(), autoincrement=False, nullable=False),
        sa.Column("novel_id", sa.UUID(), autoincrement=False, nullable=False),
        sa.Column("created_at", postgresql.TIMESTAMP(), autoincrement=False, nullable=False),
        sa.Column("updated_at", postgresql.TIMESTAMP(), autoincrement=False, nullable=False),
        sa.ForeignKeyConstraint(["novel_id"], ["novels.novel_id"], name=op.f("fk_workflow_novels_novel_id")),
        sa.ForeignKeyConstraint(
            ["workflow_id"], ["workflows.workflow_id"], name=op.f("fk_workflow_novels_workflow_id")
        ),
        sa.PrimaryKeyConstraint("workflow_id", "novel_id", name=op.f("pk_workflow_novels")),
    )
    op.create_index(op.f("ix_workflow_novels_novel_id"), "workflow_novels", ["novel_id"], unique=False)
    op.create_table(
        "workflow_label_groups",
        sa.Column("workflow_id", sa.UUID(), autoincrement=False, nullable=False),
        sa.Column("label_group_id", sa.UUID(), autoincrement=False, nullable=False),
        sa.Column("created_at", postgresql.TIMESTAMP(), autoincrement=False, nullable=False),
        sa.Column("updated_at", postgresql.TIMESTAMP(), autoincrement=False, nullable=False),
        sa.ForeignKeyConstraint(
            ["label_group_id"], ["label_groups.label_group_id"], name=op.f("fk_workflow_label_groups_label_group_id")
        ),
        sa.ForeignKeyConstraint(
            ["workflow_id"], ["workflows.workflow_id"], name=op.f("fk_workflow_label_groups_workflow_id")
        ),
        sa.PrimaryKeyConstraint("workflow_id", "label_group_id", name=op.f("pk_workflow_label_groups")),
    )
    op.create_index(
        op.f("ix_workflow_label_groups_label_group_id"), "workflow_label_groups", ["label_group_id"], unique=False
    )
    op.create_table(
        "group_assignments",
        sa.Column(
            "group_assignment_id",
            sa.UUID(),
            server_default=sa.text("gen_random_uuid()"),
            autoincrement=False,
            nullable=False,
        ),
        sa.Column("grouping_id", sa.UUID(), autoincrement=False, nullable=False),
        sa.Column("instance_id", sa.UUID(), autoincrement=False, nullable=False),
        sa.Column("function_value", postgresql.JSONB(astext_type=sa.Text()), autoincrement=False, nullable=False),
        sa.Column("created_at", postgresql.TIMESTAMP(), autoincrement=False, nullable=False),
        sa.Column("updated_at", postgresql.TIMESTAMP(), autoincrement=False, nullable=False),
        sa.ForeignKeyConstraint(
            ["grouping_id"], ["groupings.grouping_id"], name=op.f("fk_group_assignments_grouping_id")
        ),
        sa.ForeignKeyConstraint(
            ["instance_id"], ["instances.instance_id"], name=op.f("fk_group_assignments_instance_id")
        ),
        sa.PrimaryKeyConstraint("group_assignment_id", name=op.f("pk_group_assignments")),
        sa.UniqueConstraint(
            "grouping_id",
            "instance_id",
            name=op.f("uq_group_assignments_grouping_id_instance_id"),
            postgresql_include=[],
            postgresql_nulls_not_distinct=False,
        ),
    )
    op.create_index(
        op.f("ix_group_assignments_grouping_value"),
        "group_assignments",
        ["grouping_id", "function_value"],
        unique=False,
    )
