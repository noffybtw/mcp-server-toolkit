"""Pagination: signed opaque cursors for local data, and a bounded page walker for upstream APIs."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from .errors import UpstreamError, UserError

DEFAULT_LIMIT = 50
MAX_LIMIT = 200


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _scope_digest(scope: dict[str, Any]) -> str:
    raw = json.dumps(scope, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()[:16]


def invalid_cursor() -> UserError:
    return UserError(
        "invalid_cursor",
        "The cursor is not valid for this request. Pass next_cursor exactly as returned, with the "
        "same filters, or start again without a cursor.",
    )


class CursorCodec:
    """`<payload>.<signature>`: the payload holds a position and a digest of the filters.

    The key is random per server process, so a cursor is only valid in the session that made it.
    """

    def __init__(self, key: bytes | None = None) -> None:
        self._key = key or os.urandom(32)

    def _sign(self, payload: str) -> bytes:
        return _b64(hmac.new(self._key, payload.encode(), hashlib.sha256).digest()[:16]).encode()

    def encode(self, position: int, scope: dict[str, Any]) -> str:
        payload = _b64(json.dumps({"p": position, "s": _scope_digest(scope)}).encode())
        return f"{payload}.{self._sign(payload).decode()}"

    def decode(self, cursor: str, scope: dict[str, Any]) -> int:
        payload, dot, text = cursor.partition(".")
        try:  # compared as bytes: any character a client sends is refused, not an internal error
            sig = text.encode()
            if not dot or not hmac.compare_digest(sig, self._sign(payload)):
                raise invalid_cursor()
        except UnicodeEncodeError:
            raise invalid_cursor() from None
        try:
            data = json.loads(_unb64(payload))
            position = data["p"]
            digest = data["s"]
        except (ValueError, KeyError, TypeError):
            raise invalid_cursor() from None
        if digest != _scope_digest(scope) or type(position) is not int or position < 0:
            raise invalid_cursor()
        return position


@dataclass(frozen=True)
class Page:
    items: list[Any]
    next_cursor: str | None


async def walk_pages(
    fetch: Callable[[str | None], Awaitable[Page]], *, max_pages: int
) -> list[Any]:
    """Follow next_cursor until it is null; stop on a repeated cursor or after max_pages."""
    items: list[Any] = []
    cursor: str | None = None
    seen: set[str] = set()
    for _ in range(max_pages):
        page = await fetch(cursor)
        items.extend(page.items)
        if page.next_cursor is None:
            return items
        if page.next_cursor in seen:
            raise UpstreamError(
                "upstream_loop", "The upstream service returned the same page cursor twice."
            )
        seen.add(page.next_cursor)
        cursor = page.next_cursor
    raise UserError(
        "too_many_pages",
        f"More than {max_pages} pages; use the paged tool with a cursor instead of a full listing.",
    )
