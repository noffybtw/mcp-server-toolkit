"""Todoist client and server against mocked HTTP (respx), with docs-based fixtures."""

from __future__ import annotations

import json
import logging
import random

import anyio
import httpx
import pytest
from conftest import FAKE_TOKEN, TODOIST, body, call, error_code, load

from mcp_toolkit.servers.todoist.client import TodoistClient
from mcp_toolkit.servers.todoist.server import build_todoist_server
from mcp_toolkit.toolkit.retry import FakeClock, RetryPolicy

API = "https://api.todoist.com/api/v1/tasks"
TASK = load("task.json")
TASK_URL = f"{API}/{TASK['id']}"


def client(clock: FakeClock | None = None, attempts: int = 3) -> TodoistClient:
    return TodoistClient(
        FAKE_TOKEN,
        clock=clock or FakeClock(),
        rng=random.Random(0),
        policy=RetryPolicy(max_attempts=attempts),
    )


def server(clock: FakeClock | None = None, token: str = FAKE_TOKEN):
    return build_todoist_server(
        lambda t: TodoistClient(t, clock=clock or FakeClock(), rng=random.Random(0)),
        environ={"TODOIST_API_TOKEN": token},
    )


def run(coro_fn, *args, **kw):
    return anyio.run(lambda: coro_fn(*args, **kw))


def test_list_sends_the_bearer_token_and_parses_a_page(api):
    route = api.get(API).mock(return_value=httpx.Response(200, json=load("tasks-page-1.json")))
    page = run(client().list_tasks, limit=2)
    req = route.calls.last.request
    assert req.headers["Authorization"] == f"Bearer {FAKE_TOKEN}"
    assert req.url.params["limit"] == "2" and "cursor" not in req.url.params
    assert [t.content for t in page.results] == ["Water the plants", "Book the dentist"]
    assert page.next_cursor == "cPageTwoAbc.sigXyz"


def test_list_all_follows_next_cursor_to_the_last_page(api):
    page1, page2 = load("tasks-page-1.json"), load("tasks-page-2.json")
    route = api.get(API).mock(
        side_effect=lambda req: httpx.Response(
            200, json=page2 if "cursor" in req.url.params else page1
        )
    )
    tasks = run(client().list_all)
    assert [t.content for t in tasks] == [
        "Water the plants",
        "Book the dentist",
        "Renew the passport",
    ]
    assert route.calls[1].request.url.params["cursor"] == page1["next_cursor"]


def test_get_create_close_delete_use_the_documented_endpoints(api):
    api.get(TASK_URL).mock(return_value=httpx.Response(200, json=TASK))
    create = api.post(API).mock(return_value=httpx.Response(200, json=TASK))
    close = api.post(f"{TASK_URL}/close").mock(return_value=httpx.Response(204))
    delete = api.delete(TASK_URL).mock(return_value=httpx.Response(204))
    c = client()
    assert run(c.get_task, TASK["id"]).priority == 3
    run(c.create_task, "Book the dentist", priority=3, due_string="Dec 20")
    assert json.loads(create.calls.last.request.content) == {
        "content": "Book the dentist",
        "priority": 3,
        "due_string": "Dec 20",
    }
    run(c.close_task, TASK["id"])
    run(c.delete_task, TASK["id"])
    assert close.called and delete.called


def test_server_tool_maps_the_task_and_its_due_date(api):
    api.get(TASK_URL).mock(return_value=httpx.Response(200, json=TASK))
    task = body(call(server(), "get_task", {"task_id": TASK["id"]}))["task"]
    assert task == {
        "id": TASK["id"],
        "content": "Book the dentist",
        "description": "",
        "done": False,
        "priority": 3,
        "project_id": "pInbox",
        "due_date": "2026-12-20",
    }


def test_server_error_then_success_is_retried(api):
    route = api.get(API).mock(
        side_effect=[httpx.Response(503), httpx.Response(200, json=load("tasks-page-2.json"))]
    )
    clock = FakeClock()
    result = call(server(clock), "list_tasks", {})
    assert not result.is_error and route.call_count == 2 and len(clock.sleeps) == 1


def test_retry_after_header_sets_the_wait(api):
    api.get(API).mock(
        side_effect=[
            httpx.Response(429, headers={"Retry-After": "4"}),
            httpx.Response(200, json=load("tasks-page-2.json")),
        ]
    )
    clock = FakeClock()
    assert not call(server(clock), "list_tasks", {}).is_error
    assert clock.sleeps == [4.0]


def test_connection_errors_are_retried_then_reported_as_retry_later(api):
    route = api.get(API).mock(side_effect=httpx.ConnectError("refused"))
    result = call(server(), "list_tasks", {})
    assert error_code(result) == "retry_later" and route.call_count == 3


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (400, "upstream_rejected"),
        (401, "unauthorized"),
        (403, "forbidden"),
        (404, "not_found"),
        (409, "upstream_rejected"),
    ],
)
def test_client_errors_are_not_retried_and_are_user_fixable(status, code, api):
    route = api.get(API).mock(return_value=httpx.Response(status, json=load("error-400.json")))
    result = call(server(), "list_tasks", {})
    err = body(result)["error"]
    assert err["code"] == code and err["kind"] == "user_fixable" and route.call_count == 1
    assert "INVALID_ARGUMENT_VALUE" in err["message"]
    assert "Input should be" not in err["message"]  # upstream text is never copied


@pytest.mark.parametrize(
    "response",
    [httpx.Response(200, text="<html>oops</html>"), httpx.Response(200, json={"results": "x"})],
    ids=["not-json", "wrong-shape"],
)
def test_unreadable_upstream_body_is_an_internal_error(response, api):
    api.get(API).mock(return_value=response)
    err = body(call(server(), "list_tasks", {}))["error"]
    assert err["kind"] == "internal" and err["code"] == "upstream_bad_response"


@pytest.mark.parametrize("task_id", ["tmp-5f1c-ab", "../projects", "a b"])
def test_bad_ids_are_refused_before_any_request(task_id, api):
    route = api.route()
    result = call(server(), "get_task", {"task_id": task_id})
    assert result.is_error and not route.called


def test_missing_token_is_a_user_fixable_setup_error_and_sends_nothing(api):
    route = api.route()
    err = body(call(server(token=""), "list_tasks", {}))["error"]
    assert err["code"] == "not_configured" and "TODOIST_API_TOKEN" in err["message"]
    assert not route.called


def test_token_never_reaches_a_log_line_or_an_error_text(caplog, api):
    echo = {"error": f"bad token {FAKE_TOKEN}", "error_tag": "UNAUTHORIZED"}
    api.get(API).mock(return_value=httpx.Response(401, json=echo, headers={"X-Echo": FAKE_TOKEN}))
    api.get(TASK_URL).mock(side_effect=RuntimeError(f"transport broke with {FAKE_TOKEN}"))
    api.post(API).mock(side_effect=httpx.ConnectError(f"cannot reach, auth {FAKE_TOKEN}"))
    srv = server()
    texts = []
    with caplog.at_level(logging.DEBUG):
        for name, args in [
            ("list_tasks", {}),
            ("get_task", {"task_id": TASK["id"]}),
            ("create_task", {"content": "x"}),
        ]:
            result = call(srv, name, args)
            assert result.is_error
            texts.append(result.content[0].text)
    assert body_codes(texts) == ["unauthorized", "internal_error", "retry_later"]
    logged = caplog.text + "".join(r.getMessage() for r in caplog.records)
    assert "transport broke" in logged  # the internal error was logged, with the token redacted
    for text in [*texts, logged]:
        assert FAKE_TOKEN not in text


def body_codes(texts):
    return [json.loads(t)["error"]["code"] for t in texts]


def test_fixtures_are_labelled_docs_based_and_hold_the_documented_keys():
    metas = sorted(TODOIST.glob("*.meta.json"))
    assert len(metas) == 4
    for meta_file in metas:
        meta = json.loads(meta_file.read_text())
        assert meta["origin"] == "docs-based (Todoist API v1 docs fetched 2026-12-17), not captured"
        data = json.loads((TODOIST / meta_file.name.replace(".meta", "")).read_text())
        items = data.get("results", [data] if "id" in data else [])
        for item in items:
            assert sorted(item) == sorted(meta["item_required_keys"])
