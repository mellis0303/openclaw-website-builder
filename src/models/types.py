"""Cross-database SQLAlchemy column types."""

from __future__ import annotations

from sqlalchemy import JSON, Text
from sqlalchemy.dialects.postgresql import JSONB

JSONType = JSON().with_variant(JSONB(astext_type=Text()), "postgresql")
