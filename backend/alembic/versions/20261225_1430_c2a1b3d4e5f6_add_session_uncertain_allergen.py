"""Add uncertain_allergen_reason to conversation_sessions.

Revision ID: c2a1b3d4e5f6
Revises: 1767e266bcdf
Create Date: 2026-12-25 14:30:00.000000+00:00
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c2a1b3d4e5f6"
down_revision: Union[str, None] = "1767e266bcdf"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "conversation_sessions",
        sa.Column("uncertain_allergen_reason", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("conversation_sessions", "uncertain_allergen_reason")
