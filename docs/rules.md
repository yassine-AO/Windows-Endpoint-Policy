# Application launch rules

After installing the test requirements, run this example in Python from the repository root.

```python
from backend.events import ApplicationLaunch, CONTRACT
from backend.rules_engine.schemas import Policy
from backend.rules_engine.evaluator import evaluate_event

event = ApplicationLaunch.model_validate_json((CONTRACT / "examples/valid-event.json").read_bytes())
policy = Policy(
    name="Restricted applications",
    event_type="application_launch",
    conditions={"all": [{"field": "payload.application_id", "operator": "equals", "value": "notepad.exe"}]},
    device_scope={"type": "all"},
    severity="medium",
)
print(evaluate_event(event, policy))
```

Expect a match with the original spelling preserved in evidence. V1 supports detection and the create_alert action. Severity is low, medium, high or critical. Select all company devices or supply `{"type":"devices","device_ids":["<device UUID>"]}`.

## Conditions

Choose one flat group of 1–32 terms using `all` or `any`. Each term contains a field, operator and value. The fields are `payload.application_id`, `source`, `actor.sid` and `actor.username`. All support equals, not_equals, in and not_in. Membership takes a list of 1–100 strings. Only application names use case folding and support contains, starts_with and ends_with.

Out-of-scope events return not_applicable. Missing identity gives an unknown comparison, even for negative operators. One false comparison settles all as no_match. One true comparison settles any as match. If neither settles the result, an unknown gives insufficient_data. Each comparison retains the actual and expected values, operator, field and nullable result.

## Storage

Apply `python -m alembic upgrade head` with the migration owner. Existing rows have null evidence. Validate policy inputs with Policy before writing versions. Name comes from policies. Store event_type, conditions, severity and device_scope on policy_versions. The sole action is implicit.

Use the [database transaction pattern](database.md) after checking caller permissions. process_launch stores each new launch and creates alerts for matching versions effective at occurrence time, including retired ones. Propagate errors so the transaction rolls back. A duplicate returns an empty map.

Call `preview(connection, company_id, version_id, requested_by, start, end)` inside the same kind of transaction. Use timezone-aware boundaries. It returns the run UUID. Preview uses the selected version over the requested half-open interval regardless of publication dates. It persists matches separately and records coverage across scoped devices. Missing coverage can coexist with observed matches. Treat counts as incomplete unless coverage is complete. Use repeatable read for a consistent snapshot during concurrent ingestion.

Evidence may include process account details. Apply the same read permissions as the source event.
