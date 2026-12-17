"""Error mapping: a client sees either a user-fixable message or one fixed internal-error text.

User-fixable errors carry a short code and a message that says what to change. Everything else
becomes `internal_error` with a random reference; the details (traceback included) go to the
server log only, after every registered secret has been replaced by a placeholder.
"""

from __future__ import annotations

import json
import secrets
import traceback
from typing import Any

USER_FIXABLE = "user_fixable"
INTERNAL = "internal"
REDACTED = "<redacted>"


class ToolFailure(Exception):
    """A failure the tool expected. `message` is safe to show to the client."""

    kind = USER_FIXABLE

    def __init__(self, code: str, message: str, **details: Any) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details


class UserError(ToolFailure):
    """Bad input, a missing record, a refused action: the caller can fix it."""


class RetryLater(UserError):
    """The upstream service is throttling or failing; the same call may work later."""

    def __init__(self, message: str, retry_after_s: float | None = None) -> None:
        super().__init__("retry_later", message, retry_after_s=retry_after_s)


class UpstreamError(ToolFailure):
    """The upstream service answered in a way this server cannot use; not the caller's fault."""

    kind = INTERNAL


class InternalError(ToolFailure):
    """Something the caller cannot fix. The message never holds the cause."""

    kind = INTERNAL

    def __init__(self, ref: str) -> None:
        super().__init__(
            "internal_error",
            f"The server hit an internal error (reference {ref}). Nothing in the request needs "
            "to change; the server log has the details.",
            ref=ref,
        )


def new_ref() -> str:
    return secrets.token_hex(4)


def error_payload(failure: ToolFailure) -> dict[str, Any]:
    body: dict[str, Any] = {"kind": failure.kind, "code": failure.code, "message": failure.message}
    retry_after = failure.details.get("retry_after_s")
    if retry_after is not None:
        body["retry_after_s"] = retry_after
    return {"error": body}


def error_text(failure: ToolFailure) -> str:
    return json.dumps(error_payload(failure), ensure_ascii=False)


class Redactor:
    """Replaces registered secret values in any text before it is logged or returned."""

    def __init__(self) -> None:
        self._values: set[str] = set()

    def add(self, value: str | None) -> None:
        if value and len(value) >= 4:
            self._values.add(value)

    def __call__(self, text: str) -> str:
        for value in sorted(self._values, key=len, reverse=True):
            text = text.replace(value, REDACTED)
        return text


def describe_exception(exc: BaseException, redact: Redactor) -> str:
    """Traceback text for the server log, with secrets replaced."""
    return redact("".join(traceback.format_exception(exc)))
