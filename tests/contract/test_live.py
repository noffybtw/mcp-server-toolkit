"""Part-two machinery against fakes: the ledger and cap, the stop rule, the db checks, masking."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import anyio
import pytest
from conftest import ROOT
from fake_model import RAW_EMAIL, RAW_SESSION, RAW_UUID, act, envelope

from mcp_toolkit import live
from mcp_toolkit.cli import main
from mcp_toolkit.servers.tasks.server import build_tasks_server

FAKE_CLAUDE = Path(__file__).parent / "fake_claude.py"
DEFAULT_CWD_ROOT = live.CWD_ROOT


@pytest.fixture(autouse=True)
def cwd_root(tmp_path, monkeypatch):
    """Attempt directories under the test's own tmp dir instead of /tmp."""
    root = tmp_path / "cwd-root"
    root.mkdir()
    monkeypatch.setattr(live, "CWD_ROOT", root)
    return root


def server_paths(cmd):
    cfg = json.loads(Path(cmd[cmd.index("--mcp-config") + 1]).read_text())
    args = cfg["mcpServers"]["tasks"]["args"]
    return Path(args[args.index("--db") + 1]), Path(args[args.index("--audit") + 1])


def wrong_action(cmd):
    """The model reaches the server but does the wrong thing: one get_task for a missing id."""
    db, audit = server_paths(cmd)
    anyio.run(build_tasks_server(db, audit_path=audit).call, "get_task", {"task_id": 999})
    return 0, envelope("I could not do it.")


def in_process_runner(miss_steps=(), error=False, calls=None):
    """Acts like `claude -p`: reads the MCP config, calls the tools in-process."""
    seen = {}

    def runner(cmd, stdin, cwd, timeout):
        if calls is not None:
            calls.append(cmd)
        if error:
            return 1, envelope("auth failed", is_error=True)
        db, audit = server_paths(cmd)
        step = next(s for s in live.STEPS if s.prompt == stdin)
        seen[step.n] = seen.get(step.n, 0) + 1
        if step.n in miss_steps and seen[step.n] == 1:
            return wrong_action(cmd)
        srv = build_tasks_server(db, audit_path=audit)

        async def call(name, a):
            result = await srv.call(name, a)
            return json.loads(result.content[0].text)

        answer = anyio.run(act, stdin, call)
        return 0, envelope(answer, extra=f"mail {RAW_EMAIL} in {cwd}")

    return runner


def test_all_five_steps_end_in_the_expected_state(tmp_path):
    calls = []
    summary = live.live_run(
        tmp_path / "r", tmp_path / "w", runner=in_process_runner(calls=calls), environ={}
    )
    assert summary["steps_in_expected_state"] == "5/5" and summary["counted_cli_starts"] == 5
    assert summary["stopped"] is None and len(calls) == 5
    steps = live.read_rows(tmp_path / "r" / "steps.jsonl")
    assert "delete_task:confirmation_required" in steps[3]["audit"]
    assert steps[4]["db_rows"] == [["Call the plumber", False], ["Renew the passport", True]]


def test_a_missed_step_gets_its_second_attempt(tmp_path):
    summary = live.live_run(
        tmp_path / "r", tmp_path / "w", runner=in_process_runner(miss_steps={3}), environ={}
    )
    assert summary["steps_in_expected_state"] == "5/5" and summary["counted_cli_starts"] == 6
    assert [s["attempts"] for s in summary["steps"]] == [1, 1, 2, 1, 1]


def test_a_step_missed_twice_is_reported_and_the_run_goes_on(tmp_path):
    def never(cmd, stdin, cwd, timeout):
        return wrong_action(cmd)  # the server is reached, so the setup works: the run goes on

    summary = live.live_run(tmp_path / "r", tmp_path / "w", runner=never, environ={})
    assert summary["steps_in_expected_state"] == "0/5" and summary["counted_cli_starts"] == 10
    assert all(s["attempts"] == 2 for s in summary["steps"]) and summary["stopped"] is None


RAW_TOOL_USE = "toolu_01RawReviewId7"
DENIED = [
    {
        "tool_name": "Read",
        "tool_use_id": RAW_TOOL_USE,
        "tool_input": {"file_path": "/home/someone/CLAUDE.md"},
    }
]


@pytest.mark.parametrize(
    ("denials", "reason"),
    [([], "never called"), (DENIED, "denied a tool call")],
    ids=["server-never-called", "tool-call-denied"],
)
def test_a_broken_tool_setup_stops_the_run_after_one_start(tmp_path, denials, reason):
    """The CLI answers normally but the server is never called (tools hidden, wrong tool-name
    form, server not started) or a tool call is denied: one start, not ten."""
    calls = []

    def hidden(cmd, stdin, cwd, timeout):
        calls.append(cmd)
        env = json.loads(envelope("I do not have a tool named add_task."))
        return 0, json.dumps({**env, "permission_denials": denials})

    r, w = tmp_path / "r", tmp_path / "w"
    summary = live.live_run(r, w, runner=hidden, environ={})
    assert len(calls) == 1 and summary["counted_cli_starts"] == 1
    assert reason in summary["stopped"]
    assert len(live.read_rows(r / "steps.jsonl")) == 1  # the row of the stopped attempt is kept
    stored = live.read_rows(r / "envelopes.jsonl")[0]["permission_denials"]
    assert stored == [{"tool_name": d["tool_name"]} for d in denials]
    blob = "".join(p.read_text() for p in r.iterdir() if p.is_file())
    assert RAW_TOOL_USE not in blob and "/home/someone" not in blob
    # after the cause is fixed, resume continues the same ledger
    summary = live.live_run(r, w, runner=in_process_runner(), environ={}, resume=True)
    assert summary["steps_in_expected_state"] == "5/5" and summary["counted_cli_starts"] == 6


@pytest.mark.parametrize(
    "result",
    [(1, envelope("x", is_error=True)), (0, "not json"), (-1, "")],
    ids=["error-envelope", "no-json", "timeout"],
)
def test_a_cli_failure_stops_the_whole_run_at_once(tmp_path, result):
    calls = []

    def broken(cmd, stdin, cwd, timeout):
        calls.append(cmd)
        return result

    summary = live.live_run(tmp_path / "r", tmp_path / "w", runner=broken, environ={})
    assert len(calls) == 1 and summary["counted_cli_starts"] == 1 and summary["stopped"]


def test_resume_continues_the_same_ledger_and_never_passes_the_cap(tmp_path):
    r, w = tmp_path / "r", tmp_path / "w"
    live.live_run(r, w, runner=in_process_runner(error=True), environ={})
    with pytest.raises(live.LiveError):
        live.live_run(r, w, runner=in_process_runner(), environ={})
    summary = live.live_run(r, w, runner=in_process_runner(), environ={}, resume=True)
    assert summary["counted_cli_starts"] == 6 and summary["steps_in_expected_state"] == "5/5"
    assert [c["n"] for c in live.read_rows(r / "calls.jsonl")] == [1, 2, 3, 4, 5, 6]


def test_the_ledger_refuses_the_start_after_the_cap(tmp_path):
    scrub = live.Scrubber([])
    ledger = live.Ledger(tmp_path / "calls.jsonl", cap=2)
    assert [ledger.reserve(1, 1, scrub), ledger.reserve(1, 2, scrub)] == [1, 2]
    with pytest.raises(live.LiveError, match="cap reached"):
        ledger.reserve(2, 1, scrub)
    with pytest.raises(live.LiveError):
        live.Ledger(tmp_path / "x.jsonl", cap=11)


@pytest.mark.parametrize("var", live.PAID_AUTH_VARS)
def test_paid_auth_variables_are_refused_before_any_start(tmp_path, var):
    calls = []
    with pytest.raises(live.LiveError, match=var):
        live.live_run(
            tmp_path / "r",
            tmp_path / "w",
            runner=in_process_runner(calls=calls),
            environ={var: "x"},
        )
    assert calls == [] and not (tmp_path / "r" / "calls.jsonl").exists()


def test_raw_ids_addresses_and_paths_never_reach_disk(tmp_path):
    r, w = tmp_path / "results", tmp_path / "work"
    live.live_run(r, w, runner=in_process_runner(), environ={})
    files = sorted(p.name for p in r.iterdir())
    assert files == ["calls.jsonl", "envelopes.jsonl", "steps.jsonl", "summary.json"]
    blob = "".join(p.read_text() for p in r.iterdir())
    for raw in (RAW_SESSION, RAW_UUID, RAW_EMAIL, str(tmp_path), "0.01234567"):
        assert raw not in blob
    env = live.read_rows(r / "envelopes.jsonl")[0]
    assert env["session_id"] == "<session-id>" and env["uuid"] == "<uuid>"
    assert "<email>" in env["result"] and "<path" in env["result"]


def test_check_db_command_reads_the_database(tmp_path, capsys):
    db = tmp_path / "s.db"
    live.seed_db(db, live.STEPS[0].expected)
    assert main(["check-db", "--db", str(db), "--step", "1"]) == 0
    assert main(["check-db", "--db", str(db), "--step", "5"]) == 1
    assert main(["check-db", "--db", str(tmp_path / "none.db"), "--step", "1"]) == 2
    assert json.loads(capsys.readouterr().out.splitlines()[0])["db_as_expected"] is True


def test_the_live_command_is_pinned():
    assert live.cli_command("claude", Path("<attempt>/mcp.json"), live.MODEL) == [
        "claude",
        "-p",
        "--output-format",
        "json",
        "--model",
        "claude-sonnet-5-5",
        "--tools",
        "",
        "--restricted",
        "--strict-mcp-config",
        "--mcp-config",
        "<attempt>/mcp.json",
        "--allowedTools",
        "mcp__tasks__add_task,mcp__tasks__list_tasks,mcp__tasks__get_task,"
        "mcp__tasks__complete_task,mcp__tasks__delete_task",
        "--disable-slash-commands",
        "--no-session-persistence",
    ]
    assert "--safe-mode" not in live.cli_command("claude", Path("x"), live.MODEL)


def test_each_attempt_runs_in_a_fresh_empty_dir_outside_work_and_results(tmp_path, cwd_root):
    seen = []

    def runner(cmd, stdin, cwd, timeout):
        seen.append((cwd, sorted(cwd.iterdir())))
        return in_process_runner()(cmd, stdin, cwd, timeout)

    live.live_run(tmp_path / "r", tmp_path / "w", runner=runner, environ={})
    dirs = [cwd for cwd, _ in seen]
    assert len(set(dirs)) == 5 and all(entries == [] for _, entries in seen)
    assert all(d.parent == cwd_root for d in dirs)
    assert Path("/tmp") == DEFAULT_CWD_ROOT  # outside every home directory in the real run


def test_live_md_holds_the_exact_commands():
    text = (ROOT / "docs" / "LIVE.md").read_text()
    cmd = live.cli_command("claude", Path("<attempt>/mcp.json"), live.MODEL)
    assert live.command_text(cmd) in text
    assert "python -m mcp_toolkit live-run --out" in text
    for step in live.STEPS:
        assert step.prompt in text
    assert text.startswith("# Live check (part two) - run on 2026-12-17")
    assert (
        "not verified live" in text and "Seen once live" in text and "\n## What happened\n" in text
    )
    assert "not run yet" not in text


def test_end_to_end_with_a_fake_claude_over_real_stdio(tmp_path, monkeypatch):
    shim = tmp_path / "claude"
    shim.write_text(
        f"#!{sys.executable}\nimport runpy, sys\nsys.argv[0] = {str(FAKE_CLAUDE)!r}\n"
        f"runpy.run_path({str(FAKE_CLAUDE)!r}, run_name='__main__')\n"
    )
    shim.chmod(0o755)
    monkeypatch.setenv("FAKE_CLAUDE_STATE", str(tmp_path / "missed"))
    monkeypatch.setenv("FAKE_CLAUDE_MISS_STEP", "Mark the task")
    summary = live.live_run(tmp_path / "r", tmp_path / "w", claude=str(shim), environ={})
    assert summary["steps_in_expected_state"] == "5/5", summary
    assert summary["counted_cli_starts"] == 6
    blob = "".join(p.read_text() for p in (tmp_path / "r").iterdir())
    assert RAW_SESSION not in blob and RAW_EMAIL not in blob and str(tmp_path) not in blob
