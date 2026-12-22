"""kb schema（P2 知识库）

Revision ID: 0004_kb
Revises: 0003_work
Create Date: 2026-12-22 22:41:00.000000

四张表：kb_notes / kb_links / kb_note_tags / kb_note_assets；标签复用既有 tags。
回滚会删表：已上线后需要回滚必须先备份。
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0004_kb"
down_revision: str | None = "0003_work"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "kb_notes",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("title_key", sa.String(length=200), nullable=False),
        sa.Column("body_md", sa.Text(), nullable=False),
        sa.Column("excerpt", sa.String(length=280), nullable=False),
        sa.Column("folder", sa.String(length=255), nullable=True),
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
        sa.PrimaryKeyConstraint("id", name=op.f("pk_kb_notes")),
        sa.UniqueConstraint("title_key", name="uq_kb_notes_title_key"),
    )
    op.create_index("ix_kb_notes_updated_at", "kb_notes", ["updated_at"], unique=False)
    op.create_index("ix_kb_notes_folder", "kb_notes", ["folder"], unique=False)

    op.create_table(
        "kb_links",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("from_note_id", sa.Uuid(), nullable=False),
        sa.Column("target_title", sa.String(length=200), nullable=False),
        sa.Column("target_key", sa.String(length=200), nullable=False),
        sa.Column("display_text", sa.String(length=200), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["from_note_id"],
            ["kb_notes.id"],
            name=op.f("fk_kb_links_from_note_id_kb_notes"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_kb_links")),
        sa.UniqueConstraint(
            "from_note_id", "target_key", name="uq_kb_links_from_note_id_target_key"
        ),
    )
    op.create_index("ix_kb_links_target_key", "kb_links", ["target_key"], unique=False)

    op.create_table(
        "kb_note_tags",
        sa.Column("note_id", sa.Uuid(), nullable=False),
        sa.Column("tag_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["note_id"],
            ["kb_notes.id"],
            name=op.f("fk_kb_note_tags_note_id_kb_notes"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tag_id"], ["tags.id"], name=op.f("fk_kb_note_tags_tag_id_tags"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("note_id", "tag_id", name=op.f("pk_kb_note_tags")),
    )
    op.create_index("ix_kb_note_tags_tag_id", "kb_note_tags", ["tag_id"], unique=False)

    op.create_table(
        "kb_note_assets",
        sa.Column("note_id", sa.Uuid(), nullable=False),
        sa.Column("asset_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["asset_id"],
            ["lib_assets.id"],
            name=op.f("fk_kb_note_assets_asset_id_lib_assets"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["note_id"],
            ["kb_notes.id"],
            name=op.f("fk_kb_note_assets_note_id_kb_notes"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("note_id", "asset_id", name=op.f("pk_kb_note_assets")),
    )
    op.create_index("ix_kb_note_assets_asset_id", "kb_note_assets", ["asset_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_kb_note_assets_asset_id", table_name="kb_note_assets")
    op.drop_table("kb_note_assets")
    op.drop_index("ix_kb_note_tags_tag_id", table_name="kb_note_tags")
    op.drop_table("kb_note_tags")
    op.drop_index("ix_kb_links_target_key", table_name="kb_links")
    op.drop_table("kb_links")
    op.drop_index("ix_kb_notes_folder", table_name="kb_notes")
    op.drop_index("ix_kb_notes_updated_at", table_name="kb_notes")
    op.drop_table("kb_notes")
