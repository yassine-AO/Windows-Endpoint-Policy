import json
from uuid import uuid4

import pytest
from jsonschema import Draft202012Validator, FormatChecker
from pydantic import ValidationError

from backend.events import ApplicationLaunch, CONTRACT, contract_schema

EXAMPLES = CONTRACT / "examples"
SCHEMA = json.loads((CONTRACT / "application_launch.schema.json").read_text())
VALIDATOR = Draft202012Validator(SCHEMA, format_checker=FormatChecker())


def read_records(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def check_event(data):
    VALIDATOR.validate(data)
    event = ApplicationLaunch.model_validate_json(json.dumps(data))
    assert event.model_dump(exclude_unset=True) == data


def reject(data):
    assert not VALIDATOR.is_valid(data)
    with pytest.raises(ValidationError):
        ApplicationLaunch.model_validate_json(json.dumps(data))


def test_export_matches_model():
    Draft202012Validator.check_schema(SCHEMA)
    assert "date-time" in VALIDATOR.format_checker.checkers
    assert SCHEMA == contract_schema()


def test_real_windows_events():
    records = read_records(EXAMPLES / "windows.jsonl")
    assert len(records) == len({row["event_id"] for row in records}) == 3
    assert len({row["occurred_at"] for row in records}) == 3
    for row in records:
        check_event(row)
        assert row["payload"]["application_id"].casefold() == "notepad.exe"


def test_csharp_collector_captures():
    records = read_records(CONTRACT.parents[2] / "collector/tests/windows-captures.jsonl")
    assert len({row["event_id"] for row in records}) == len(records)
    assert {row["payload"]["application_id"].casefold() for row in records} == {
        "notepad.exe", "calculatorapp.exe", "mspaint.exe",
    }
    for row in records:
        check_event(row)


def test_step_two_captures_need_explicit_enrichment():
    records = read_records(CONTRACT.parents[2] / "docs/sample-application-launches.jsonl")
    assert len(records) == 3
    for record in records:
        reject(record)
        # Synthetic test inputs only. The old collector never recorded a PID.
        data = {
            "event_id": str(uuid4()),
            "schema_version": 1,
            "source": "windows_collector",
            "device_id": "a4c24758-07b1-4def-9470-25be8523c061",
            "event_type": record["event_type"],
            "occurred_at": record["occurred_at"],
            "actor": {"username": record["user_id"]},
            "payload": {"application_id": record["application_id"]},
        }
        reject(data)
        data["payload"]["process_id"] = 100
        check_event(data)


@pytest.fixture
def launch():
    return json.loads((EXAMPLES / "valid-event.json").read_text())


def test_identity_variants(launch):
    check_event(launch)
    check_event(json.loads((EXAMPLES / "missing-actor.json").read_text()))
    check_event(dict(launch, actor={"sid": launch["actor"]["sid"]}))
    del launch["actor"]
    reject(launch)


def test_missing_process_id():
    reject(json.loads((EXAMPLES / "invalid-event.json").read_text()))


@pytest.mark.parametrize("field,value", [
    ("schema_version", 2), ("schema_version", True),
    ("event_type", "domain_visit"), ("source", "browser_extension"),
    ("device_id", "TEST-PC-01"), ("event_id", "00000000-0000-0000-0000-000000000000"),
    ("occurred_at", "2026-02-30T10:00:00Z"), ("occurred_at", "2026-01-01T10:00:00"),
    ("actor", {}), ("actor", {"sid": "invalid"}), ("company_id", "spoofed"),
    ("payload", {"application_id": " ", "process_id": 15}),
    ("payload", {"application_id": "Notepad.exe", "process_id": 0}),
    ("payload", {"application_id": "Notepad.exe", "process_id": "15"}),
    ("payload", {"application_id": "Notepad.exe", "process_id": 15, "extra": True}),
])
def test_invalid_fields(launch, field, value):
    reject({**launch, field: value})
