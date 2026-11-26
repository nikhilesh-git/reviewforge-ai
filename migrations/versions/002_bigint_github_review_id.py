"""Widen review_jobs.github_review_id to BIGINT.

Revision ID: 002_bigint_review_id
Revises: 001_initial

GitHub pull-request review IDs have exceeded the signed 32-bit INTEGER range
(max 2,147,483,647), so storing them in an INTEGER column fails with
"integer out of range".
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "002_bigint_review_id"
down_revision: Union[str, None] = "001_initial"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column(
        "review_jobs",
        "github_review_id",
        existing_type=sa.Integer(),
        type_=sa.BigInteger(),
        existing_nullable=True,
    )


def downgrade() -> None:
    op.alter_column(
        "review_jobs",
        "github_review_id",
        existing_type=sa.BigInteger(),
        type_=sa.Integer(),
        existing_nullable=True,
    )
