"""Add HTML storage for demo pages

Revision ID: 004_add_demo_html_content
Revises: 003_add_agent_logs
Create Date: 2026-02-24
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = "004_add_demo_html_content"
down_revision = "003_add_agent_logs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("demo_sites", sa.Column("html_content", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("demo_sites", "html_content")
