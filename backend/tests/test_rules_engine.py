from uuid import uuid4

import pytest
from pydantic import ValidationError

from backend.events import ApplicationLaunch, CONTRACT
from backend.rules_engine.evaluator import evaluate_event
from backend.rules_engine.schemas import Policy

examples = CONTRACT / "examples"
launch = ApplicationLaunch.model_validate_json((examples / "valid-event.json").read_text())
anonymous = ApplicationLaunch.model_validate_json((examples / "missing-actor.json").read_text())
app = {"field": "payload.application_id", "operator": "equals", "value": "notepad.exe"}
missing = {"field": "actor.username", "operator": "not_equals", "value": "User"}


def policy(conditions, **kwargs):
    return Policy(name="Test", event_type="application_launch", severity="medium",
                  device_scope={"type": "all"}, conditions=conditions, **kwargs)


@pytest.mark.parametrize("operator,value,expected", [
    ("equals", "notepad.EXE", True), ("not_equals", "NOTEPAD.EXE", False),
    ("in", ["paint.exe", "notepad.exe"], True), ("not_in", ["notepad.exe"], False),
    ("contains", "PAD", True), ("starts_with", "note", True), ("ends_with", "exe", True),
])
def test_operators(operator, value, expected):
    term = dict(app, operator=operator, value=value)
    result = evaluate_event(launch, policy({"all": [term]}))
    assert result.outcome == ("match" if expected else "no_match")
    assert result.evidence[0]["actual"] == "Notepad.exe"
    assert result.evidence[0]["matched"] is expected


@pytest.mark.parametrize("group,value,expected", [
    ("all", "Notepad.exe", "insufficient_data"), ("all", "other", "no_match"),
    ("any", "Notepad.exe", "match"), ("any", "other", "insufficient_data"),
])
def test_missing_identity(group, value, expected):
    result = evaluate_event(anonymous, policy({group: [missing, dict(app, value=value)]}))
    assert result.outcome == expected
    assert result.evidence[0]["matched"] is None


@pytest.mark.parametrize("conditions", [
    {"all": []}, {"any": [app], "all": [app]}, {"all": [dict(app, field="company_id")]},
    {"all": [dict(app, operator="in")]}, {"all": [dict(app, operator="in", value=[])]},
    {"all": [dict(app, operator="regex")]}, {"all": [dict(app, value=15)]},
    {"all": [dict(missing, operator="contains")]},
])
def test_invalid_policy(conditions):
    with pytest.raises(ValidationError):
        policy(conditions)


def test_device_scope_and_action():
    rule = policy({"any": [app]}).model_dump()
    rule["device_scope"] = {"type": "devices", "device_ids": [str(uuid4())]}
    assert evaluate_event(launch, Policy.model_validate(rule)).outcome == "not_applicable"
    with pytest.raises(ValidationError):
        policy({"all": [app]}, action="block")
