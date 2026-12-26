"""Frozen baseline for revision 0001. Keep this snapshot stable for fresh installs."""

from sqlalchemy import (
    UUID, BigInteger, Boolean, CheckConstraint, Column, DateTime, ForeignKey,
    ForeignKeyConstraint, Index, Integer, MetaData, Table, Text, UniqueConstraint,
    func, text,
)
from sqlalchemy.dialects.postgresql import JSONB, ExcludeConstraint

metadata = MetaData(naming_convention={
    "pk": "pk_%(table_name)s",
    "fk": "fk_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
})
timestamp = DateTime(timezone=True)


def identifier(name="id"):
    return Column(name, UUID, primary_key=True, server_default=func.gen_random_uuid())


def created():
    return Column("created_at", timestamp, nullable=False, server_default=func.now())


def tenant_table(name, *fields):
    return Table(name, metadata,
                 Column("company_id", UUID, ForeignKey("companies.id"), primary_key=True),
                 *fields)


def reference(field, table, target="id"):
    return ForeignKeyConstraint(["company_id", field], [f"{table}.company_id", f"{table}.{target}"])


def interval(*keys, start, end, condition=None):
    # Adjacent intervals may meet at a boundary. NULL upper bounds stay open.
    return ExcludeConstraint(
        *((key, "=") for key in keys),
        (func.tstzrange(text(start), text(end), "[)"), "&&"),
        where=condition, using="gist",
    )


companies = Table(
    "companies", metadata, identifier(), Column("name", Text, nullable=False),
    created(), Column("is_active", Boolean, nullable=False, server_default="true"),
)

users = tenant_table(
    "users", identifier(), Column("email", Text, nullable=False),
    Column("full_name", Text, nullable=False), Column("role", Text, nullable=False),
    Column("is_active", Boolean, nullable=False, server_default="true"), created(),
    CheckConstraint("role IN ('admin', 'employee')"),
    UniqueConstraint("company_id", "email"),
)

devices = tenant_table(
    "devices", identifier(), Column("hostname", Text, nullable=False),
    Column("operating_system", Text), Column("collector_version", Text),
    Column("enrolled_at", timestamp, nullable=False, server_default=func.now()),
    Column("last_seen_at", timestamp),
    Column("is_active", Boolean, nullable=False, server_default="true"),
)

identity_mappings = tenant_table(
    "identity_mappings", identifier(), Column("device_id", UUID, nullable=False),
    Column("windows_sid", Text, nullable=False), Column("user_id", UUID, nullable=False),
    Column("valid_from", timestamp, nullable=False), Column("valid_until", timestamp),
    reference("device_id", "devices"), reference("user_id", "users"),
    CheckConstraint("valid_until > valid_from"),
    interval("company_id", "device_id", "windows_sid", start="valid_from", end="valid_until"),
)

events = tenant_table(
    "events", Column("event_id", UUID, primary_key=True),
    Column("device_id", UUID, nullable=False), Column("employee_id", UUID),
    Column("event_type", Text, nullable=False), Column("source", Text, nullable=False),
    Column("schema_version", Integer, nullable=False),
    Column("occurred_at", timestamp, nullable=False),
    Column("occurred_at_raw", Text, nullable=False),
    Column("received_at", timestamp, nullable=False, server_default=func.clock_timestamp()),
    Column("actor", JSONB(none_as_null=True)), Column("payload", JSONB, nullable=False),
    reference("device_id", "devices"), reference("employee_id", "users"),
    CheckConstraint("schema_version > 0"),
    CheckConstraint("jsonb_typeof(payload) = 'object'"),
    Index("ix_company_time", "company_id", "occurred_at"),
    Index("ix_device_time", "company_id", "device_id", "occurred_at"),
    Index("ix_employee_time", "company_id", "employee_id", "occurred_at"),
    Index("ix_replay_time", "company_id", "event_type", "occurred_at"),
)

collection_coverage = tenant_table(
    "collection_coverage", identifier(), Column("device_id", UUID, nullable=False),
    Column("event_type", Text, nullable=False), Column("start_time", timestamp, nullable=False),
    Column("end_time", timestamp), Column("status", Text, nullable=False),
    reference("device_id", "devices"), CheckConstraint("end_time > start_time"),
    CheckConstraint("status IN ('available','interrupted','expired')"),
    interval("company_id", "device_id", "event_type", start="start_time", end="end_time"),
)

policies = tenant_table(
    "policies", identifier(), Column("name", Text, nullable=False),
    Column("description", Text), Column("created_by", UUID, nullable=False),
    reference("created_by", "users"), created(),
)

policy_versions = tenant_table(
    "policy_versions", identifier(), Column("policy_id", UUID, nullable=False),
    Column("version_number", Integer, nullable=False), Column("event_type", Text, nullable=False),
    Column("conditions", JSONB, nullable=False), Column("device_scope", JSONB, nullable=False),
    Column("severity", Text, nullable=False), Column("status", Text, nullable=False),
    Column("effective_from", timestamp), Column("effective_until", timestamp),
    Column("created_by", UUID, nullable=False), created(),
    reference("policy_id", "policies"), reference("created_by", "users"),
    UniqueConstraint("company_id", "policy_id", "version_number"),
    CheckConstraint("version_number > 0"),
    CheckConstraint("status IN ('draft','published','retired')"),
    CheckConstraint("status = 'draft' OR effective_from IS NOT NULL"),
    CheckConstraint("status <> 'retired' OR effective_until IS NOT NULL"),
    CheckConstraint("effective_until > effective_from"),
    interval("company_id", "policy_id", start="effective_from", end="effective_until",
             condition=text("status <> 'draft'")),
)

alerts = tenant_table(
    "alerts", identifier(), Column("event_id", UUID, nullable=False),
    Column("policy_version_id", UUID, nullable=False),
    Column("status", Text, nullable=False, server_default="open"), created(),
    Column("reviewed_by", UUID), Column("reviewed_at", timestamp),
    reference("event_id", "events", "event_id"), reference("reviewed_by", "users"),
    reference("policy_version_id", "policy_versions"),
    CheckConstraint("status IN ('open','under_review','resolved','dismissed')"),
    UniqueConstraint("company_id", "event_id", "policy_version_id"),
)

replay_runs = tenant_table(
    "replay_runs", identifier(), Column("policy_version_id", UUID, nullable=False),
    Column("policy_snapshot", JSONB, nullable=False), Column("requested_by", UUID, nullable=False),
    Column("start_time", timestamp, nullable=False), Column("end_time", timestamp, nullable=False),
    Column("status", Text, nullable=False), Column("coverage_status", Text, nullable=False),
    Column("events_evaluated", BigInteger, nullable=False, server_default="0"),
    Column("matches_count", BigInteger, nullable=False, server_default="0"), created(),
    reference("policy_version_id", "policy_versions"), reference("requested_by", "users"),
    CheckConstraint("end_time > start_time"),
    CheckConstraint("matches_count BETWEEN 0 AND events_evaluated"),
    CheckConstraint("status IN ('pending','running','completed','failed')"),
    CheckConstraint("coverage_status IN ('unknown','complete','partial','insufficient')"),
)

replay_matches = tenant_table(
    "replay_matches", Column("replay_run_id", UUID, primary_key=True),
    Column("event_id", UUID, primary_key=True),
    Column("matched_at", timestamp, nullable=False, server_default=func.now()),
    reference("replay_run_id", "replay_runs"), reference("event_id", "events", "event_id"),
)
