import json
import time
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.testclient import TestClient

from backend import schema_v1 as db
from backend.api import create_app
from backend.database import company_transaction
from backend.tests.test_database import a, b, engine, pytestmark, records


def test_api(engine):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public = key.public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo)
    app = create_app(engine, public.decode(), "test", "monitor")
    client = TestClient(app, base_url="https://testserver/api/v1/")
    admin, employee, colleague = uuid4(), uuid4(), uuid4()

    def auth(subject, company=a, lifetime=300):
        now = int(time.time())
        token = jwt.encode({"sub": str(subject), "company_id": str(company), "iat": now,
                            "exp": now + lifetime, "iss": "test", "aud": "monitor"},
                           key, algorithm="RS256")
        return {"Authorization": f"Bearer {token}"}

    with company_transaction(engine, a) as conn:
        for user in [admin, employee, colleague]:
            conn.execute(db.users.insert().values(
                company_id=a, id=user, email=f"{user}@example.org", full_name="Tester",
                role="admin" if user == admin else "employee"))
    staff = auth(admin)
    personal = auth(employee)
    assert len(app.openapi()["paths"]) == 13
    assert client.get("devices").status_code == 401
    assert client.get("devices", headers=auth(admin, lifetime=-1)).status_code == 401
    assert client.get("devices", headers=auth(admin, b)).status_code == 401
    assert client.get("devices", headers=personal).status_code == 403
    enrollment = client.post("devices/enroll", headers=staff, json={"hostname": "Demo"})
    assert enrollment.status_code == 201
    node = enrollment.json()["device_id"]
    device = {"Authorization": "Bearer " + enrollment.json()["token"]}
    assert "credential" not in client.get("devices", headers=staff).text
    assert client.get("events", headers=device).status_code == 401
    assert client.post("devices/heartbeat", headers=device,
                       json={"collector_version": "1"}).status_code == 204
    with company_transaction(engine, a) as conn:
        conn.execute(db.identity_mappings.insert().values(
            company_id=a, device_id=UUID(node), windows_sid=json.loads(records[0])["actor"]["sid"],
            user_id=employee, valid_from="2000-01-01"))

    def batch(*items):
        response = client.post("events/batch", headers=device, json={"events": items})
        assert response.status_code == 200
        return [receipt["status"] for receipt in response.json()]

    first = dict(json.loads(records[0]), device_id=node)
    assert batch(first, first, {}, dict(first, device_id=str(uuid4())),
                 dict(first, actor=None)) == ["stored", "duplicate", "invalid", "wrong_device", "conflict"]
    assert len(client.get("events", headers=staff).json()) == 1
    assert len(client.get("me/activity", headers=personal).json()) == 1
    assert client.get("me/activity", headers=auth(colleague)).json() == []
    rule = client.post("policies", headers=staff, json={"name": "Demo"}).json()["id"]
    definition = {"name": "Demo", "severity": "medium", "event_type": "application_launch",
                  "device_scope": {"type": "devices", "device_ids": [node]},
                  "conditions": {"all": [{"field": "payload.application_id",
                                          "operator": "equals", "value": "notepad.exe"}]}}
    path = f"policies/{rule}/versions"
    version = client.post(path, headers=staff, json=definition).json()["id"]
    url = f"policy-versions/{version}"
    window = {"start": "2026-12-26T00:00:00Z", "end": "2026-12-27T00:00:00Z"}
    assert client.post(url + "/preview", headers=staff, json=window).json()["matches_count"] == 1
    assert client.get("alerts", headers=staff).json() == []
    assert client.post(url + "/publish", headers=staff).status_code == 200
    assert client.post(url + "/publish", headers=staff).status_code == 409
    at = datetime.now(timezone.utc) + timedelta(seconds=1)
    second = dict(json.loads(records[1]), device_id=node, occurred_at=at.strftime("%Y-%m-%dT%H:%M:%S.%fZ"))
    assert batch(second, second) == ["stored", "duplicate"]
    mine = client.get("me/alerts", headers=personal).json()
    assert len(mine) == 1
    detail = "alerts/" + mine[0]["id"]
    assert client.get(detail, headers=auth(colleague)).status_code == 404
    assert client.get(detail, headers=staff).json()["policy_version_id"] == version
    assert client.get(detail, headers=personal).json()["application_id"] == "Notepad.exe"
    with company_transaction(engine, a) as conn:
        conn.execute(db.devices.update().where(db.devices.c.id == UUID(node)).values(is_active=False))
    assert client.post("events/batch", headers=device, json={"events": [first]}).status_code == 401
