"""Use inside company_transaction, after authorization. Let failures roll back."""
from datetime import datetime
from uuid import UUID

from sqlalchemy import or_, select

from backend import schema_v1 as db
from backend.database import store_launch
from backend.events import ApplicationLaunch
from backend.schema import alerts, replay_matches
from .evaluator import evaluate_event
from .schemas import Policy, SelectedDevices


def _policy(row):
    return Policy(name=row.name, event_type=row.event_type, conditions=row.conditions,
                  device_scope=row.device_scope, severity=row.severity)


def _versions(company_id):
    versions, policies = db.policy_versions, db.policies
    return select(versions, policies.c.name).join(policies).where(
        versions.c.company_id == company_id
    )


def process_launch(conn, company_id: UUID, device_id: UUID, launch: ApplicationLaunch):
    """Store once and evaluate every version effective at the launch time."""
    if not store_launch(conn, company_id, device_id, launch):
        return {}
    return evaluate_stored_launch(conn, company_id, launch)


def evaluate_stored_launch(conn, company_id: UUID, launch: ApplicationLaunch):
    """Evaluate a newly inserted record within its ingestion transaction."""
    at = datetime.fromisoformat(launch.occurred_at.replace("Z", "+00:00"))
    v = db.policy_versions.c
    query = _versions(company_id).where(
        v.event_type == launch.event_type, v.status != "draft", v.effective_from <= at,
        or_(v.effective_until.is_(None), v.effective_until > at),
    )
    decisions = {}
    for row in conn.execute(query):
        decision = evaluate_event(launch, _policy(row))
        decisions[row.id] = decision
        if decision.outcome == "match":
            conn.execute(alerts.insert().values(
                company_id=company_id, event_id=UUID(launch.event_id),
                policy_version_id=row.id, evidence=decision.evidence,
            ))
    return decisions


def _coverage(conn, company_id, device_ids, event_type, start, end):
    c = db.collection_coverage.c
    windows = conn.execute(select(c.device_id, c.start_time, c.end_time).where(
        c.company_id == company_id, c.device_id.in_(device_ids),
        c.event_type == event_type, c.status == "available", c.start_time < end,
        or_(c.end_time.is_(None), c.end_time > start),
    ).order_by(c.start_time))
    # Windows cannot overlap. Only extend a continuous prefix of the requested period.
    through = dict.fromkeys(device_ids, start)
    available = False
    for device, lower, upper in windows:
        available = True
        if lower <= through[device]:
            through[device] = upper or end
    if not available:
        return "insufficient"
    return "complete" if min(through.values()) >= end else "partial"


def preview(conn, company_id: UUID, version_id: UUID, requested_by: UUID,
            start: datetime, end: datetime):
    """Evaluate one locked version over [start, end), independent of activation dates."""
    if start.tzinfo is None or end.tzinfo is None or start >= end:
        raise ValueError("Provide a nonempty timezone-aware interval")
    versions = db.policy_versions
    version = conn.execute(_versions(company_id).where(
        versions.c.id == version_id
    ).with_for_update(read=True, of=versions)).one()
    policy = _policy(version)
    scope = policy.device_scope
    devices = set(conn.scalars(select(db.devices.c.id).where(db.devices.c.company_id == company_id)))
    if isinstance(scope, SelectedDevices):
        if not devices.issuperset(scope.device_ids):
            raise ValueError("Unknown device in scope")
        devices = set(scope.device_ids)

    coverage = _coverage(conn, company_id, devices, policy.event_type, start, end)
    runs = db.replay_runs
    run_id = conn.scalar(runs.insert().values(
        company_id=company_id, policy_version_id=version_id, requested_by=requested_by,
        start_time=start, end_time=end, status="running", coverage_status=coverage,
    ).returning(runs.c.id))
    e = db.events.c
    query = select(db.events).where(
        e.company_id == company_id, e.device_id.in_(devices), e.event_type == policy.event_type,
        e.occurred_at >= start, e.occurred_at < end,
    )
    evaluated = matches = unknown = 0
    for row in conn.execute(query.execution_options(yield_per=500)):
        event = ApplicationLaunch(
            event_id=str(row.event_id), schema_version=row.schema_version,
            event_type=row.event_type, source=row.source, device_id=str(row.device_id),
            occurred_at=row.occurred_at_raw, actor=row.actor, payload=row.payload,
        )
        decision = evaluate_event(event, policy)
        evaluated += 1
        if decision.outcome == "insufficient_data":
            unknown += 1
        if decision.outcome == "match":
            conn.execute(replay_matches.insert().values(
                company_id=company_id, replay_run_id=run_id, event_id=row.event_id,
                evidence=decision.evidence,
            ))
            matches += 1
    if unknown == evaluated and unknown:
        coverage = "insufficient"
    elif unknown and coverage == "complete":
        coverage = "partial"
    conn.execute(runs.update().where(
        runs.c.company_id == company_id, runs.c.id == run_id
    ).values(status="completed", events_evaluated=evaluated,
             matches_count=matches, coverage_status=coverage))
    return run_id
