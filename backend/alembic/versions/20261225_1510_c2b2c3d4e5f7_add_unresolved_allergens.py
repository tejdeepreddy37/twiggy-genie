"""Add unresolved_allergens JSONB array to conversation_sessions.

Revision ID: c2b2c3d4e5f7
Revises: c2a1b3d4e5f6
Create Date: 2026-12-25 15:10:00.000000+00:00
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "c2b2c3d4e5f7"
down_revision: Union[str, None] = "c2a1b3d4e5f6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "conversation_sessions",
        sa.Column(
            "unresolved_allergens",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )
    op.create_check_constraint(
        "ck_conversation_sessions_unresolved_allergens_array",
        "conversation_sessions",
        "jsonb_typeof(unresolved_allergens) = 'array'",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_conversation_sessions_unresolved_allergens_array",
        "conversation_sessions",
        type_="check",
    )
    op.drop_column("conversation_sessions", "unresolved_allergens")