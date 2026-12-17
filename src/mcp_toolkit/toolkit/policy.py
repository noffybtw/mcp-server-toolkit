"""Policy: every tool declares whether it is read-only and whether it is destructive.

A destructive tool must have a strict boolean `confirm` input that defaults to false, and a
call without `confirm=true` is refused before the handler runs.
"""

from __future__ import annotations

from pydantic import BaseModel
from pydantic.types import Strict

from .errors import UserError


class PolicyError(ValueError):
    """A tool declaration that breaks the policy (raised at registration, not at call time)."""


def check_declaration(
    name: str, read_only: bool, destructive: bool, input_model: type[BaseModel]
) -> None:
    if not isinstance(read_only, bool) or not isinstance(destructive, bool):
        raise PolicyError(f"tool {name}: read_only and destructive must both be declared as bool")
    if read_only and destructive:
        raise PolicyError(f"tool {name}: a read-only tool cannot be destructive")
    field = input_model.model_fields.get("confirm")
    if destructive:
        strict = field is not None and any(isinstance(m, Strict) for m in field.metadata)
        if (
            field is None
            or field.annotation is not bool
            or field.default is not False
            or not strict
        ):
            raise PolicyError(
                f"tool {name}: a destructive tool needs a strict bool `confirm` "
                "that defaults to false"
            )
    elif field is not None:
        raise PolicyError(f"tool {name}: only a destructive tool takes `confirm`")


def enforce(name: str, destructive: bool, arguments: BaseModel) -> None:
    """Refuse a destructive call that is not confirmed. Raises a user-fixable error."""
    if destructive and getattr(arguments, "confirm", False) is not True:
        raise UserError(
            "confirmation_required",
            f"{name} changes data that cannot be restored, so it was refused and nothing changed. "
            "Ask the user to confirm, then call it again with confirm=true.",
        )
