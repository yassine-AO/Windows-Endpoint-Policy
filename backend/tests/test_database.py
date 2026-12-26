"""Integration tests own a disposable loopback-only PostgreSQL cluster."""

import json
import secrets
import shutil
import socket
import subprocess
from datetime import datetime
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import URL, create_engine, func, inspect, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from backend import schema_v1 as db
from backend.database import company_transaction, store_launch
from backend.events import ApplicationLaunch, CONTRACT
from backend.rules_engine.service import preview, process_launch
from backend.schema import alerts, replay_matches

pytestmark = pytest.mark.skipif(
    not shutil.which("initdb") or not shutil.which("pg_ctl"),
    reason="PostgreSQL server tools required for isolated database tests",
)
records = (CONTRACT / "examples/windows.jsonl").read_text().splitlines()
launches = [ApplicationLaunch.model_validate_json(row) for row in records]
device = UUID(launches[0].device_id)
a, b = uuid4(), uuid4()


@pytest.fixture(scope="module")
def engine(tmp_path_factory):
    root = tmp_path_factory.mktemp("postgres")
    data = root / "data"
    password = secrets.token_hex(24)
    password_file = root / "pw"
    password_file.write_text(password)
    subprocess.run(["initdb", "-D", data, "-U", "owner", "-A", "scram-sha-256",
                    "--pwfile", password_file, "--encoding=UTF8", "--locale=C"], check=True)
    password_file.unlink()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    ctl = ["pg_ctl", "-D", data, "-w"]
    subprocess.run([*ctl, "-l", root / "log", "-o", f"-h 127.0.0.1 -p {port}", "start"],
                   check=True)
    url = URL.create("postgresql+psycopg", username="owner", password=password,
                     host="127.0.0.1", port=port, database="postgres")
    owner = create_engine(url)
    runtime = create_engine(url.set(username="monitor_app"), pool_size=1)
    try:
        with owner.begin() as conn:
            cfg = Config("alembic.ini")
            cfg.attributes["connection"] = conn
            command.upgrade(cfg, "head")
            command.downgrade(cfg, "base")
            assert not set(db.metadata.tables).intersection(inspect(conn).get_table_names())
            command.upgrade(cfg, "head")
            conn.exec_driver_sql(f"CREATE ROLE monitor_app LOGIN PASSWORD '{password}'")
            conn.exec_driver_sql((CONTRACT.parents[2] / "backend/grants.sql").read_text())
            conn.execute(db.companies.insert(), [{"id": x, "name": str(x)} for x in (a, b)])
        yield runtime
    finally:
        runtime.dispose()
        owner.dispose()
        subprocess.run([*ctl, "-m", "fast", "stop"], check=True)


def test_isolation(engine):
    with company_transaction(engine, a) as conn:
        assert conn.scalars(select(db.companies.c.id)).all() == [a]
        rows = conn.execute(text("""
            SELECT relname FROM pg_class WHERE relrowsecurity AND relforcerowsecurity
            AND relnamespace = 'public'::regnamespace
        """))
        assert set(rows.scalars()) == set(db.metadata.tables)
    with engine.begin() as conn:
        assert conn.scalar(select(func.count()).select_from(db.companies)) == 0
    with pytest.raises(DBAPIError) as error, company_transaction(engine, a) as conn:
        conn.execute(db.devices.insert().values(company_id=b, hostname="wrong"))
    assert error.value.orig.sqlstate == "42501"


def test_events(engine):
    for company in (a, b):
        with company_transaction(engine, company) as conn:
            conn.execute(db.devices.insert().values(company_id=company, id=device, hostname="PC"))
            for launch in launches:
                assert store_launch(conn, company, device, launch)
                assert not store_launch(conn, company, device, launch)
            rows = conn.execute(select(db.events).order_by(db.events.c.occurred_at)).mappings().all()
            assert len(rows) == 3
            assert all(row.company_id == company for row in rows)
            assert [row.occurred_at_raw for row in rows] == [e.occurred_at for e in launches]
            changed = json.loads(records[0])
            changed["payload"]["process_id"] += 1
            with pytest.raises(ValueError, match="Conflicting"):
                store_launch(conn, company, device, ApplicationLaunch.model_validate(changed))
            with pytest.raises(ValueError, match="enrolled"):
                store_launch(conn, company, uuid4(), launches[0])


def test_cross_company_reference(engine):
    other = uuid4()
    with company_transaction(engine, b) as conn:
        conn.execute(db.users.insert().values(
            company_id=b, id=other, email="admin@example.org", full_name="B", role="admin"))
    with pytest.raises(IntegrityError) as error, company_transaction(engine, a) as conn:
        conn.execute(db.policies.insert().values(company_id=a, name="Test", created_by=other))
    assert error.value.orig.sqlstate == "23503"


def test_policy_history_and_replay(engine):
    with company_transaction(engine, a) as conn:
        user, rule, version, node, event = [uuid4() for _ in range(5)]
        conn.execute(db.users.insert().values(
            company_id=a, id=user, email="admin@example.org", full_name="A", role="admin"))
        conn.execute(db.devices.insert().values(company_id=a, id=node, hostname="PC"))
        launch = launches[0].model_copy(update={"device_id": str(node), "event_id": str(event)})
        store_launch(conn, a, node, launch)
        conn.execute(db.policies.insert().values(company_id=a, id=rule, name="Test", created_by=user))
        draft = dict(company_id=a, policy_id=rule, created_by=user, status="draft",
                     event_type="application_launch", conditions={"app": "test"},
                     device_scope={"all": True}, severity="low")
        conn.execute(db.policy_versions.insert().values(**draft, id=version, version_number=1))
        run = conn.scalar(db.replay_runs.insert().values(
            company_id=a, policy_version_id=version, requested_by=user, status="pending",
            coverage_status="unknown", start_time="2026-12-26", end_time="2026-12-27",
        ).returning(db.replay_runs.c.id))
        conn.execute(db.replay_matches.insert().values(company_id=a, replay_run_id=run, event_id=event))
        assert conn.scalar(select(func.count()).select_from(db.alerts)) == 0
        alert = db.alerts.insert().values(company_id=a, event_id=event, policy_version_id=version)
        with pytest.raises(IntegrityError) as error, conn.begin_nested():
            conn.execute(alert)
        assert error.value.orig.sqlstate == "23514"
        update = db.policy_versions.update().where(db.policy_versions.c.id == version)
        conn.execute(update.values(conditions={"app": "Notepad.exe"}, status="published",
                                   effective_from="2026-12-26"))
        assert conn.scalar(select(db.replay_runs.c.policy_snapshot))["conditions"] == {"app": "test"}
        conn.execute(alert)
        for statement, code in [
            (alert, "23505"),
            (update.values(conditions={}), "23514"),
            (db.policy_versions.insert().values(**{**draft, "status": "published"},
                version_number=2, effective_from="2026-12-26"), "23P01"),
        ]:
            with pytest.raises(IntegrityError) as error, conn.begin_nested():
                conn.execute(statement)
            assert error.value.orig.sqlstate == code
        conn.execute(update.values(status="retired", effective_until="2026-12-27"))


def test_coverage_and_identity_intervals(engine):
    with company_transaction(engine, a) as conn:
        node, user = uuid4(), uuid4()
        conn.execute(db.devices.insert().values(company_id=a, id=node, hostname="Shared"))
        conn.execute(db.users.insert().values(
            company_id=a, id=user, email="shared@example.org", full_name="Shared", role="employee"))
        coverage = db.collection_coverage.insert().values(
            company_id=a, device_id=node, event_type="application_launch", status="available")
        mapping = db.identity_mappings.insert().values(
            company_id=a, device_id=node, user_id=user, windows_sid="S-1-5-18")
        for statement, start, end in [
            (coverage, "start_time", "end_time"), (mapping, "valid_from", "valid_until")
        ]:
            conn.execute(statement.values({start: "2026-12-25", end: "2026-12-26"}))
            conn.execute(statement.values({start: "2026-12-26"}))
            with pytest.raises(IntegrityError) as error, conn.begin_nested():
                conn.execute(statement.values({start: "2026-12-27"}))
            assert error.value.orig.sqlstate == "23P01"


def test_live_and_replay_use_identical_evidence(engine):
    user, rule, version, node = [uuid4() for _ in range(4)]
    samples = [row.model_copy(update={"device_id": str(node), "event_id": str(uuid4())})
               for row in launches]
    start, boundary, end = [datetime.fromisoformat(row.occurred_at) for row in samples]
    with company_transaction(engine, b) as conn:
        conn.execute(db.users.insert().values(
            company_id=b, id=user, email="review@example.org", full_name="Reviewer", role="admin"))
        conn.execute(db.devices.insert().values(company_id=b, id=node, hostname="Monitor"))
        conn.execute(db.policies.insert().values(company_id=b, id=rule, name="Demo", created_by=user))
        conn.execute(db.policy_versions.insert().values(
            company_id=b, id=version, policy_id=rule, version_number=1, created_by=user,
            status="draft", event_type="application_launch", severity="medium",
            device_scope={"type": "devices", "device_ids": [str(node)]},
            conditions={"all": [{"field": "payload.application_id",
                                 "operator": "equals", "value": "notepad.exe"}]}))
        assert process_launch(conn, b, node, samples[0]) == {}
        run = preview(conn, b, version, user, start, end)
        runs = db.replay_runs.c
        assert conn.scalar(select(runs.coverage_status).where(runs.id == run)) == "insufficient"
        assert conn.scalar(select(replay_matches.c.event_id).where(
            replay_matches.c.replay_run_id == run)) == UUID(samples[0].event_id)
        assert conn.scalar(select(func.count()).select_from(alerts)) == 0
        conn.execute(db.policy_versions.update().where(db.policy_versions.c.id == version).values(
            status="published", effective_from=boundary, effective_until=end))
        result = process_launch(conn, b, node, samples[1])
        assert result[version].outcome == "match"
        assert process_launch(conn, b, node, samples[1]) == {}
        assert process_launch(conn, b, node, samples[2]) == {}
        coverage = db.collection_coverage.insert().values(
            company_id=b, device_id=node, event_type="application_launch", status="available")
        conn.execute(coverage.values(start_time=start, end_time=boundary))
        partial = preview(conn, b, version, user, start, end)
        assert conn.scalar(select(runs.coverage_status).where(runs.id == partial)) == "partial"
        conn.execute(coverage.values(start_time=boundary, end_time=end))
        complete = preview(conn, b, version, user, start, end)
        row = conn.execute(select(db.replay_runs).where(runs.id == complete)).one()
        assert (row.events_evaluated, row.matches_count, row.coverage_status) == (2, 2, "complete")
        live = conn.execute(select(alerts).where(alerts.c.policy_version_id == version)).one()
        assert live.event_id == UUID(samples[1].event_id)
        assert live.evidence == result[version].evidence == conn.scalar(
            select(replay_matches.c.evidence).where(
                replay_matches.c.replay_run_id == complete, replay_matches.c.event_id == live.event_id))
