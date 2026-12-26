"""Current schema. Leave the revision 0001 definitions untouched."""
from sqlalchemy import Column, MetaData, Text
from sqlalchemy.dialects.postgresql import JSONB

from backend import schema_v1

metadata = MetaData()
for table in schema_v1.metadata.sorted_tables:
    table.to_metadata(metadata)

devices = metadata.tables["devices"]
devices.append_column(Column("credential_digest", Text))
events = metadata.tables["events"]
policies = metadata.tables["policies"]
policy_versions = metadata.tables["policy_versions"]
replay_runs = metadata.tables["replay_runs"]

alerts = metadata.tables["alerts"]
replay_matches = metadata.tables["replay_matches"]
for table in (alerts, replay_matches):
    table.append_column(Column("evidence", JSONB))
