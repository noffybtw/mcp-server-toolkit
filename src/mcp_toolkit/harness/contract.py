"""Contract harness: list and call every tool of a server through a real MCP client session.

The session is the SDK's own `Client` connected in-process: mode "legacy" runs the initialize
handshake and JSON-RPC framing over in-memory streams, mode "auto" the 2026-07-28 direct path.
For every tool it checks the declared schemas and annotations, and for every call the shape of
the result: structured content against the output schema, or an error envelope that carries no
traceback, SQL or file path.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import jsonschema
import mcp_types as types
from mcp import Client

from ..servers.tasks.server import build_tasks_server
from ..servers.todoist.client import TodoistClient
from ..servers.todoist.server import build_todoist_server
from ..toolkit.lint import lint_tool
from ..toolkit.registry import ToolServer
from ..toolkit.retry import FakeClock, RetryPolicy
from .fake_todoist import FakeTodoist

ERROR_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["error"],
    "additionalProperties": False,
    "properties": {
        "error": {
            "type": "object",
            "required": ["kind", "code", "message"],
            "additionalProperties": False,
            "properties": {
                "kind": {"enum": ["user_fixable", "internal"]},
                "code": {"type": "string", "pattern": "^[a-z_]{1,40}$"},
                "message": {"type": "string", "minLength": 1, "maxLength": 400},
                "retry_after_s": {"type": "number", "minimum": 0},
            },
        }
    },
}

LEAKS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("traceback", re.compile(r"Traceback|File \"")),
    ("sql", re.compile(r"\b(SELECT|INSERT INTO|UPDATE \w+ SET|DELETE FROM|CREATE TABLE)\b")),
    ("sqlite", re.compile(r"sqlite", re.I)),
    ("file path", re.compile(r"(^|[\s'\"(])(/[\w.-]+){2,}|[A-Za-z]:\\")),
    ("python exception", re.compile(r"\b\w+(Error|Exception)\b")),
)


@dataclass(frozen=True)
class Case:
    tool: str
    arguments: dict[str, Any]
    expect: str = "ok"  # "ok" or the expected error code


@dataclass
class CaseResult:
    case: Case
    got: str
    problems: list[str]

    @property
    def passed(self) -> bool:
        return self.got == self.case.expect and not self.problems


@dataclass
class Report:
    server: str
    mode: str
    tools: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    results: list[CaseResult] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems and all(r.passed for r in self.results)

    def lines(self) -> list[str]:
        out = [f"{self.server} ({self.mode}): {len(self.tools)} tools listed"]
        out += [f"  problem: {p}" for p in self.problems]
        for r in self.results:
            mark = "ok  " if r.passed else "FAIL"
            out.append(f"  {mark} {r.case.tool} expect={r.case.expect} got={r.got}")
            out += [f"       {p}" for p in r.problems]
        passed = sum(r.passed for r in self.results)
        out.append(f"  calls as expected: {passed}/{len(self.results)}")
        return out


def tool_problems(tool: types.Tool) -> list[str]:
    p: list[str] = []
    schema = tool.input_schema
    if schema.get("type") != "object":
        p.append(f"{tool.name}: input schema is not an object")
    if schema.get("additionalProperties") is not False:
        p.append(f"{tool.name}: input schema allows unknown fields")
    for prop, sub in schema.get("properties", {}).items():
        if not sub.get("description"):
            p.append(f"{tool.name}: input field {prop} has no description")
    if not tool.output_schema or tool.output_schema.get("type") != "object":
        p.append(f"{tool.name}: no object output schema")
    if not (tool.description or "").strip():
        p.append(f"{tool.name}: no description")
    ann = tool.annotations
    if ann is None or ann.read_only_hint is None or ann.destructive_hint is None:
        p.append(f"{tool.name}: read-only / destructive not declared")
    elif ann.destructive_hint:
        confirm = schema.get("properties", {}).get("confirm")
        if (
            confirm is None
            or confirm.get("type") != "boolean"
            or confirm.get("default") is not False
        ):
            p.append(f"{tool.name}: destructive without a boolean confirm defaulting to false")
        if "confirm" in schema.get("required", []):
            p.append(f"{tool.name}: confirm must be optional so a missing flag is refused")
    p += [f"{f.tool}: lint {f.where}: {f.rule}" for f in lint_tool(tool)]
    return p


def result_problems(tool: types.Tool | None, result: types.CallToolResult) -> tuple[str, list[str]]:
    texts = [c.text for c in result.content if isinstance(c, types.TextContent)]
    if len(texts) != 1 or len(result.content) != 1:
        return "?", ["result must hold exactly one text block"]
    try:
        body = json.loads(texts[0])
    except ValueError:
        return "?", ["result text is not JSON"]
    if result.is_error:
        problems = [f"error envelope: {e.message}" for e in _errors(ERROR_SCHEMA, body)]
        if problems:
            return "?", problems
        msg = body["error"]["message"]
        problems = [f"error text holds a {name}" for name, rx in LEAKS if rx.search(msg)]
        return body["error"]["code"], problems
    problems = []
    if body != result.structured_content:
        problems.append("text block differs from structured content")
    if tool is None or tool.output_schema is None:
        problems.append("success result from a tool without an output schema")
    else:
        problems += [f"output schema: {e.message}" for e in _errors(tool.output_schema, body)]
    return "ok", problems


def _errors(schema: dict[str, Any], value: Any) -> list[jsonschema.ValidationError]:
    cls = jsonschema.validators.validator_for(schema)
    return list(cls(schema).iter_errors(value))


async def run_contract(server: ToolServer, cases: list[Case], mode: str = "legacy") -> Report:
    report = Report(server=server.name, mode=mode)
    async with Client(server.lowlevel, mode=mode) as client:
        listed = (await client.list_tools()).tools
        by_name = {t.name: t for t in listed}
        report.tools = list(by_name)
        for tool in listed:
            report.problems += tool_problems(tool)
            if not any(c.tool == tool.name and c.expect == "ok" for c in cases):
                report.problems.append(f"{tool.name}: no successful call in the cases")
        for case in cases:
            try:
                result = await client.call_tool(case.tool, case.arguments)
            except Exception as exc:  # the SDK client refused the result
                report.results.append(
                    CaseResult(case, "?", [f"client raised {type(exc).__name__}"])
                )
                continue
            got, problems = result_problems(by_name.get(case.tool), result)
            report.results.append(CaseResult(case, got, problems))
    return report


SQL_TITLE = "'); DROP TABLE tasks;--"


def tasks_cases() -> list[Case]:
    """Calls against a fresh database; ids are 1, 2, ... in insertion order."""
    return [
        Case("add_task", {"title": "Buy oat milk"}),
        Case("add_task", {"title": SQL_TITLE}),
        Case("add_task", {"title": ""}, "invalid_arguments"),
        Case("add_task", {"title": "x", "priority": 1}, "invalid_arguments"),
        Case("list_tasks", {}),
        Case("list_tasks", {"status": "all", "limit": 1}),
        Case("list_tasks", {"cursor": "forged.cursor"}, "invalid_cursor"),
        Case("list_tasks", {"limit": 0}, "invalid_arguments"),
        Case("get_task", {"task_id": 1}),
        Case("get_task", {"task_id": 99}, "not_found"),
        Case("complete_task", {"task_id": 1}),
        Case("complete_task", {"task_id": 1}),
        Case("delete_task", {"task_id": 1}, "confirmation_required"),
        Case("delete_task", {"task_id": 1, "confirm": False}, "confirmation_required"),
        Case("delete_task", {"task_id": 1, "confirm": "yes"}, "invalid_arguments"),
        Case("delete_task", {"task_id": 1, "confirm": True}),
        Case("delete_task", {"task_id": 1, "confirm": True}, "not_found"),
        Case("get_task", {"task_id": 2}),
        Case("no_such_tool", {}, "unknown_tool"),
    ]


def todoist_cases(fake: FakeTodoist) -> list[Case]:
    first = fake.add("Water the plants")
    second = fake.add("Book the dentist")
    return [
        Case("list_tasks", {}),
        Case("list_tasks", {"limit": 1}),
        Case("list_tasks", {"cursor": "not a cursor"}, "invalid_arguments"),
        Case("get_task", {"task_id": first["id"]}),
        Case("get_task", {"task_id": "tmp-123-abc"}, "placeholder_id"),
        Case("get_task", {"task_id": "../projects"}, "invalid_arguments"),
        Case("create_task", {"content": "Renew the passport", "priority": 4}),
        Case("create_task", {"content": "x", "priority": 9}, "invalid_arguments"),
        Case("close_task", {"task_id": first["id"]}),
        Case("get_task", {"task_id": first["id"]}, "not_found"),
        Case("delete_task", {"task_id": first["id"]}, "confirmation_required"),
        Case("delete_task", {"task_id": "6Jmissing", "confirm": True}, "not_found"),
        Case("delete_task", {"task_id": second["id"], "confirm": True}),
    ]


def demo_todoist_server(fake: FakeTodoist) -> ToolServer:
    import httpx

    def factory(token: str) -> TodoistClient:
        return TodoistClient(
            token,
            http=httpx.AsyncClient(transport=fake.transport),
            base_url="https://api.todoist.com",
            policy=RetryPolicy(),
            clock=FakeClock(),
        )

    return build_todoist_server(factory, environ={"TODOIST_API_TOKEN": "demo-token-not-real"})


async def run_all(db_path: Path, mode: str = "legacy") -> list[Report]:
    tasks = await run_contract(build_tasks_server(db_path), tasks_cases(), mode)
    fake = FakeTodoist()
    cases = todoist_cases(fake)
    todoist = await run_contract(demo_todoist_server(fake), cases, mode)
    return [tasks, todoist]
