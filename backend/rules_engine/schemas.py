from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


Name = Annotated[str, Field(pattern=r"\S", max_length=512)]


class Condition(StrictModel):
    field: Literal["payload.application_id", "source", "actor.sid", "actor.username"]
    operator: Literal["equals", "not_equals", "in", "not_in", "contains", "starts_with", "ends_with"]
    value: Name | list[Name]

    @model_validator(mode="after")
    def check_operand(self):
        multiple = self.operator in ("in", "not_in")
        if multiple != isinstance(self.value, list) or (multiple and not 1 <= len(self.value) <= 100):
            raise ValueError("in/not_in require 1-100 strings. Other operators require one string.")
        if self.field != "payload.application_id" and self.operator in (
            "contains", "starts_with", "ends_with"
        ):
            raise ValueError("Substring comparisons require an application name")
        return self


Terms = Annotated[list[Condition], Field(min_length=1, max_length=32)]


class All(StrictModel):
    all: Terms


class AnyOf(StrictModel):
    any: Terms


class AllDevices(StrictModel):
    type: Literal["all"]


class SelectedDevices(StrictModel):
    type: Literal["devices"]
    device_ids: list[UUID] = Field(min_length=1)


class Policy(StrictModel):
    name: Name
    event_type: Literal["application_launch"]
    conditions: All | AnyOf
    device_scope: AllDevices | SelectedDevices = Field(discriminator="type")
    severity: Literal["low", "medium", "high", "critical"]
    action: Literal["create_alert"] = "create_alert"
