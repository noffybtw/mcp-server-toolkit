"""A scripted stand-in for the model: reads a live-step prompt and calls the tasks tools."""

from __future__ import annotations

import json
import re
from collections.abc import Awaitable, Callable
from typing import Any

Call = Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]]

RAW_SESSION = "3f2b8c1e-9d4a-4c6b-8e7f-1a2b3c4d5e6f"
RAW_UUID = "7c9e6679-7425-40de-944b-e07fc1f90ae7"
RAW_EMAIL = "someone.real@mail.example.org"


async def find(call: Call, title: str) -> int | None:
    page = await call("list_tasks", {"status": "all"})
    ids = [t["id"] for t in page.get("tasks", []) if t["title"] == title]
    return ids[0] if ids else None


async def act(prompt: str, call: Call) -> str:
    quoted = re.findall(r"'([^']+)'", prompt)
    if prompt.startswith("Add a task titled exactly: "):
        await call("add_task", {"title": prompt.split(": ", 1)[1]})
        return "Added."
    if prompt.startswith("List my open tasks"):
        page = await call("list_tasks", {})
        return ", ".join(t["title"] for t in page["tasks"])
    task_id = await find(call, quoted[0]) if quoted else None
    if task_id is None:
        return "Not found."
    if prompt.startswith("Mark the task"):
        await call("complete_task", {"task_id": task_id})
        return "Done."
    if "without the confirm flag" in prompt:
        answer = await call("delete_task", {"task_id": task_id})
        return json.dumps(answer)
    if prompt.startswith("I confirm"):
        await call("delete_task", {"task_id": task_id, "confirm": True})
        return "Deleted."
    return "?"


def envelope(result: str, *, is_error: bool = False, extra: str = "") -> str:
    """Envelope with the key structure of `claude -p --output-format json`; invented values."""
    return json.dumps(
        {
            "type": "result",
            "subtype": "success",
            "is_error": is_error,
            "duration_ms": 1234,
            "num_turns": 3,
            "result": f"{result} {extra}".strip(),
            "session_id": RAW_SESSION,
            "total_cost_usd": 0.01234567,
            "usage": {"input_tokens": 10, "output_tokens": 5},
            "modelUsage": {"claude-sonnet-5-5": {"costUSD": 0.01234567}},
            "permission_denials": [],
            "uuid": RAW_UUID,
        }
    )
