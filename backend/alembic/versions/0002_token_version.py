"""add token version to users

Revision ID: 0002_token_version
Revises: 0001_initial
"""

from alembic import op
import sqlalchemy as sa


revision = "0002_token_version"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "token_version",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column(
        "users",
        "token_version",
    )
