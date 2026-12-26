from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from backend.events import ApplicationLaunch
from .schemas import All, Condition, Policy, SelectedDevices


@dataclass(frozen=True)
class Decision:
    outcome: Literal["match", "no_match", "insufficient_data", "not_applicable"]
    evidence: list[dict]


def compare(actual: str, term: Condition) -> bool:
    def normalize(value):
        return value.casefold() if term.field == "payload.application_id" else value

    actual = normalize(actual)
    if isinstance(term.value, list):
        found = actual in {normalize(item) for item in term.value}
        return found if term.operator == "in" else not found
    expected = normalize(term.value)
    match term.operator:
        case "equals":
            return actual == expected
        case "not_equals":
            return actual != expected
        case "contains":
            return expected in actual
        case "starts_with":
            return actual.startswith(expected)
        case "ends_with":
            return actual.endswith(expected)
    raise ValueError("Unsupported operator")


def evaluate_event(event: ApplicationLaunch, policy: Policy) -> Decision:
    scope = policy.device_scope
    if event.event_type != policy.event_type or (
        isinstance(scope, SelectedDevices) and UUID(event.device_id) not in scope.device_ids
    ):
        return Decision("not_applicable", [])

    fields = {
        "payload.application_id": event.payload.application_id,
        "source": event.source,
        "actor.sid": getattr(event.actor, "sid", None),
        "actor.username": getattr(event.actor, "username", None),
    }
    group = policy.conditions
    require_all = isinstance(group, All)
    evidence = []
    for term in (group.all if require_all else group.any):
        actual = fields[term.field]
        matched = None if actual is None else compare(actual, term)
        evidence.append({"field": term.field, "operator": term.operator,
                         "expected": term.value, "actual": actual, "matched": matched})

    results = [item["matched"] for item in evidence]
    if require_all and False in results:
        return Decision("no_match", evidence)
    if not require_all and True in results:
        return Decision("match", evidence)
    if None in results:
        return Decision("insufficient_data", evidence)
    return Decision("match" if require_all else "no_match", evidence)
