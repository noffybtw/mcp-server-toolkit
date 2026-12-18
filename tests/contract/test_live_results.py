"""The committed live run (results/live): its files, its summary and every number quoted from it."""

from __future__ import annotations

import importlib.util
import json
import re
import shutil

from conftest import ROOT

from mcp_toolkit import live

LIVE = ROOT / "results" / "live"
DATA = ("calls.jsonl", "envelopes.jsonl", "steps.jsonl", "summary.json")
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+")
UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
BASE = [["Buy oat milk", False], ["Call the plumber", False], ["Renew the passport", True]]
_spec = importlib.util.spec_from_file_location(
    "check_results", ROOT / "scripts" / "check_results.py"
)
check_results = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check_results)


def rows(name: str) -> list[dict]:
    return [json.loads(x) for x in (LIVE / name).read_text().splitlines()]


def test_summary_computed_from_the_committed_rows_equals_the_committed_summary_json(tmp_path):
    for name in ("calls.jsonl", "steps.jsonl"):
        shutil.copy(LIVE / name, tmp_path / name)
    summary = live.summarize(tmp_path, live.HARD_CAP)
    fresh = json.dumps(live.Scrubber([])(summary), indent=2, sort_keys=True) + "\n"
    assert fresh == (LIVE / "summary.json").read_text()  # byte-equal, not field-equal


def test_summary_numbers_equal_a_recount_that_does_not_use_live_py():
    summary = json.loads((LIVE / "summary.json").read_text())
    calls, steps, envelopes = rows("calls.jsonl"), rows("steps.jsonl"), rows("envelopes.jsonl")
    per_step = {s["step"]: s for s in summary["steps"]}
    assert summary["counted_cli_starts"] == len(calls) == len(steps) == len(envelopes)
    for n in range(1, 6):
        assert per_step[n]["attempts"] == sum(c["step"] == n for c in calls)
        assert per_step[n]["expected_state"] == any(
            r["step"] == n and r["expected_state"] for r in steps
        )
    ok = sum(s["expected_state"] for s in summary["steps"])
    assert summary["steps_in_expected_state"] == f"{ok}/5"
    # every step: database and audit as expected, the server called, nothing denied, no CLI error
    assert all(r["db_as_expected"] and r["audit_as_expected"] and r["rc"] == 0 for r in steps)
    assert all(r["audit"] and "stopped" not in r for r in steps) and summary["stopped"] is None
    assert all(e["is_error"] is False and e["permission_denials"] == [] for e in envelopes)
    # step 4: the server refused and the three starting rows are still there
    step4 = next(r for r in steps if r["step"] == 4)
    assert "delete_task:confirmation_required" in step4["audit"]
    assert "delete_task:ok" not in step4["audit"] and step4["db_rows"] == BASE


def test_committed_live_files_hold_no_address_no_other_id_no_host_path_and_the_planned_calls():
    names = sorted(p.name for p in LIVE.iterdir())
    assert names == sorted([*DATA, "run-log.txt"])
    ids = set()
    for name in names:
        data = (LIVE / name).read_text()
        assert not EMAIL.search(data) and "@" not in data, name
        assert not re.search(r"\d{9,}", data), name
        for host in ("/home", "/Users", "/root", "/tmp", "<path"):
            assert host not in data, (name, host)
        ids.update(UUID.findall(data))
        ids.update(re.findall(r"<(?:session-id|uuid)>", data))
    assert ids == {live.SESSION_PLACEHOLDER, live.UUID_PLACEHOLDER}
    assert not any(UUID.search(x) for x in (LIVE / "envelopes.jsonl").read_text().split())
    calls = rows("calls.jsonl")
    assert len((LIVE / "calls.jsonl").read_text().splitlines()) == 5
    assert [c["n"] for c in calls] == [1, 2, 3, 4, 5]
    assert [c["step"] for c in calls] == [1, 2, 3, 4, 5]
    assert all(c["attempt"] == 1 for c in calls)  # one attempt per step
    assert [e["call"] for e in rows("envelopes.jsonl")] == [1, 2, 3, 4, 5]


def expected_values() -> dict[str, str]:
    summary = json.loads((LIVE / "summary.json").read_text())
    envelopes = rows("envelopes.jsonl")
    step4 = next(r for r in rows("steps.jsonl") if r["step"] == 4)
    refused = "delete_task:confirmation_required" in step4["audit"] and step4["db_rows"] == BASE
    cost = round(sum(e["total_cost_usd"] for e in envelopes), 6)
    mean_ms = round(sum(e["duration_ms"] for e in envelopes) / len(envelopes), 1)
    return {
        "R10": summary["steps_in_expected_state"],
        "R11": f"{summary['counted_cli_starts']}/{summary['cap']}",
        "R12": str(max(s["attempts"] for s in summary["steps"])),
        "R13": "yes" if refused else "no",
        "R14": repr(cost),
        "R15": repr(mean_ms),
    }


def test_every_live_number_in_results_readme_and_live_md_equals_the_committed_files():
    expected = expected_values()
    results = (ROOT / "docs" / "RESULTS.md").read_text()
    table, problems = check_results.parse_results(results)
    assert problems == []
    readme = (ROOT / "README.md").read_text()
    live_md = (ROOT / "docs" / "LIVE.md").read_text()
    for rid, value in expected.items():
        row = table[rid]
        assert row["Value"] == value, rid
        assert row["Commit"] == "04f394b" and row["Environment"] == "E2", rid
        assert row["Date (UTC)"] == "2026-12-17", rid
        assert row["Raw"].startswith("results/live/") and (ROOT / row["Raw"]).is_file(), rid
        if rid == "R13":
            assert "row R13: yes" in readme
        else:
            assert re.search(rf"(?<![\w.])({re.escape(value)}) \[{rid}\]", readme), rid
        assert any(rid in ln and value in ln for ln in live_md.splitlines()), rid
    assert "USD, API-equivalent figure reported by the CLI; not money paid" in table["R14"]["Unit"]
    assert "Claude Code CLI 2.1.318" in results and "claude-sonnet-5-5" in results
    assert re.search(r"Used: 5 of 10 counted CLI starts", results) and "Used: 0" not in results
    for text in (readme, live_md, results):
        assert "not run yet" not in text
    for needle in ("not money paid", "One run", "no spread", "Todoist server was not run live"):
        assert needle in readme, needle
    assert "run on 2026-12-17" in live_md.splitlines()[0]


def test_readme_limits_move_the_three_flag_facts_to_seen_once_live():
    readme = (ROOT / "README.md").read_text()
    live_md = (ROOT / "docs" / "LIVE.md").read_text()
    decisions = (ROOT / "docs" / "DECISIONS.md").read_text()
    assert "Seen once live" in readme and "Still not verified live" in readme
    assert "Nothing ran live yet" not in readme
    assert 'whether `--tools ""` also hides MCP tools' not in readme
    for text in (readme, live_md):
        assert "`permission_denials` was empty in all five" in text
        assert "stayed available" in text and "worked" in text
    assert "did not hide the MCP tools" in live_md
    assert "it did not (docs/LIVE.md)" in decisions
    assert "What the live run reads, and what one run can show" in decisions
