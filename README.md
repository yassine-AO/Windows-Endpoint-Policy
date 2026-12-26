# Endpoint Policy Monitor

## C# Windows collector

From the repository root with the .NET 9 SDK on Windows, build and test the foreground collector.

```powershell
dotnet build collector/windows -c Release
dotnet test collector/tests -c Release
```

Run the executable on the authorized test PC in an elevated PowerShell window. Wait for Ready, then launch Notepad, Calculator or Paint. Press Ctrl+C to stop. For a timed run append `--seconds 30`.

```powershell
.\collector\windows\bin\Release\net9.0-windows\EndpointCollector.exe
```

Use `--config PATH` to select a local copy of [appsettings.json](collector/windows/appsettings.json). The bundled configuration uses a test UUID and matches executable names case-insensitively. Each filtered WMI process start emits one V1 JSON line on stdout. Progress and errors go to stderr. Account details can appear in the JSON. The [saved samples](collector/tests/windows-captures.jsonl) use replacement account names and SIDs.

Three Notepad starts from System32 produced six distinct Notepad processes on the test PC. Event counts describe processes and can exceed user actions.

### Durable local queue

The collector commits the original V1 JSON before writing it to stdout. Each device has its own SQLite file in `%LOCALAPPDATA%\EndpointCollector\queue` under the account running the collector. Use `--queue-dir PATH` to choose another directory. Rows contain account information when available. Keep the database local. Pending and rejected rows persist until acknowledged or reviewed, so monitor disk usage during long offline runs.

```powershell
.\collector\windows\bin\Release\net9.0-windows\EndpointCollector.exe --queue-status
```

For manual delivery, configure the enrolled device UUID in a local settings file **before capture** and supply its token through the process environment variable `ENDPOINT_DEVICE_TOKEN`. Run with the same account, configuration and queue directory as capture.

```powershell
.\collector\windows\bin\Release\net9.0-windows\EndpointCollector.exe --config .\collector\windows\appsettings.local.json --send-once
```

This sends up to 100 pending events in insertion order to the local Compose API on 127.0.0.1:8088. A failed request or malformed receipt list leaves the batch intact. Retry with the same command. Stored and duplicate receipts remove rows. Invalid, conflicting and wrong-device receipts retain the original record with a rejection reason outside the retry queue. Check counts with `--queue-status`. The default collector records locally. Automatic delivery and enrollment are planned in 4.3.

## Local integration demo

Run these commands from the repository root with Docker Desktop using Linux containers.

```powershell
docker compose up --build -d --wait
docker compose run --rm --no-deps verify
```

Open [Swagger UI](http://127.0.0.1:8088/docs). The [integration guide](docs/architecture.md) covers the local test identities, sample events, SQLite retry scenario, and AI acceptance plan.

Endpoint Policy Monitor is planned to help IT admins define application-launch policies, preview them against past activity, and investigate alerts. Employees will be able to review their own alerts and ask why they were flagged. Milestone 1 is a local, foreground PowerShell prototype that captures one real process launch on an authorized Windows test PC.

The [MVP functional specification](docs/mvp-spec.md) defines the admin and employee workflows and the end-to-end Notepad demo scenario.

The [sample launch records](docs/sample-application-launches.jsonl) contain three events captured on the Windows test PC with the process account name redacted.

## HTTP API

The [FastAPI contract and setup](docs/api.md) cover dashboard and device authentication, enrollment, per-event receipts, policy publication, replay and personal alerts. Run the Alembic migrations through 0003 before starting the API.

## Rules and historical previews

Use the [rules engine guide](docs/rules.md) to evaluate the Windows example locally. Revision 0002 adds comparison evidence to live alerts and historical matches.

## PostgreSQL database

See the [database setup and isolation guide](docs/database.md) for the 11-table schema, Alembic migration, runtime grants and test environment. Database tests use a temporary PostgreSQL cluster when `initdb` and `pg_ctl` are available on PATH.

## V1 event contract

The [Pydantic model](backend/events.py) exports a [Draft 2020-12 JSON Schema](contracts/events/v1/application_launch.schema.json) for both producers and consumers. Enable date-time format checks in schema validators. Use Python 3.11+ from the repository root.

```powershell
python -m pip install -r backend/requirements-test.txt
python -m pytest -q
```

After changing the model, regenerate with `python -m backend.events` and review the schema diff. Breaking wire changes need a new version. Tests check schema drift, invalid inputs, and the [three real V1 launches](contracts/events/v1/examples/windows.jsonl). Their account names and SIDs are replaced with sample values. The step 2 captures lack PIDs and device UUIDs. Tests supply fixture values only for those older records.

To capture V1 in elevated Windows PowerShell, use this test device UUID and launch Notepad after readiness.

```powershell
powershell.exe -NoProfile -File .\scripts\capture-launch.ps1 -V1 -ExecutableName notepad.exe -DeviceId a4c24758-07b1-4def-9470-25be8523c061 -TimeoutSeconds 30
```

V1 preserves the original executable spelling and UTC timestamp. The required actor field accepts a process account or null. Treat the process ID as context since Windows can reuse it. Preserve the event UUID across delivery retries. Device enrollment, employee mapping, queuing, and ingestion are planned separately.

## Capture a launch with the original step 2 format

From the repository directory in Windows PowerShell, run:

```powershell
powershell.exe -NoProfile -File .\scripts\capture-launch.ps1 -ExecutableName notepad.exe -DeviceId TEST-PC-01 -TimeoutSeconds 30
```

Wait for the `Ready` message, then launch a **new** Notepad process on the same PC, for example from a second PowerShell window:

```powershell
Start-Process "$env:WINDIR\System32\notepad.exe"
```

The script emits one JSON record to standard output, then exits:

```json
{"event_type":"application_launch","application_id":"notepad.exe","device_id":"TEST-PC-01","user_id":"TEST-PC-01\\TestUser","occurred_at":"2026-12-23T12:34:56.1234567Z"}
```

The example values are illustrative. `application_id` and `occurred_at` come from the Windows process-start event. `user_id` is the event's SID translated to an account name when possible; if translation fails, the SID is used. If the event has no usable SID, `user_id` is `null` and a limitation message appears on standard error. Readiness, timeout, and error messages also go to standard error, leaving standard output as JSON only. A timeout exits with code 2 and no JSON; other capture errors exit with code 1.

To verify the timeout, repeat the capture command with `-TimeoutSeconds 5` and do not open Notepad. After the readiness message, expect a timeout message, no JSON, and `$LASTEXITCODE` of `2`.

This uses the local `Win32_ProcessStartTrace` WMI event source. On the current test PC, WMI subscription returned `Access denied` from a non-elevated PowerShell session, so run the command in an elevated Windows PowerShell window on an authorized test PC. Permissions and event availability still depend on the machine's WMI configuration. It observes launches after the readiness message, not processes that were already running. The event identifies the process account, which can differ from the person who initiated the launch. No service, background installation, backend, or database is involved.
