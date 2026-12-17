"""Todoist API v1 client for the task endpoints, built from the public API reference.

Endpoints: GET /api/v1/tasks (cursor pagination), GET /api/v1/tasks/{id}, POST /api/v1/tasks,
POST /api/v1/tasks/{id}/close, DELETE /api/v1/tasks/{id}. Auth: `Authorization: Bearer <token>`.
GET is retried on 429, 5xx, timeouts and connection errors within the retry policy. POST and
DELETE are retried only on 429 and on errors before the request was sent (connect errors and
connect timeouts): after a read timeout or a 5xx the call may have been applied, and sending it
again could create a second task or close a recurring task twice. Error texts are built from status
codes only; an upstream body is never copied into them.
"""

from __future__ import annotations

import random
import re
from typing import Any

import anyio
import httpx
from pydantic import BaseModel, ConfigDict, ValidationError

from ...toolkit.errors import UpstreamError, UserError
from ...toolkit.pagination import Page, walk_pages
from ...toolkit.retry import (
    Clock,
    Retryable,
    RetryPolicy,
    SystemClock,
    call_with_retry,
    parse_retry_after,
)

BASE_URL = "https://api.todoist.com"
TIMEOUT_S = 15.0
TASK_ID = re.compile(r"^[0-9A-Za-z_-]{1,64}$")
ERROR_TAG = re.compile(r"^[A-Z_]{1,40}$")


class TodoistTask(BaseModel):
    """The fields of the documented task object (ItemSyncView) that the tools use."""

    model_config = ConfigDict(extra="ignore")

    id: str
    content: str
    description: str = ""
    checked: bool = False
    priority: int = 1
    project_id: str | None = None
    due: dict[str, Any] | None = None


class TodoistPage(BaseModel):
    model_config = ConfigDict(extra="ignore")

    results: list[TodoistTask]
    next_cursor: str | None


def check_task_id(task_id: str) -> str:
    if task_id.startswith("tmp-"):
        raise UserError(
            "placeholder_id",
            "That id is a client-side placeholder (tmp- prefix) that has not synced yet; "
            "use the id Todoist assigned.",
        )
    if not TASK_ID.fullmatch(task_id):
        raise UserError("invalid_arguments", "Invalid arguments: task_id: not a Todoist task id")
    return task_id


def outcome_unknown(reason: str) -> UserError:
    return UserError(
        "outcome_unknown",
        f"Todoist did not confirm the change ({reason}); it may have been applied. Check the task "
        "list (list_tasks or get_task) before calling again.",
    )


class TodoistClient:
    def __init__(
        self,
        token: str,
        *,
        http: httpx.AsyncClient | None = None,
        base_url: str = BASE_URL,
        policy: RetryPolicy | None = None,
        clock: Clock | None = None,
        rng: random.Random | None = None,
    ) -> None:
        if not token:
            raise ValueError("token is empty")
        self._token = token
        self._http = http or httpx.AsyncClient()
        self._base = base_url.rstrip("/")
        self.policy = policy or RetryPolicy()
        self.clock = clock or SystemClock()
        self.rng = rng or random.Random()

    async def _send(self, method: str, path: str, **kw: Any) -> httpx.Response:
        retry_all = method == "GET"  # a write is sent again only when it cannot have been applied

        async def once(budget_s: float) -> httpx.Response:
            timeout = max(min(TIMEOUT_S, budget_s), 0.001)
            try:
                with anyio.fail_after(timeout):
                    resp = await self._http.request(
                        method,
                        self._base + path,
                        headers={"Authorization": f"Bearer {self._token}"},
                        timeout=timeout,
                        **kw,
                    )
            except (httpx.ConnectError, httpx.ConnectTimeout):
                raise Retryable("connection failed") from None
            except (httpx.TimeoutException, TimeoutError):
                if not retry_all:
                    raise outcome_unknown("timed out") from None
                raise Retryable("timed out") from None
            except httpx.TransportError:
                if not retry_all:
                    raise outcome_unknown("the connection broke") from None
                raise Retryable("the connection broke") from None
            status = resp.status_code
            if status == 429 or status >= 500:
                reason = "rate limited, HTTP 429" if status == 429 else f"HTTP {status}"
                if status != 429 and not retry_all:
                    raise outcome_unknown(reason)
                raise Retryable(reason, parse_retry_after(resp.headers.get("Retry-After")))
            return resp

        resp = await call_with_retry(
            once, policy=self.policy, clock=self.clock, rng=self.rng, what="Todoist"
        )
        self._check_status(resp)
        return resp

    @staticmethod
    def _check_status(resp: httpx.Response) -> None:
        status = resp.status_code
        if 200 <= status < 300:
            return
        tag = ""
        try:
            body = resp.json()
            value = body.get("error_tag") if isinstance(body, dict) else None
            if isinstance(value, str) and ERROR_TAG.fullmatch(value):
                tag = f", {value}"
        except ValueError:
            pass
        if status == 401:
            raise UserError(
                "unauthorized",
                f"Todoist did not accept the API token (HTTP 401{tag}). Set TODOIST_API_TOKEN to a "
                "valid token and restart the server.",
            )
        if status == 403:
            raise UserError("forbidden", f"Todoist refused access to this task (HTTP 403{tag}).")
        if status == 404:
            raise UserError(
                "not_found", f"Todoist has no active task with that id (HTTP 404{tag})."
            )
        raise UserError("upstream_rejected", f"Todoist rejected the request (HTTP {status}{tag}).")

    @staticmethod
    def _parse(resp: httpx.Response, model: type[BaseModel]) -> Any:
        try:
            return model.model_validate(resp.json())
        except (ValueError, ValidationError):
            raise UpstreamError(
                "upstream_bad_response", "Todoist sent a response this server could not read."
            ) from None

    async def list_tasks(self, *, cursor: str | None = None, limit: int = 50) -> TodoistPage:
        params: dict[str, Any] = {"limit": limit}
        if cursor is not None:
            params["cursor"] = cursor
        return self._parse(await self._send("GET", "/api/v1/tasks", params=params), TodoistPage)

    async def list_all(self, *, limit: int = 200, max_pages: int = 10) -> list[TodoistTask]:
        async def fetch(cursor: str | None) -> Page:
            page = await self.list_tasks(cursor=cursor, limit=limit)
            return Page(items=list(page.results), next_cursor=page.next_cursor)

        return await walk_pages(fetch, max_pages=max_pages)

    async def get_task(self, task_id: str) -> TodoistTask:
        path = f"/api/v1/tasks/{check_task_id(task_id)}"
        return self._parse(await self._send("GET", path), TodoistTask)

    async def create_task(
        self,
        content: str,
        *,
        description: str | None = None,
        priority: int | None = None,
        due_string: str | None = None,
    ) -> TodoistTask:
        body: dict[str, Any] = {"content": content}
        for name, value in (
            ("description", description),
            ("priority", priority),
            ("due_string", due_string),
        ):
            if value is not None:
                body[name] = value
        return self._parse(await self._send("POST", "/api/v1/tasks", json=body), TodoistTask)

    async def close_task(self, task_id: str) -> None:
        await self._send("POST", f"/api/v1/tasks/{check_task_id(task_id)}/close")

    async def delete_task(self, task_id: str) -> None:
        await self._send("DELETE", f"/api/v1/tasks/{check_task_id(task_id)}")
