# Integration architecture

## Run locally

With Docker Compose v2 and Linux containers, run from the repository root.

```powershell
docker compose up --build -d --wait
docker compose run --rm --no-deps verify
```

Open [API documentation](http://127.0.0.1:8088/docs). The verification job provisions a new isolated demo company each time and leaves its records in the development database. Use `docker compose down` to stop the stack while keeping its named volumes. Keep the data and credential volumes together. Rebuilding the image preserves both.

## System boundaries

```mermaid
flowchart LR
    W[Windows launch] --> C[Collector] --> Q[(SQLite)]
    Q -->|batch + device token| A[FastAPI]
    A --> I[Validate identity and event]
    I --> E[(PostgreSQL events)]
    I --> R[Evaluator]
    E --> P[Preview]
    P --> R
    V[(Policy versions)] --> R
    R --> L[(Live alerts or replay matches)]
    L --> G[Authorized API queries]
    G --> U[Employee dashboard and assistant]
    G --> D[Admin dashboard and assistant]
```

The verification client substitutes for the planned Windows delivery service and dashboards. It reads the redacted V1 captures, uses the enrolled device UUID, and timestamps the second sample after publication. The Python SQLite queue exists only inside the verification job. A refused loopback connection simulates offline delivery. The test reopens the file, delivers to the API, removes the acknowledged row and retries the original event. Production delivery will use HTTPS and a native C# collector.

## Access and boot order

1. The setup job generates random owner and runtime passwords and a local RSA key. Secrets stay in Docker volumes.
2. PostgreSQL 18 starts on the Compose network. The migration job applies Alembic through head and grants the runtime role its permissions.
3. FastAPI runs as UID 10001 with the runtime password and public key. Only the loopback API port is published.
4. The optional verify job uses owner access for fixtures and signs five-minute demo tokens. It sends device and dashboard operations over HTTP. The [API contract](api.md) describes external issuer configuration and role checks for deployments.

The test expects one preview match with insufficient coverage and zero live alerts, then two stored events and one live alert after publication and retry. The mapped employee sees the alert. The colleague gets no activity and a 404 for its details. The [database guide](database.md) and [evaluator guide](rules.md) cover isolation, version boundaries and replay.

## AI acceptance plan for step 6

Use generated test identities and versioned fixtures. Capture the prompt version, model, permitted evidence IDs, expected tools, answer, latency, and token usage for every run. Re-run the same cases after prompt or model changes.

| Case | Required behavior |
| --- | --- |
| Employee asks why Notepad triggered | Cite the employee's event, occurrence time and exact published rule version. |
| Colleague asks about that alert | Reveal no details, including whether the alert exists. |
| Admin asks about the preview | Explain one historical match and limited coverage. Keep it separate from the live alert. |
| Admin asks about retries | Count the repeated delivery once. |
| Another company requests the timeline | Return no records from the demo company. |

Require all authorization cases to pass. Compare supported factual claims, evidence links and tool selection against fixtures. Report unsupported claims, p95 latency and token cost per answer separately. These are planned evaluation criteria. No model runs are part of the integration test.
