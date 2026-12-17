from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import anyio
import mcp_types as types
import pytest
import respx

from mcp_toolkit.servers.tasks.server import build_tasks_server
from mcp_toolkit.toolkit.registry import ToolServer

ROOT = Path(__file__).resolve().parent.parent
BAD = Path(__file__).parent / "bad_samples"
TODOIST = Path(__file__).parent / "fixtures" / "todoist"
FAKE_TOKEN = "fake-todoist-token-7f3a9c2e5b"


def load(name: str) -> Any:
    return json.loads((TODOIST / name).read_text())


def call(server: ToolServer, name: str, arguments: dict[str, Any] | None = None):
    """One tool call through the server's own dispatch (no session); returns the result."""
    return anyio.run(server.call, name, arguments)


def body(result: types.CallToolResult) -> dict[str, Any]:
    assert len(result.content) == 1
    return json.loads(result.content[0].text)


def error_code(result: types.CallToolResult) -> str:
    assert result.is_error, result
    return body(result)["error"]["code"]


@pytest.fixture
def tasks(tmp_path: Path) -> ToolServer:
    return build_tasks_server(tmp_path / "tasks.db", audit_path=tmp_path / "audit.jsonl")


@pytest.fixture
def api():
    """A fresh respx router per test, so no route leaks into another test."""
    with respx.mock(assert_all_called=False) as router:
        yield router
