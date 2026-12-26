"""Company context and validated V1 event persistence."""

from contextlib import contextmanager
from datetime import datetime
from uuid import UUID

from sqlalchemy import or_, select, text
from sqlalchemy.dialects.postgresql import insert

from backend.events import ApplicationLaunch
from backend.schema_v1 import events, identity_mappings


@contextmanager
def company_transaction(engine, company_id: UUID):
    """Supply the company from trusted authentication context."""
    with engine.begin() as connection:
        connection.execute(
            text("SELECT set_config('app.company_id', :company, true)"),
            {"company": str(company_id)},
        )
        yield connection


def store_launch(connection, company_id: UUID, device_id: UUID, launch: ApplicationLaunch) -> bool:
    """Return True for a new record, False for an identical retry at READ COMMITTED."""
    if UUID(launch.device_id) != device_id:
        raise ValueError("Launch does not belong to the enrolled device")
    values = launch.model_dump(exclude_unset=True)
    values.update(
        company_id=company_id, device_id=device_id, event_id=UUID(launch.event_id),
        occurred_at_raw=launch.occurred_at,
        occurred_at=datetime.fromisoformat(launch.occurred_at.replace("Z", "+00:00")),
    )
    # Freeze attribution at ingestion. A new mapping must not change old retries.
    employee = None
    sid = getattr(launch.actor, "sid", None)
    if sid:
        mapping = identity_mappings.c
        employee = connection.scalar(select(mapping.user_id).where(
            mapping.company_id == company_id, mapping.device_id == device_id,
            mapping.windows_sid == sid, mapping.valid_from <= values["occurred_at"],
            or_(mapping.valid_until.is_(None), mapping.valid_until > values["occurred_at"]),
        ))
    statement = insert(events).values(**values, employee_id=employee).on_conflict_do_nothing(
        index_elements=["company_id", "event_id"]
    ).returning(events.c.event_id)
    if connection.scalar(statement) is not None:
        return True
    existing = connection.execute(select(events).where(
        events.c.company_id == company_id, events.c.event_id == values["event_id"]
    )).mappings().one()
    if any(existing[key] != value for key, value in values.items()):
        raise ValueError("Conflicting payload for existing event ID")
    return False
