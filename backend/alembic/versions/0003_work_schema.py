"""work schema（P2 工作中心）

Revision ID: 0003_work
Revises: 0002_library
Create Date: 2026-12-22 22:40:00.000000

四张表：work_projects / work_items / work_links / work_logs。
引用只存 target_type + target_id，跨模块不建外键（ADR-P2-2）。
回滚会删表：已上线后需要回滚必须先备份。
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0003_work"
down_revision: str | None = "0002_library"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "work_projects",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("type", sa.String(length=16), nullable=False),
        sa.Column("goal", sa.String(length=500), nullable=True),
        sa.Column("description_md", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("started_on", sa.Date(), nullable=True),
        sa.Column("due_on", sa.Date(), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_work_projects")),
    )
    op.create_index("ix_work_projects_status", "work_projects", ["status"], unique=False)
    op.create_index("ix_work_projects_updated_at", "work_projects", ["updated_at"], unique=False)
    op.create_index("ix_work_projects_due_on", "work_projects", ["due_on"], unique=False)

    op.create_table(
        "work_items",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("description_md", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("priority", sa.String(length=8), nullable=False),
        sa.Column("due_on", sa.Date(), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["work_projects.id"],
            name=op.f("fk_work_items_project_id_work_projects"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_work_items")),
    )
    op.create_index(
        "ix_work_items_project_id_status", "work_items", ["project_id", "status"], unique=False
    )
    op.create_index("ix_work_items_status_due_on", "work_items", ["status", "due_on"], unique=False)
    op.create_index("ix_work_items_due_on", "work_items", ["due_on"], unique=False)

    op.create_table(
        "work_links",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=True),
        sa.Column("item_id", sa.Uuid(), nullable=True),
        sa.Column("target_type", sa.String(length=16), nullable=False),
        sa.Column("target_id", sa.Uuid(), nullable=False),
        sa.Column("target_title", sa.String(length=255), nullable=True),
        sa.Column("note", sa.String(length=255), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(project_id IS NULL) <> (item_id IS NULL)", name=op.f("ck_work_links_owner")
        ),
        sa.ForeignKeyConstraint(
            ["item_id"],
            ["work_items.id"],
            name=op.f("fk_work_links_item_id_work_items"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["work_projects.id"],
            name=op.f("fk_work_links_project_id_work_projects"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_work_links")),
    )
    op.create_index("ix_work_links_target", "work_links", ["target_type", "target_id"])
    op.create_index("ix_work_links_project_id", "work_links", ["project_id"])
    op.create_index("ix_work_links_item_id", "work_links", ["item_id"])
    op.create_index(
        "uq_work_links_item",
        "work_links",
        ["item_id", "target_type", "target_id"],
        unique=True,
        postgresql_where=sa.text("item_id IS NOT NULL"),
        sqlite_where=sa.text("item_id IS NOT NULL"),
    )
    op.create_index(
        "uq_work_links_project",
        "work_links",
        ["project_id", "target_type", "target_id"],
        unique=True,
        postgresql_where=sa.text("project_id IS NOT NULL"),
        sqlite_where=sa.text("project_id IS NOT NULL"),
    )

    op.create_table(
        "work_logs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("item_id", sa.Uuid(), nullable=True),
        sa.Column("log_date", sa.Date(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("source", sa.String(length=8), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["item_id"],
            ["work_items.id"],
            name=op.f("fk_work_logs_item_id_work_items"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["work_projects.id"],
            name=op.f("fk_work_logs_project_id_work_projects"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_work_logs")),
    )
    op.create_index(
        "ix_work_logs_project_id_log_date", "work_logs", ["project_id", "log_date"], unique=False
    )
    op.create_index("ix_work_logs_log_date", "work_logs", ["log_date"], unique=False)
    op.create_index("ix_work_logs_item_id", "work_logs", ["item_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_work_logs_item_id", table_name="work_logs")
    op.drop_index("ix_work_logs_log_date", table_name="work_logs")
    op.drop_index("ix_work_logs_project_id_log_date", table_name="work_logs")
    op.drop_table("work_logs")
    op.drop_index("uq_work_links_project", table_name="work_links")
    op.drop_index("uq_work_links_item", table_name="work_links")
    op.drop_index("ix_work_links_item_id", table_name="work_links")
    op.drop_index("ix_work_links_project_id", table_name="work_links")
    op.drop_index("ix_work_links_target", table_name="work_links")
    op.drop_table("work_links")
    op.drop_index("ix_work_items_due_on", table_name="work_items")
    op.drop_index("ix_work_items_status_due_on", table_name="work_items")
    op.drop_index("ix_work_items_project_id_status", table_name="work_items")
    op.drop_table("work_items")
    op.drop_index("ix_work_projects_due_on", table_name="work_projects")
    op.drop_index("ix_work_projects_updated_at", table_name="work_projects")
    op.drop_index("ix_work_projects_status", table_name="work_projects")
    op.drop_table("work_projects")
