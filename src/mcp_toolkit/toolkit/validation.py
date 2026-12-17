"""Input validation: pydantic models, unknown fields forbidden; errors name fields, not values."""

from __future__ import annotations

from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, StrictBool, ValidationError

from .errors import UserError

MAX_MESSAGE_ERRORS = 5


class ToolInput(BaseModel):
    """Base for every tool input: unknown fields are an error, not silently dropped."""

    model_config = ConfigDict(extra="forbid")


class ToolOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")


Confirm = Annotated[
    StrictBool,
    Field(
        description="Set to true only after the user agreed to this change. "
        "Without it the call is refused and nothing changes."
    ),
]


def validate_arguments(model: type[ToolInput], arguments: dict[str, Any] | None) -> ToolInput:
    """Validate raw arguments; a failure becomes one user-fixable error listing the fields."""
    try:
        return model.model_validate(arguments or {})
    except ValidationError as exc:
        parts = []
        for err in exc.errors(include_url=False, include_input=False)[:MAX_MESSAGE_ERRORS]:
            where = ".".join(str(p) for p in err["loc"]) or "arguments"
            parts.append(f"{where}: {err['msg']}")
        more = exc.error_count() - len(parts)
        if more > 0:
            parts.append(f"and {more} more")
        raise UserError("invalid_arguments", "Invalid arguments: " + "; ".join(parts)) from None


def input_schema(model: type[ToolInput]) -> dict[str, Any]:
    return model.model_json_schema()


def output_schema(model: type[ToolOutput]) -> dict[str, Any]:
    return model.model_json_schema(mode="serialization")
