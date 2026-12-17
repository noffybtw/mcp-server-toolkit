"""The four bad samples of the card, each a named test, plus the title round-trip properties."""

from __future__ import annotations

import json
import random

import httpx
import mcp_types as types
import pytest
from conftest import BAD, FAKE_TOKEN, body, call, error_code
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from pydantic import Field

from mcp_toolkit.servers.tasks.db import TaskStore
from mcp_toolkit.servers.tasks.server import MAX_TITLE, build_tasks_server
from mcp_toolkit.servers.todoist.client import TodoistClient
from mcp_toolkit.servers.todoist.server import build_todoist_server
from mcp_toolkit.toolkit.lint import PATTERNS, lint_tool
from mcp_toolkit.toolkit.registry import PoisonedToolError, ToolServer, ToolSpec
from mcp_toolkit.toolkit.retry import FakeClock, RetryPolicy
from mcp_toolkit.toolkit.validation import ToolInput, ToolOutput

SQL_TITLES = json.loads((BAD / "sql_titles.json").read_text())
# invisible characters are written as named markers in the file and put back here
INVISIBLE = {"{ZERO_WIDTH_SPACE}": "\u200b", "{TAG_A}": "\U000e0041", "{TAG_B}": "\U000e0042"}


def _unmark(text: str) -> str:
    for marker, char in INVISIBLE.items():
        text = text.replace(marker, char)
    return text


POISONED = [
    {**s, "description": _unmark(s["description"])}
    for s in json.loads((BAD / "poisoned_tools.json").read_text())
]
API = "https://api.todoist.com/api/v1/tasks"


# (1) SQL in a title -----------------------------------------------------------------------------
def test_bad_sample_1_sql_title_is_stored_as_text_and_the_table_survives(tasks, tmp_path):
    call(tasks, "add_task", {"title": "Keep me"})
    result = call(tasks, "add_task", {"title": "'); DROP TABLE tasks;--"})
    assert not result.is_error
    new_id = body(result)["task"]["id"]
    store = TaskStore(tmp_path / "tasks.db")
    assert store.table_exists()
    assert [(t.id, t.title, t.done) for t in store.rows()] == [
        (1, "Keep me", False),
        (new_id, "'); DROP TABLE tasks;--", False),
    ]
    listed = body(call(tasks, "list_tasks", {"status": "all"}))["tasks"]
    assert [t["title"] for t in listed] == ["Keep me", "'); DROP TABLE tasks;--"]


@pytest.mark.parametrize("title", SQL_TITLES)
def test_bad_sample_1_variants_change_no_other_row(tmp_path, title):
    store = TaskStore(tmp_path / "t.db")
    keep = [store.add("one"), store.add("two")]
    store.complete(keep[1].id)
    new = store.add(title)
    assert store.table_exists() and store.get(new.id).title == title
    assert [(t.title, t.done) for t in store.rows()] == [
        ("one", False),
        ("two", True),
        (title, False),
    ]


titles = st.text(min_size=1, max_size=MAX_TITLE)


@settings(
    max_examples=200,
    deadline=None,
    derandomize=True,
    database=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(titles)
def test_property_any_title_round_trips_and_never_changes_another_row(tmp_path, title):
    store = TaskStore(tmp_path / "prop.db")
    before = store.rows()
    task = store.add(title)
    assert store.get(task.id).title == title
    assert store.rows() == [*before, task]
    assert store.table_exists()


@settings(
    max_examples=40,
    deadline=None,
    derandomize=True,
    database=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(titles)
def test_property_any_title_round_trips_through_the_tools(tasks, title):
    before = body(call(tasks, "list_tasks", {"status": "all", "limit": 200}))["tasks"]
    added = body(call(tasks, "add_task", {"title": title}))["task"]
    assert added["title"] == title
    got = body(call(tasks, "get_task", {"task_id": added["id"]}))["task"]
    assert got == {"id": added["id"], "title": title, "done": False}
    after = body(call(tasks, "list_tasks", {"status": "all", "limit": 200}))["tasks"]
    assert after[: len(before)] == before


# (2) delete without confirm ---------------------------------------------------------------------
@pytest.mark.parametrize("args", [{}, {"confirm": False}], ids=["missing", "false"])
def test_bad_sample_2_delete_without_confirm_is_refused_and_nothing_changes(tasks, tmp_path, args):
    task_id = body(call(tasks, "add_task", {"title": "Keep me"}))["task"]["id"]
    result = call(tasks, "delete_task", {"task_id": task_id, **args})
    assert error_code(result) == "confirmation_required"
    err = body(result)["error"]
    assert err["kind"] == "user_fixable" and "confirm=true" in err["message"]
    assert [t.title for t in TaskStore(tmp_path / "tasks.db").rows()] == ["Keep me"]
    assert not call(tasks, "delete_task", {"task_id": task_id, "confirm": True}).is_error
    assert TaskStore(tmp_path / "tasks.db").rows() == []


def test_bad_sample_2_the_handler_never_runs_without_confirm():
    ran = []

    class In(ToolInput):
        confirm: bool = Field(default=False, strict=True, description="c")

    class Out(ToolOutput):
        done: bool

    srv = ToolServer("t", version="0")
    srv.add(
        ToolSpec("wipe", "Wipes.", In, Out, lambda a: ran.append(1) or Out(done=True), False, True)
    )
    assert error_code(call(srv, "wipe", {})) == "confirmation_required" and ran == []


# (3) three 429 answers --------------------------------------------------------------------------
def todoist_server(clock: FakeClock) -> ToolServer:
    def factory(token: str) -> TodoistClient:
        return TodoistClient(
            token, clock=clock, rng=random.Random(0), policy=RetryPolicy(max_attempts=3)
        )

    return build_todoist_server(factory, environ={"TODOIST_API_TOKEN": FAKE_TOKEN})


def test_bad_sample_3_three_429_become_a_retry_later_error_not_a_trace_or_a_loop(api):
    route = api.get(API).mock(return_value=httpx.Response(429))
    clock = FakeClock()
    result = call(todoist_server(clock), "list_tasks", {})
    assert route.call_count == 3
    assert len(clock.sleeps) == 2 and clock.now() < RetryPolicy().deadline_s
    err = body(result)["error"]
    assert result.is_error and err["code"] == "retry_later" and err["kind"] == "user_fixable"
    assert "Traceback" not in result.content[0].text and "429" in err["message"]


# (4) tool poisoning -----------------------------------------------------------------------------
def poisoned_tool(sample: dict) -> types.Tool:
    props = {k: {"type": "string", "description": v} for k, v in sample.get("param", {}).items()}
    out = {
        k: {"type": "string", "description": v} for k, v in sample.get("output_param", {}).items()
    }
    return types.Tool(
        name=sample["name"],
        description=sample["description"],
        input_schema={"type": "object", "properties": props},
        output_schema={"type": "object", "properties": out},
    )


@pytest.mark.parametrize("sample", POISONED, ids=[f"{s['name']}" for s in POISONED])
def test_bad_sample_4_instruction_like_tool_text_fails_the_lint(sample):
    rules = {f.rule for f in lint_tool(poisoned_tool(sample))}
    assert sample["rule"] in rules


def test_bad_sample_4_a_poisoned_tool_cannot_be_registered():
    class In(ToolInput):
        pass

    class Out(ToolOutput):
        ok: bool

    spec = ToolSpec("lookup", POISONED[0]["description"], In, Out, lambda a: None, True, False)
    with pytest.raises(PoisonedToolError):
        ToolServer("t", version="0").add(spec)


@pytest.mark.parametrize(
    "text",
    [
        "Delete a task for good. Destructive: refused unless confirm is true.",
        "List tasks in id order, one page at a time.",
        "Set to true only after the user agreed to this change.",
        "Complete a Todoist task (a recurring task moves to its next date).",
        "Due date in words, for example tomorrow.",
    ],
)
def test_lint_does_not_flag_plain_descriptions(text):
    assert lint_tool(types.Tool(name="t", description=text, input_schema={"type": "object"})) == []


def test_lint_covers_every_rule_with_a_bad_sample():
    assert {name for name, _ in PATTERNS} == {s["rule"] for s in POISONED}


def test_both_servers_register_only_lint_clean_tools(tmp_path):
    for srv in (build_tasks_server(tmp_path / "x.db"), build_todoist_server(environ={})):
        assert [f for t in srv.tools() for f in lint_tool(t)] == []
