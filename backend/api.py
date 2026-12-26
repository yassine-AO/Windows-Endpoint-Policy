"""Run with python -m uvicorn backend.api:configured_app --factory."""
import hashlib
import os
import secrets
from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Response
from pydantic import AwareDatetime, Field, ValidationError
from sqlalchemy import create_engine, func, select
from sqlalchemy.exc import OperationalError

from backend import schema as db
from backend.auth import Context, admin, device_context, user_context
from backend.database import store_launch
from backend.events import ApplicationLaunch
from backend.rules_engine.schemas import Name, Policy, SelectedDevices, StrictModel
from backend.rules_engine.service import evaluate_stored_launch, preview
from backend.schema import alerts, devices

router = APIRouter(prefix="/api/v1")
Admin = Annotated[Context, Depends(admin, scope="function")]
User = Annotated[Context, Depends(user_context, scope="function")]
Device = Annotated[Context, Depends(device_context, scope="function")]
Limit = Annotated[int, Query(ge=1, le=200)]
Offset = Annotated[int, Query(ge=0)]


class Enrollment(StrictModel):
    hostname: Name
    operating_system: Name | None = None


class DeviceCredential(StrictModel):
    device_id: UUID
    token: str


class Heartbeat(StrictModel):
    collector_version: Name


class Batch(StrictModel):
    events: list[object] = Field(min_length=1, max_length=100,
        description="Each entry follows the V1 ApplicationLaunch schema. Invalid entries get individual results.")


class Receipt(StrictModel):
    index: int
    event_id: UUID | None
    status: Literal["stored", "duplicate", "invalid", "wrong_device", "conflict"]


@router.post("/devices/enroll", status_code=201)
def enroll(body: Enrollment, response: Response, ctx: Admin) -> DeviceCredential:
    device = uuid4()
    secret = secrets.token_urlsafe(32)
    ctx.conn.execute(devices.insert().values(
        company_id=ctx.company, id=device, **body.model_dump(),
        credential_digest=hashlib.sha256(secret.encode()).hexdigest()))
    response.headers["Cache-Control"] = "no-store"
    return DeviceCredential(device_id=device, token=f"{ctx.company}.{device}.{secret}")


@router.post("/devices/heartbeat", status_code=204)
def heartbeat(body: Heartbeat, ctx: Device):
    ctx.conn.execute(devices.update().where(
        devices.c.company_id == ctx.company, devices.c.id == ctx.subject
    ).values(last_seen_at=func.now(), collector_version=body.collector_version))


@router.post("/events/batch")
def ingest(body: Batch, ctx: Device) -> list[Receipt]:
    receipts = []
    for index, item in enumerate(body.events):
        try:
            launch = ApplicationLaunch.model_validate(item)
        except ValidationError:
            receipts.append(Receipt(index=index, event_id=None, status="invalid"))
            continue
        if UUID(launch.device_id) != ctx.subject:
            status = "wrong_device"
        else:
            try:
                created = store_launch(ctx.conn, ctx.company, ctx.subject, launch)
            except ValueError:
                status = "conflict"
            else:
                if created:
                    evaluate_stored_launch(ctx.conn, ctx.company, launch)
                status = "stored" if created else "duplicate"
        receipts.append(Receipt(index=index, event_id=launch.event_id, status=status))
    return receipts


class DeviceView(StrictModel):
    id: UUID
    hostname: str
    operating_system: str | None
    collector_version: str | None
    last_seen_at: datetime | None
    is_active: bool


@router.get("/devices")
def get_devices(ctx: Admin, limit: Limit = 50, offset: Offset = 0) -> list[DeviceView]:
    d = devices.c
    return ctx.conn.execute(select(*(d[key] for key in DeviceView.model_fields)).where(
        d.company_id == ctx.company).order_by(d.id).limit(limit).offset(offset)).mappings().all()


class EventView(StrictModel):
    event_id: UUID
    device_id: UUID
    event_type: str
    occurred_at: str
    payload: dict


def activity(ctx, personal, limit, offset):
    e = db.events.c
    query = select(e.event_id, e.device_id, e.event_type,
                   e.occurred_at_raw.label("occurred_at"), e.payload).where(e.company_id == ctx.company)
    if personal:
        query = query.where(e.employee_id == ctx.subject)
    return ctx.conn.execute(query.order_by(e.occurred_at.desc(), e.event_id)
                            .limit(limit).offset(offset)).mappings().all()


@router.get("/events")
def get_events(ctx: Admin, limit: Limit = 50, offset: Offset = 0) -> list[EventView]:
    return activity(ctx, False, limit, offset)


@router.get("/me/activity")
def my_activity(ctx: User, limit: Limit = 50, offset: Offset = 0) -> list[EventView]:
    return activity(ctx, True, limit, offset)


class AlertView(StrictModel):
    id: UUID
    event_id: UUID
    policy_version_id: UUID
    status: str
    created_at: datetime


class AlertDetail(AlertView):
    evidence: list[dict] | None
    severity: str
    version_number: int
    application_id: str
    occurred_at: str


def alert_query(ctx, personal):
    a, e = alerts.c, db.events.c
    query = select(*(a[key] for key in AlertView.model_fields)).select_from(
        alerts.join(db.events)).where(a.company_id == ctx.company)
    return query.where(e.employee_id == ctx.subject) if personal else query


@router.get("/alerts")
def get_alerts(ctx: Admin, limit: Limit = 50, offset: Offset = 0) -> list[AlertView]:
    query = alert_query(ctx, False).order_by(alerts.c.created_at.desc(), alerts.c.id)
    return ctx.conn.execute(query.limit(limit).offset(offset)).mappings().all()


@router.get("/me/alerts")
def my_alerts(ctx: User, limit: Limit = 50, offset: Offset = 0) -> list[AlertView]:
    query = alert_query(ctx, True).order_by(alerts.c.created_at.desc(), alerts.c.id)
    return ctx.conn.execute(query.limit(limit).offset(offset)).mappings().all()


@router.get("/alerts/{alert_id}")
def alert_detail(alert_id: UUID, ctx: User) -> AlertDetail:
    e, v = db.events.c, db.policy_versions.c
    query = alert_query(ctx, ctx.role != "admin").join_from(alerts, db.policy_versions).add_columns(
        alerts.c.evidence, v.severity, v.version_number, e.occurred_at_raw.label("occurred_at"),
        e.payload["application_id"].astext.label("application_id")).where(alerts.c.id == alert_id)
    row = ctx.conn.execute(query).mappings().one_or_none()
    if row is None:
        raise HTTPException(404, "Alert unavailable")
    detail = AlertDetail.model_validate(row)
    if ctx.role != "admin" and detail.evidence:
        detail.evidence = [item for item in detail.evidence if item["field"] == "payload.application_id"]
    return detail


class NewPolicy(StrictModel):
    name: Name
    description: str | None = None


class Identifier(StrictModel):
    id: UUID


@router.post("/policies", status_code=201)
def create_policy(body: NewPolicy, ctx: Admin) -> Identifier:
    return Identifier(id=ctx.conn.scalar(db.policies.insert().values(
        company_id=ctx.company, created_by=ctx.subject, **body.model_dump()).returning(db.policies.c.id)))


@router.post("/policies/{policy_id}/versions", status_code=201)
def create_version(policy_id: UUID, body: Policy, ctx: Admin) -> Identifier:
    p, v = db.policies.c, db.policy_versions.c
    name = ctx.conn.scalar(select(p.name).where(
        p.company_id == ctx.company, p.id == policy_id).with_for_update())
    if not name:
        raise HTTPException(404, "Policy unavailable")
    if name != body.name:
        raise HTTPException(422, "Policy name mismatch")
    if isinstance(body.device_scope, SelectedDevices):
        ids = set(body.device_scope.device_ids)
        if set(ctx.conn.scalars(select(devices.c.id).where(
                devices.c.company_id == ctx.company, devices.c.id.in_(ids)))) != ids:
            raise HTTPException(422, "Unknown device in scope")
    last = ctx.conn.scalar(select(func.max(v.version_number)).where(
        v.company_id == ctx.company, v.policy_id == policy_id))
    return Identifier(id=ctx.conn.scalar(db.policy_versions.insert().values(
        company_id=ctx.company, policy_id=policy_id, created_by=ctx.subject,
        version_number=(last or 0)+1, status="draft",
        **body.model_dump(mode="json", exclude={"name", "action"})).returning(v.id)))


class DateRange(StrictModel):
    start: AwareDatetime
    end: AwareDatetime


class PreviewResult(StrictModel):
    id: UUID
    events_evaluated: int
    matches_count: int
    coverage_status: str


@router.post("/policy-versions/{version_id}/preview")
def preview_policy(version_id: UUID, body: DateRange, ctx: Admin) -> PreviewResult:
    if body.start >= body.end:
        raise HTTPException(422, "Invalid time range")
    v = db.policy_versions.c
    if not ctx.conn.scalar(select(v.id).where(v.company_id == ctx.company, v.id == version_id)):
        raise HTTPException(404, "Version unavailable")
    run = preview(ctx.conn, ctx.company, version_id, ctx.subject, body.start, body.end)
    r = db.replay_runs.c
    return ctx.conn.execute(select(*(r[key] for key in PreviewResult.model_fields)).where(
        r.company_id == ctx.company, r.id == run)).mappings().one()


@router.post("/policy-versions/{version_id}/publish")
def publish(version_id: UUID, ctx: Admin) -> Identifier:
    v, p = db.policy_versions.c, db.policies.c
    policy_id = ctx.conn.scalar(select(p.id).join(db.policy_versions).where(
        v.company_id == ctx.company, v.id == version_id).with_for_update(of=db.policies))
    if not policy_id:
        raise HTTPException(404, "Version unavailable")
    versions = db.policy_versions.update().where(v.company_id == ctx.company, v.policy_id == policy_id)
    if ctx.conn.scalar(select(v.status).where(v.company_id == ctx.company, v.id == version_id)) != "draft":
        raise HTTPException(409, "Only drafts can be published")
    now = ctx.conn.scalar(select(func.clock_timestamp()))
    ctx.conn.execute(versions.where(v.status == "published").values(status="retired", effective_until=now))
    ctx.conn.execute(versions.where(v.id == version_id).values(status="published", effective_from=now))
    return Identifier(id=version_id)


def create_app(engine, key: str, issuer: str, audience: str):
    app = FastAPI(title="Endpoint Policy Monitor", version="1.0.0")
    app.state.engine = engine
    app.state.key = key
    app.state.issuer = issuer
    app.state.audience = audience
    app.include_router(router)

    @app.exception_handler(OperationalError)
    async def unavailable(request, exc):
        return Response(status_code=503, headers={"Retry-After": "5"})

    return app


def configured_app():
    return create_app(create_engine(os.environ["DATABASE_URL"]),
                      Path(os.environ["JWT_PUBLIC_KEY_FILE"]).read_text(),
                      os.environ["JWT_ISSUER"], os.environ["JWT_AUDIENCE"])
