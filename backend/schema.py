"""Current schema. Leave the revision 0001 definitions untouched."""
from sqlalchemy import Column, MetaData
from sqlalchemy.dialects.postgresql import JSONB

from backend import schema_v1

metadata = MetaData()
for table in schema_v1.metadata.sorted_tables:
    table.to_metadata(metadata)

alerts = metadata.tables["alerts"]
replay_matches = metadata.tables["replay_matches"]
for table in (alerts, replay_matches):
    table.append_column(Column("evidence", JSONB))
