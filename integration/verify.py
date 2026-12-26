"""Exercise the Compose stack via HTTP with a fresh, isolated sample company."""
import json
import sqlite3
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import UUID, uuid4

import jwt

from backend import schema_v1 as db
from integration.local import AUDIENCE, ISSUER, KEY, database

API = "http://api:8000/api/v1/"


def request(path, token, body=None, base=API):
    data = json.dumps(body).encode() if body is not None else None
    req = Request(base + path, data=data, headers={
        "Authorization": "Bearer " + token, "Content-Type": "application/json"})
    with urlopen(req, timeout=10) as response:
        return json.loads(response.read() or b"null")


def sign(company, user):
    now = int(time.time())
    return jwt.encode({"iss": ISSUER, "aud": AUDIENCE, "sub": str(user),
                       "company_id": str(company), "iat": now, "exp": now + 300},
                      KEY.read_bytes(), algorithm="RS256")


def deliver(queue, token, base=API):
    event_id, body = queue.execute("SELECT id, body FROM pending").fetchone()
    receipt, = request("events/batch", token, {"events": [json.loads(body)]}, base)
    if receipt["event_id"] != event_id or receipt["status"] not in ("stored", "duplicate"):
        raise RuntimeError("Unexpected delivery receipt")
    with queue:
        queue.execute("DELETE FROM pending WHERE id=?", (event_id,))
    return receipt["status"]


def verify():
    owner = database(owner=True)
    company, admin, employee, colleague = [uuid4() for _ in range(4)]
    with owner.begin() as conn:
        conn.execute(db.companies.insert().values(id=company, name="Integration demo"))
        for user in [admin, employee, colleague]:
            conn.execute(db.users.insert().values(
                company_id=company, id=user, email=f"{user}@example.invalid",
                full_name="Demo user", role="admin" if user == admin else "employee"))
    staff, personal = sign(company, admin), sign(company, employee)
    enrolled = request("devices/enroll", staff, {"hostname": "DEMO-PC"})
    node, token = enrolled["device_id"], enrolled["token"]
    request("devices/heartbeat", token, {"collector_version": "integration"})
    assert request("devices", staff)[0]["last_seen_at"]
    samples = Path("contracts/events/v1/examples/windows.jsonl").read_text().splitlines()
    first, second = [dict(json.loads(row), device_id=node) for row in samples[:2]]
    with owner.begin() as conn:
        conn.execute(db.identity_mappings.insert().values(
            company_id=company, device_id=UUID(node), windows_sid=first["actor"]["sid"],
            user_id=employee, valid_from="2000-01-01"))
    assert request("events/batch", token, {"events": [first]})[0]["status"] == "stored"
    name = "Restricted Notepad"
    policy = request("policies", staff, {"name": name})["id"]
    version = request(f"policies/{policy}/versions", staff, {
        "name": name, "event_type": "application_launch", "severity": "medium",
        "conditions": {"all": [{"field": "payload.application_id", "operator": "equals",
                                "value": "notepad.exe"}]},
        "device_scope": {"type": "devices", "device_ids": [node]},
    })["id"]
    route = f"policy-versions/{version}/"
    preview = request(route + "preview", staff, {
        "start": "2026-12-26T00:00:00Z", "end": "2026-12-27T00:00:00Z"})
    assert preview["matches_count"] == 1 and preview["coverage_status"] == "insufficient"
    assert request("alerts", staff) == []
    print("PASS enrollment, heartbeat, historical match, incomplete coverage and zero live alerts")
    request(route + "publish", staff, {})
    second["occurred_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "pending.db"
        queue = sqlite3.connect(path)
        with queue:
            queue.execute("CREATE TABLE pending(id TEXT PRIMARY KEY, body TEXT)")
            queue.execute("INSERT INTO pending VALUES (?,?)", (second["event_id"], json.dumps(second)))
        try:
            deliver(queue, token, "http://127.0.0.1:1/")
        except HTTPError:
            raise
        except URLError:
            pass
        else:
            raise AssertionError("Expected offline connection failure")
        queue.close()
        queue = sqlite3.connect(path)
        assert deliver(queue, token) == "stored"
        assert queue.execute("SELECT count(*) FROM pending").fetchone()[0] == 0
        queue.close()
    assert request("events/batch", token, {"events": [second]})[0]["status"] == "duplicate"
    assert len(request("events", staff)) == 2
    alert, = request("alerts", staff)
    detail = "alerts/" + alert["id"]
    assert request(detail, staff)["policy_version_id"] == version
    assert request("me/alerts", personal) == [alert]
    assert request(detail, personal)["evidence"][0]["matched"] is True
    other = sign(company, colleague)
    assert request("me/activity", other) == []
    try:
        request(detail, other)
    except HTTPError as exc:
        assert exc.code == 404
    else:
        raise AssertionError("Unrelated account accessed personal alert")
    print("PASS SQLite reopen, delivery, duplicate retry, two events, one alert and employee isolation")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run verification with assertions enabled")
    verify()
