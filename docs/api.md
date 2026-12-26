# HTTP contract v1

Run the [database migration](database.md) through revision 0003. Set DATABASE_URL to the restricted monitor_app URL for runtime. Install backend/requirements-api.txt. Provide JWT_PUBLIC_KEY_FILE (RSA public key PEM), JWT_ISSUER and JWT_AUDIENCE. Start locally with `python -m uvicorn backend.api:configured_app --factory`. The interactive contract is at /docs and the generated JSON at /openapi.json. Use HTTPS for network deployments.

## Authority

Dashboard calls use a Bearer RS256 JWT signed by a trusted external issuer. Required claims are iss, aud, iat, exp, sub (platform user UUID) and company_id (UUID). Provision companies, users and device/SID assignments separately. Each request checks company, user and database role. Admins manage all devices in their company. Employees see resolved personal events only. Unknown actors remain admin-only. An inaccessible alert returns 404.

The admin enrolls a device and transfers its one-time response to the collector over a trusted channel. The collector sends that device token as a bearer credential. The server stores its SHA-256 digest, checks the company and device on every call and rejects inactive devices. Never log or commit the returned token. Deactivate a device to revoke it. Existing devices with no digest cannot authenticate until provisioned.

## Routes under /api/v1

| Method and route | Caller | Result |
| --- | --- | --- |
| POST /devices/enroll | Admin | Send hostname and optional operating_system. Returns device_id and token once. |
| POST /devices/heartbeat | Device | Send collector_version. Returns 204. |
| POST /events/batch | Device | Ordered receipts for 1–100 V1 events |
| GET /devices | Admin | Device registration and last heartbeat |
| GET /events | Admin | Company activity |
| POST /policies | Admin | Send name and optional description. Returns id. |
| POST /policies/{policy_id}/versions | Admin | Submit a [policy](rules.md) with the same name. Returns draft id. |
| POST /policy-versions/{version_id}/preview | Admin | Send timezone-aware start and end. Returns run id, counts and coverage. |
| POST /policy-versions/{version_id}/publish | Admin | Activate a draft immediately and retire its predecessor atomically. |
| GET /alerts | Admin | Company alerts |
| GET /alerts/{alert_id} | Admin or owner | Alert, event time, application, severity, version and authorized comparisons |
| GET /me/activity | Dashboard | Personal activity |
| GET /me/alerts | Dashboard | Personal alerts |

Lists accept limit (1–200, default 50) and offset (default 0). Preview windows include start and exclude end. See [the HTTP integration test](../backend/tests/test_api.py) for the complete request sequence.

## Batch example

Replace the device_id with the enrolled UUID. Preserve each event ID and its original content across retries.

```json
{"events":[{"event_id":"cae49d17-e3bd-43aa-b0d2-ce342eeecc0d","schema_version":1,"event_type":"application_launch","source":"windows_collector","device_id":"a4c24758-07b1-4def-9470-25be8523c061","occurred_at":"2026-12-26T11:18:36.7036097Z","actor":null,"payload":{"application_id":"Notepad.exe","process_id":12880}},{}]}
```

```json
[{"index":0,"event_id":"cae49d17-e3bd-43aa-b0d2-ce342eeecc0d","status":"stored"},{"index":1,"event_id":null,"status":"invalid"}]
```

Only remove stored or duplicate items after a successful HTTP response. Isolate invalid, wrong_device and conflict entries for review by index. A conflict means an ID already identifies different content. Keep the original batch on connection failure or server error and retry with backoff. Respect Retry-After on 503. The database transaction commits before acknowledgment. A lost response can safely be retried.

401 indicates missing, expired or inactive credentials. 403 indicates insufficient role. 404 covers unavailable resources. 409 indicates an invalid publication transition. 422 indicates an invalid request envelope or policy. A 200 batch response can include rejected items.

The API consumes externally issued tokens. The identity provider, collector queue, browser dashboard and assistant endpoint are separate deliverables.
