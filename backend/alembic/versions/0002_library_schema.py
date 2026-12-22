"""library schema

Revision ID: 0002_library
Revises: 0001_initial
Create Date: 2026-12-22 20:00:00.000000

P1 资料库：条目只引用 blobs（sha256 内容寻址去重），不复制文件内容。
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0002_library"
down_revision: str | None = "0001_initial"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "lib_assets",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("source_type", sa.String(length=16), nullable=False),
        sa.Column("source_url", sa.String(length=1024), nullable=True),
        sa.Column("blob_id", sa.Uuid(), nullable=True),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("mime", sa.String(length=128), nullable=False),
        sa.Column("size", sa.BigInteger(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("source_job_id", sa.Uuid(), nullable=True),
        sa.Column("source_artifact_id", sa.Uuid(), nullable=True),
        sa.Column("created_by", sa.String(length=64), nullable=True),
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
            ["blob_id"], ["blobs.id"], name=op.f("fk_lib_assets_blob_id_blobs")
        ),
        sa.ForeignKeyConstraint(
            ["source_artifact_id"],
            ["job_artifacts.id"],
            name=op.f("fk_lib_assets_source_artifact_id_job_artifacts"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["source_job_id"],
            ["jobs.id"],
            name=op.f("fk_lib_assets_source_job_id_jobs"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_lib_assets")),
        sa.UniqueConstraint("source_artifact_id", name=op.f("uq_lib_assets_source_artifact_id")),
    )
    op.create_index("ix_lib_assets_blob_id", "lib_assets", ["blob_id"], unique=False)
    op.create_index("ix_lib_assets_created_at", "lib_assets", ["created_at"], unique=False)
    op.create_index("ix_lib_assets_source_job_id", "lib_assets", ["source_job_id"], unique=False)

    op.create_table(
        "lib_asset_meta",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("asset_id", sa.Uuid(), nullable=False),
        sa.Column("key", sa.String(length=64), nullable=False),
        sa.Column("value", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["asset_id"],
            ["lib_assets.id"],
            name=op.f("fk_lib_asset_meta_asset_id_lib_assets"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_lib_asset_meta")),
        sa.UniqueConstraint("asset_id", "key", name="uq_lib_asset_meta_asset_id_key"),
    )
    op.create_index("ix_lib_asset_meta_asset_id", "lib_asset_meta", ["asset_id"], unique=False)

    op.create_table(
        "tags",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tags")),
        sa.UniqueConstraint("name", name=op.f("uq_tags_name")),
    )

    op.create_table(
        "lib_asset_tags",
        sa.Column("asset_id", sa.Uuid(), nullable=False),
        sa.Column("tag_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["asset_id"],
            ["lib_assets.id"],
            name=op.f("fk_lib_asset_tags_asset_id_lib_assets"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tag_id"], ["tags.id"], name=op.f("fk_lib_asset_tags_tag_id_tags"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("asset_id", "tag_id", name=op.f("pk_lib_asset_tags")),
    )
    op.create_index("ix_lib_asset_tags_tag_id", "lib_asset_tags", ["tag_id"], unique=False)

    op.create_table(
        "collections",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_collections")),
        sa.UniqueConstraint("name", name=op.f("uq_collections_name")),
    )

    op.create_table(
        "collection_items",
        sa.Column("collection_id", sa.Uuid(), nullable=False),
        sa.Column("asset_id", sa.Uuid(), nullable=False),
        sa.Column(
            "added_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["asset_id"],
            ["lib_assets.id"],
            name=op.f("fk_collection_items_asset_id_lib_assets"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["collection_id"],
            ["collections.id"],
            name=op.f("fk_collection_items_collection_id_collections"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("collection_id", "asset_id", name=op.f("pk_collection_items")),
    )
    op.create_index("ix_collection_items_asset_id", "collection_items", ["asset_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_collection_items_asset_id", table_name="collection_items")
    op.drop_table("collection_items")
    op.drop_table("collections")
    op.drop_index("ix_lib_asset_tags_tag_id", table_name="lib_asset_tags")
    op.drop_table("lib_asset_tags")
    op.drop_table("tags")
    op.drop_index("ix_lib_asset_meta_asset_id", table_name="lib_asset_meta")
    op.drop_table("lib_asset_meta")
    op.drop_index("ix_lib_assets_source_job_id", table_name="lib_assets")
    op.drop_index("ix_lib_assets_created_at", table_name="lib_assets")
    op.drop_index("ix_lib_assets_blob_id", table_name="lib_assets")
    op.drop_table("lib_assets")
