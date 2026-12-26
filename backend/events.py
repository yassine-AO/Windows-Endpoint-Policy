"""V1 wire model. Run python -m backend.events to export the shared schema."""

import json
from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

CONTRACT = Path(__file__).resolve().parents[1] / "contracts/events/v1"
UUID_PATTERN = r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
V4_PATTERN = r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-4[0-9a-fA-F]{3}-[89aAbB][0-9a-fA-F]{3}-[0-9a-fA-F]{12}$"
UTC_PATTERN = r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]{1,7})?Z$"
Name = Annotated[str, Field(pattern=r"\S")]
Sid = Annotated[str, Field(pattern=r"^S-1-[0-9]+(-[0-9]+)+$")]


class WireModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Actor(WireModel):
    sid: Sid
    username: Name | None = None


class UsernameOnly(WireModel):
    username: Name


class LaunchPayload(WireModel):
    application_id: Name
    process_id: int = Field(gt=0, le=4294967295)


class ApplicationLaunch(WireModel):
    event_id: str = Field(pattern=V4_PATTERN)
    schema_version: Literal[1]
    event_type: Literal["application_launch"]
    source: Literal["windows_collector"]
    device_id: str = Field(pattern=UUID_PATTERN)
    occurred_at: str = Field(pattern=UTC_PATTERN, json_schema_extra={"format": "date-time"})
    actor: Actor | UsernameOnly | None
    payload: LaunchPayload

    @field_validator("schema_version", mode="before")
    @classmethod
    def require_integer(cls, value):
        if type(value) is not int:
            raise ValueError("schema_version must be an integer")
        return value

    @field_validator("occurred_at")
    @classmethod
    def validate_timestamp(cls, value: str) -> str:
        # Check calendar validity while preserving Windows' seventh fractional digit.
        datetime.fromisoformat(value.replace("Z", "+00:00"))
        return value


def contract_schema() -> dict:
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        **ApplicationLaunch.model_json_schema(),
    }


if __name__ == "__main__":
    CONTRACT.mkdir(parents=True, exist_ok=True)
    path = CONTRACT / "application_launch.schema.json"
    path.write_text(json.dumps(contract_schema(), indent=2) + "\n", encoding="utf-8")
