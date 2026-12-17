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


def in_process_runner(miss_steps=(), error=False, calls=None):
    """Acts like `claude -p`: reads the MCP config, calls the tools in-process."""
    seen = {}

    def runner(cmd, stdin, cwd, timeout):
        if calls is not None:
            calls.append(cmd)
        if error:
            return 1, envelope("auth failed", is_error=True)
        cfg = json.loads(Path(cmd[cmd.index("--mcp-config") + 1]).read_text())
        args = cfg["mcpServers"]["tasks"]["args"]
        db, audit = Path(args[args.index("--db") + 1]), Path(args[args.index("--audit") + 1])
        step = next(s for s in live.STEPS if s.prompt == stdin)
        seen[step.n] = seen.get(step.n, 0) + 1
        if step.n in miss_steps and seen[step.n] == 1:
            return 0, envelope("I could not do it.")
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
        return 0, envelope("No.")

    summary = live.live_run(tmp_path / "r", tmp_path / "w", runner=never, environ={})
    assert summary["steps_in_expected_state"] == "0/5" and summary["counted_cli_starts"] == 10
    assert all(s["attempts"] == 2 for s in summary["steps"])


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


def test_live_md_holds_the_exact_commands():
    text = (ROOT / "docs" / "LIVE.md").read_text()
    cmd = live.cli_command("claude", Path("<attempt>/mcp.json"), live.MODEL)
    assert " ".join(cmd) in text
    assert "python -m mcp_toolkit live-run --out" in text
    for step in live.STEPS:
        assert step.prompt in text
    assert "not verified live" in text and "not run yet" in text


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
