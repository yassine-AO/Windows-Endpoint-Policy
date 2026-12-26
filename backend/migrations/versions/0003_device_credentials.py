"""Device credentials. Existing devices have no credential until provisioned."""

from alembic import op
import sqlalchemy as sa

revision = "0003"
down_revision = "0002"


def upgrade():
    op.add_column("devices", sa.Column("credential_digest", sa.Text()))


def downgrade():
    op.drop_column("devices", "credential_digest")
