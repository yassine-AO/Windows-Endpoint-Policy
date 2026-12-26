"""Store the rule comparisons that produced each match."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "0002"
down_revision = "0001"


def upgrade():
    for table in ("alerts", "replay_matches"):
        op.add_column(table, sa.Column("evidence", JSONB, nullable=True))


def downgrade():
    for table in ("alerts", "replay_matches"):
        op.drop_column(table, "evidence")
