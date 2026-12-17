"""In-memory stand-in for the five Todoist task endpoints, for the offline demo and tests.

Response shapes follow the documented ItemSyncView and PaginatedList objects of the Todoist API
v1 reference (all required keys present, values invented). Docs-based, not captured.
"""

from __future__ import annotations

import itertools
import json
from typing import Any

import httpx

ID_LETTERS = "AbCdEfGhJkMnPqRs"


def make_item(task_id: str, content: str, **overrides: Any) -> dict[str, Any]:
    item: dict[str, Any] = {
        "user_id": "uDemo",
        "id": task_id,
        "project_id": "pInbox",
        "section_id": None,
        "parent_id": None,
        "added_by_uid": "uDemo",
        "assigned_by_uid": None,
        "responsible_uid": None,
        "labels": [],
        "deadline": None,
        "duration": None,
        "is_collapsed": False,
        "checked": False,
        "is_deleted": False,
        "added_at": "2026-12-17T09:00:00.000000Z",
        "completed_at": None,
        "completed_by_uid": None,
        "updated_at": "2026-12-17T09:00:00.000000Z",
        "due": None,
        "priority": 1,
        "child_order": 1,
        "order_key": "a0",
        "content": content,
        "description": "",
        "note_count": 0,
        "day_order": -1,
        "completed_count": 0,
        "postponed_count": 0,
        "attribution": None,
    }
    item.update(overrides)
    return item


class FakeTodoist:
    """`transport` serves GET/POST/DELETE on /api/v1/tasks... from a dict; records every request."""

    def __init__(self, page_size_cap: int = 200) -> None:
        self.items: dict[str, dict[str, Any]] = {}
        self.requests: list[httpx.Request] = []
        self.page_size_cap = page_size_cap
        self._ids = (f"6J{a}{b}xPqR2mWv9cTa" for a, b in itertools.product(ID_LETTERS, repeat=2))
        self.transport = httpx.MockTransport(self.handle)

    def add(self, content: str, **overrides: Any) -> dict[str, Any]:
        task_id = next(self._ids)
        self.items[task_id] = make_item(task_id, content, **overrides)
        return self.items[task_id]

    def _error(self, status: int, tag: str) -> httpx.Response:
        body = {"error": tag.title(), "error_code": 1, "error_extra": {}, "error_tag": tag}
        body["http_code"] = status
        return httpx.Response(status, json=body)

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if not request.headers.get("Authorization", "").startswith("Bearer "):
            return self._error(401, "UNAUTHORIZED")
        parts = request.url.path.strip("/").split("/")
        if parts[:3] != ["api", "v1", "tasks"]:
            return self._error(404, "NOT_FOUND")
        rest = parts[3:]
        if not rest and request.method == "GET":
            return self._list(request)
        if not rest and request.method == "POST":
            body = json.loads(request.content or b"{}")
            item = self.add(body["content"], **{k: v for k, v in body.items() if k != "content"})
            return httpx.Response(200, json=item)
        task_id = rest[0]
        item = self.items.get(task_id)
        if item is None or item["checked"]:
            return self._error(404, "NOT_FOUND")
        if len(rest) == 1 and request.method == "GET":
            return httpx.Response(200, json=item)
        if len(rest) == 2 and rest[1] == "close" and request.method == "POST":
            item["checked"] = True
            return httpx.Response(204)
        if len(rest) == 1 and request.method == "DELETE":
            del self.items[task_id]
            return httpx.Response(204)
        return self._error(400, "INVALID_ARGUMENT_VALUE")

    def _list(self, request: httpx.Request) -> httpx.Response:
        limit = int(request.url.params.get("limit", "50"))
        if limit > self.page_size_cap or limit < 1:
            return self._error(400, "INVALID_ARGUMENT_VALUE")
        active = [i for i in self.items.values() if not i["checked"]]
        cursor = request.url.params.get("cursor")
        start = 0
        if cursor is not None:
            try:
                start = ID_LETTERS.index(cursor.split(".")[0][-1]) + 1
            except ValueError:
                return self._error(400, "INVALID_ARGUMENT_VALUE")
            start *= limit
        page = active[start : start + limit]
        more = start + limit < len(active)
        nxt = f"page{ID_LETTERS[start // limit]}.sig" if more else None
        return httpx.Response(200, json={"results": page, "next_cursor": nxt})
