"""Add conversation messages table

Revision ID: 002_add_conversations
Revises: 001_initial_schema
Create Date: 2026-02-23
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = "002_add_conversations"
down_revision = "001_initial_schema"
branch_labels = None
depends_on = None


message_direction_enum = postgresql.ENUM("outbound", "inbound", name="message_direction", create_type=False)
message_channel_enum = postgresql.ENUM("email", "sms", "facebook", "instagram", name="message_channel", create_type=False)
reply_classification_enum = postgresql.ENUM(
    "interested",
    "objection",
    "question",
    "not_interested",
    "unsubscribe",
    "hostile",
    name="reply_classification",
    create_type=False,
)


def upgrade() -> None:
    message_direction_enum.create(op.get_bind(), checkfirst=True)
    message_channel_enum.create(op.get_bind(), checkfirst=True)
    reply_classification_enum.create(op.get_bind(), checkfirst=True)

    op.create_table(
        "conversation_messages",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("business_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("direction", message_direction_enum, nullable=False),
        sa.Column("channel", message_channel_enum, nullable=False),
        sa.Column("subject", sa.String(length=500)),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("reply_classification", reply_classification_enum),
        sa.Column("sequence_number", sa.Integer(), nullable=False),
        sa.Column("external_message_id", sa.String(length=500)),
        sa.Column("opened_at", sa.DateTime(timezone=True)),
        sa.Column("clicked_at", sa.DateTime(timezone=True)),
        sa.Column("replied_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["business_id"], ["businesses.id"], ondelete="CASCADE"),
    )
    op.create_index("ix_conversation_messages_business_id", "conversation_messages", ["business_id"])
    op.create_index(
        "ix_conversation_messages_external_message_id",
        "conversation_messages",
        ["external_message_id"],
    )

    op.create_foreign_key(
        "fk_outreach_messages_conversation_message_id",
        "outreach_messages",
        "conversation_messages",
        ["conversation_message_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint("fk_outreach_messages_conversation_message_id", "outreach_messages", type_="foreignkey")
    op.drop_index("ix_conversation_messages_external_message_id", table_name="conversation_messages")
    op.drop_index("ix_conversation_messages_business_id", table_name="conversation_messages")
    op.drop_table("conversation_messages")

    reply_classification_enum.drop(op.get_bind(), checkfirst=True)
    message_channel_enum.drop(op.get_bind(), checkfirst=True)
    message_direction_enum.drop(op.get_bind(), checkfirst=True)
