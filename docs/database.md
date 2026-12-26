# Company-scoped PostgreSQL database

## Local setup

Use a dedicated empty database. Install Python 3.11+ and PostgreSQL (tested on 18) with btree_gist available. From the repository root install the dependencies with `python -m pip install -r backend/requirements-test.txt`.

1. Set `DATABASE_URL` to the migration owner's SQLAlchemy URL using the `postgresql+psycopg` driver. The owner needs schema creation privileges and permission to install btree_gist, or an administrator can preinstall the extension.
2. Run `python -m alembic upgrade head`. Revision 0001 creates 11 application tables. Revision 0002 adds nullable evidence columns to alerts and replay matches. Revision 0003 stores device credential digests. Downgrading to 0002 removes those digests, to 0001 removes evidence, and to base drops the tables and retains the shared extension.
3. Provision a separate login named `monitor_app` without superuser, ownership or BYPASSRLS privileges. Run `backend/grants.sql` as the owner in this database. Provision company records separately using a trusted provisioning role.
4. Connect the backend as monitor_app. Resolve the enrolled device and company from trusted authentication before calling the storage helper.

```python
from backend.database import company_transaction
from backend.rules_engine.service import process_launch
from backend.events import ApplicationLaunch

launch = ApplicationLaunch.model_validate_json(raw_json)
with company_transaction(engine, company_id) as connection:
    decisions = process_launch(connection, company_id, enrolled_device_id, launch)
```

## Isolation and history

Each transaction sets a local company UUID. Row policies filter reads and constrain writes. Every foreign key between tenant records includes the company. The backend controls the session setting. Keep database credentials inside the backend. Authentication and employee/admin permissions within a company belong to the API.

At READ COMMITTED, identical retries return an empty decision map. Reusing a company's event UUID with changed content raises ValueError. The same UUID in another company is independent. Keep the original UTC text alongside the indexed timestamp to preserve Windows precision. At insertion, resolve the reported SID against the enrolled device's mapping at occurrence time. Unresolved events remain outside employee views.

Coverage, SID assignments and published policy intervals include the start and exclude the end. Missing coverage means unknown. Retire a version and publish its successor in one transaction. Retired versions can still explain late events. Preview inserts snapshot the version, and only live alerts require an effective version. The rules engine evaluates conditions and device scope.

## Verification

Run `python -m pytest -q -rs`. Database tests create a temporary password-protected loopback cluster, migrate up/down/up, use a restricted login, then stop the cluster. They skip when initdb or pg_ctl is missing from PATH. They ignore DATABASE_URL. The fixture uses the three redacted Windows V1 captures.

Keep backend/schema_v1.py frozen for migration reproducibility. Add subsequent changes through new Alembic revisions and update the current metadata separately.
