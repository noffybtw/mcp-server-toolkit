"""Every tool of both servers listed and called through the SDK's in-memory client session."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import anyio
import mcp_types as types
import pytest
from conftest import ROOT
from mcp import Client, StdioServerParameters
from pydantic import Field

from mcp_toolkit.cli import main
from mcp_toolkit.harness.contract import (
    Case,
    result_problems,
    run_all,
    run_contract,
    tool_problems,
)
from mcp_toolkit.servers.tasks.db import TaskStore
from mcp_toolkit.servers.tasks.server import build_tasks_server
from mcp_toolkit.toolkit.registry import ToolServer, ToolSpec
from mcp_toolkit.toolkit.validation import ToolInput, ToolOutput
from mcp_toolkit.tools_doc import render

TASK_TOOLS = ["add_task", "list_tasks", "get_task", "complete_task", "delete_task"]
TODOIST_TOOLS = ["list_tasks", "get_task", "create_task", "close_task", "delete_task"]


@pytest.mark.parametrize("mode", ["legacy", "auto"])
def test_both_servers_pass_the_contract_in_both_session_modes(tmp_path, mode):
    tasks, todoist = anyio.run(run_all, tmp_path / "c.db", mode)
    assert tasks.tools == TASK_TOOLS and todoist.tools == TODOIST_TOOLS
    for report in (tasks, todoist):
        assert report.ok, "\n".join(report.lines())
        called = {r.case.tool for r in report.results}
        assert set(report.tools) <= called


def test_session_round_trips_an_unusual_title_exactly(tmp_path):
    title = "'); DROP TABLE tasks;-- é中\U0001f600 \t\n end"
    srv = build_tasks_server(tmp_path / "t.db")

    async def go():
        async with Client(srv.lowlevel, mode="legacy") as client:
            added = await client.call_tool("add_task", {"title": title})
            got = await client.call_tool(
                "get_task", {"task_id": added.structured_content["task"]["id"]}
            )
            return got.structured_content["task"]["title"]

    assert anyio.run(go) == title
    assert TaskStore(tmp_path / "t.db").table_exists()


class In(ToolInput):
    x: int = Field(default=1, description="x")


class Out(ToolOutput):
    n: int


def test_harness_flags_a_tool_without_a_successful_case(tmp_path):
    srv = ToolServer("s", version="0")
    srv.add(ToolSpec("one", "One.", In, Out, lambda a: Out(n=1), True, False))
    report = anyio.run(run_contract, srv, [Case("one", {"x": 0}, "invalid_arguments")])
    assert not report.ok and any("no successful call" in p for p in report.problems)


def test_harness_flags_results_that_break_the_contract():
    tool = types.Tool(
        name="t",
        input_schema={"type": "object"},
        output_schema={
            "type": "object",
            "properties": {"n": {"type": "integer"}},
            "required": ["n"],
        },
    )
    leak = json.dumps(
        {"error": {"kind": "internal", "code": "x", "message": 'Traceback: File "/a/b.py"'}}
    )
    cases = {
        "error text with a traceback and a path": types.CallToolResult(
            content=[types.TextContent(type="text", text=leak)], is_error=True
        ),
        "structured content off the schema": types.CallToolResult(
            content=[types.TextContent(type="text", text='{"n": "one"}')],
            structured_content={"n": "one"},
        ),
        "text differs from structured content": types.CallToolResult(
            content=[types.TextContent(type="text", text='{"n": 2}')], structured_content={"n": 1}
        ),
        "not json": types.CallToolResult(content=[types.TextContent(type="text", text="oops")]),
    }
    for name, result in cases.items():
        assert result_problems(tool, result)[1], name


@pytest.mark.parametrize(
    ("rule", "message"),
    [
        ("traceback", "Traceback (most recent call last) in the handler"),
        ("sql", "the query SELECT id FROM tasks did not run"),
        ("sqlite", "SQLite could not open the database"),
        ("file path", "could not open /srv/app/tasks.db"),
        ("python exception", "a KeyError was raised"),
    ],
)
def test_harness_flags_each_leak_rule_in_an_error_text(rule, message):
    error = {"error": {"kind": "internal", "code": "x", "message": message}}
    result = types.CallToolResult(
        content=[types.TextContent(type="text", text=json.dumps(error))], is_error=True
    )
    assert f"error text holds a {rule}" in result_problems(None, result)[1]


def test_harness_fails_a_call_with_the_wrong_outcome():
    srv = ToolServer("s", version="0")
    srv.add(ToolSpec("one", "One.", In, Out, lambda a: Out(n=1), True, False))
    cases = [Case("one", {}), Case("one", {"x": 2}, "not_found")]
    report = anyio.run(run_contract, srv, cases)
    assert [r.passed for r in report.results] == [True, False] and not report.ok
    assert "calls as expected: 1/2" in report.lines()[-1]


def test_harness_flags_undeclared_and_unsafe_tool_schemas():
    bare = types.Tool(name="t", description="T.", input_schema={"type": "object"})
    problems = tool_problems(bare)
    assert any("unknown fields" in p for p in problems)
    assert any("output schema" in p for p in problems)
    assert any("not declared" in p for p in problems)
    destructive = types.Tool(
        name="d",
        description="D.",
        input_schema={"type": "object", "additionalProperties": False, "properties": {}},
        output_schema={"type": "object"},
        annotations=types.ToolAnnotations(read_only_hint=False, destructive_hint=True),
    )
    assert any("confirm" in p for p in tool_problems(destructive))


def test_tasks_server_over_real_stdio_as_in_the_example_config(tmp_path):
    db = tmp_path / "stdio.db"
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "mcp_toolkit", "tasks-server", "--db", str(db)],
        env={"PYTHONPATH": str(ROOT / "src")},
    )

    async def go():
        with anyio.fail_after(60):
            async with Client(params, mode="legacy") as client:
                names = [t.name for t in (await client.list_tools()).tools]
                added = await client.call_tool("add_task", {"title": "over stdio"})
                refused = await client.call_tool("delete_task", {"task_id": 1})
                return names, added, refused

    names, added, refused = anyio.run(go)
    assert names == TASK_TOOLS and not added.is_error and refused.is_error
    assert [t.title for t in TaskStore(db).rows()] == ["over stdio"]


def test_example_mcp_config_names_both_servers_with_real_cli_commands():
    config = json.loads((ROOT / "examples" / ".mcp.json").read_text())
    servers = config["mcpServers"]
    assert sorted(servers) == ["tasks", "todoist"]
    assert servers["tasks"]["args"][:3] == ["-m", "mcp_toolkit", "tasks-server"]
    assert servers["todoist"]["args"] == ["-m", "mcp_toolkit", "todoist-server"]
    assert servers["todoist"]["env"] == {"TODOIST_API_TOKEN": "${TODOIST_API_TOKEN}"}


def test_tools_md_is_generated_from_the_schemas_and_up_to_date():
    assert (ROOT / "docs" / "TOOLS.md").read_text() == render()
    for name in TASK_TOOLS + TODOIST_TOOLS:
        assert f"### `{name}`" in render()


def test_demo_runs_offline_and_says_where_the_output_went(tmp_path, capsys):
    assert main(["demo", "--out", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "contract: OK" in out and "calls as expected: 19/19" in out and "13/13" in out
    assert len(list(tmp_path.glob("*-demo/contract.txt"))) == 1


def test_tools_doc_check_reports_a_stale_file(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "TOOLS.md").write_text("old\n")
    assert main(["tools-doc", "--check"]) == 1
    assert main(["tools-doc", "--write"]) == 0
    assert main(["tools-doc", "--check"]) == 0
    assert Path("docs/TOOLS.md").read_text() == render()
