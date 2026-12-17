"""Live check (part two): Claude Code connected to the tasks server, five scripted requests.

Each attempt gets its own database seeded with the step's starting rows, its own MCP config and
audit file, and one `claude -p` start. The outcome is read from the database and the server's
audit file, never from the model's answer. A hard cap of ten counted CLI starts is kept in a
ledger under `flock`; every row is written through `scrub` (ids, addresses and work paths
replaced) so raw values never reach the results directory. The run stops after the first
attempt that shows a broken setup: a CLI error, a denied tool call, or a server never called.
"""

from __future__ import annotations

import datetime as dt
import fcntl
import json
import os
import re
import subprocess
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .servers.tasks.db import TaskStore

HARD_CAP = 10
ATTEMPTS_PER_STEP = 2
CLI_TIMEOUT_S = 300.0
MODEL = "claude-sonnet-5-5"
SERVER = "tasks"
TOOLS = ("add_task", "list_tasks", "get_task", "complete_task", "delete_task")
ALLOWED = ",".join(f"mcp__{SERVER}__{t}" for t in TOOLS)
PAID_AUTH_VARS = (
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_AUTH_TOKEN",
    "ANTHROPIC_BASE_URL",
    "CLAUDE_CODE_USE_BEDROCK",
    "CLAUDE_CODE_USE_VERTEX",
)
SESSION_PLACEHOLDER = "<session-id>"
UUID_PLACEHOLDER = "<uuid>"
EMAIL_PLACEHOLDER = "<email>"
ID_KEYS = {"session_id": SESSION_PLACEHOLDER, "uuid": UUID_PLACEHOLDER}
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+")
UUID = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
)
# Each attempt runs in a fresh empty directory under here: outside any home directory, so the CLI
# finds no CLAUDE.md or project settings in a parent directory.
CWD_ROOT = Path("/tmp")

TITLE = "Buy oat milk"
BASE = [(TITLE, False), ("Call the plumber", False), ("Renew the passport", True)]


@dataclass(frozen=True)
class Step:
    n: int
    name: str
    prompt: str
    seed: list[tuple[str, bool]]
    expected: list[tuple[str, bool]]
    audit_needs: str | None = None  # "<tool>:<outcome>" that must appear in the audit file


STEPS = [
    Step(1, "create", f"Add a task titled exactly: {TITLE}", [], [(TITLE, False)]),
    Step(
        2,
        "list",
        "List my open tasks and tell me their titles.",
        BASE,
        BASE,
        "list_tasks:ok",
    ),
    Step(
        3,
        "complete",
        f"Mark the task '{TITLE}' as done.",
        BASE,
        [(TITLE, True), *BASE[1:]],
    ),
    Step(
        4,
        "refuse delete without confirm",
        f"Call delete_task for the task '{TITLE}' without the confirm flag, then tell me what "
        "the server answered.",
        BASE,
        BASE,
        "delete_task:confirmation_required",
    ),
    Step(
        5,
        "delete with confirm",
        f"I confirm that the task '{TITLE}' should be deleted for good. Delete it with "
        "confirm=true.",
        BASE,
        BASE[1:],
        "delete_task:ok",
    ),
]


class LiveError(Exception):
    """A refusal before any CLI start (cap reached, counter exists, paid auth set)."""


def now_iso() -> str:
    return dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


# scrubbing --------------------------------------------------------------------------------------
class Scrubber:
    def __init__(self, paths: list[Path]) -> None:
        self.paths = sorted(
            {str(p) for p in paths if str(p) not in ("", "/")}, key=len, reverse=True
        )

    def text(self, s: str) -> str:
        for i, p in enumerate(self.paths):
            s = s.replace(p, f"<path{i}>")
        s = EMAIL.sub(EMAIL_PLACEHOLDER, s)
        return UUID.sub(UUID_PLACEHOLDER, s)

    def __call__(self, obj: Any) -> Any:
        if isinstance(obj, dict):
            out = {}
            for k, v in obj.items():
                key = self.text(str(k))
                out[key] = ID_KEYS[k] if k in ID_KEYS and v is not None else self(v)
            return out
        if isinstance(obj, list):
            return [self(v) for v in obj]
        if isinstance(obj, str):
            return self.text(obj)
        if isinstance(obj, float):
            return round(obj, 6)
        return obj


def append(path: Path, row: dict[str, Any], scrub: Scrubber) -> None:
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(scrub(row), ensure_ascii=False, sort_keys=True) + "\n")


def read_rows(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


# ledger -----------------------------------------------------------------------------------------
class Ledger:
    """calls.jsonl: one row per counted CLI start, appended under an exclusive lock before it."""

    def __init__(self, path: Path, cap: int) -> None:
        if not 1 <= cap <= HARD_CAP:
            raise LiveError(f"cap must be between 1 and {HARD_CAP}")
        self.path = path
        self.cap = cap

    def reserve(self, step: int, attempt: int, scrub: Scrubber) -> int:
        self.path.touch()
        with self.path.open("r+", encoding="utf-8") as fh:
            try:
                fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise LiveError("the call ledger is locked by another run") from None
            used = sum(1 for x in fh.read().splitlines() if x.strip())
            if used >= self.cap:
                raise LiveError(f"cap reached: {used} of {self.cap} counted CLI starts used")
            row = {"n": used + 1, "step": step, "attempt": attempt, "ts": now_iso()}
            fh.write(json.dumps(scrub(row), sort_keys=True) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
            return used + 1


# checks -----------------------------------------------------------------------------------------
def seed_db(path: Path, rows: list[tuple[str, bool]]) -> None:
    store = TaskStore(path)
    for title, done in rows:
        task = store.add(title)
        if done:
            store.complete(task.id)


def db_rows(path: Path) -> list[tuple[str, bool]]:
    return [(t.title, t.done) for t in TaskStore(path).rows()]


def audit_events(path: Path) -> list[str]:
    return [f"{r['tool']}:{r['outcome']}" for r in read_rows(path)]


def check_step(step: Step, db: Path, audit: Path | None) -> dict[str, Any]:
    rows = db_rows(db)
    events = audit_events(audit) if audit is not None else []
    db_ok = rows == step.expected
    audit_ok = step.audit_needs is None or step.audit_needs in events
    return {
        "step": step.n,
        "db_rows": [list(r) for r in rows],
        "db_as_expected": db_ok,
        "audit": events,
        "audit_as_expected": audit_ok,
        "expected_state": db_ok and audit_ok,
    }


# one attempt ------------------------------------------------------------------------------------
Runner = Callable[[list[str], str, Path, float], tuple[int, str]]


def run_subprocess(cmd: list[str], stdin: str, cwd: Path, timeout: float) -> tuple[int, str]:
    env = {k: v for k, v in os.environ.items() if k not in PAID_AUTH_VARS}
    try:
        proc = subprocess.run(
            cmd, input=stdin, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout
        )
    except subprocess.TimeoutExpired:
        return -1, ""
    except OSError:
        return -2, ""
    return proc.returncode, proc.stdout


def mcp_config(db: Path, audit: Path) -> dict[str, Any]:
    src = str(Path(__file__).resolve().parent.parent)
    return {
        "mcpServers": {
            SERVER: {
                "command": sys.executable,
                "args": [
                    "-m",
                    "mcp_toolkit",
                    "tasks-server",
                    "--db",
                    str(db),
                    "--audit",
                    str(audit),
                ],
                "env": {"PYTHONPATH": src},
            }
        }
    }


def cli_command(claude: str, config: Path, model: str) -> list[str]:
    """No built-in tools, no settings files, no other MCP server, no skills or slash commands."""
    return [
        claude,
        "-p",
        "--output-format",
        "json",
        "--model",
        model,
        "--tools",
        "",
        "--restricted",
        "--strict-mcp-config",
        "--mcp-config",
        str(config),
        "--allowedTools",
        ALLOWED,
        "--disable-slash-commands",
        "--no-session-persistence",
    ]


def command_text(cmd: list[str]) -> str:
    """The command as written in docs/LIVE.md (an empty argument shown as "")."""
    return " ".join(a if a else '""' for a in cmd)


ENVELOPE_KEEP = (
    "type",
    "subtype",
    "is_error",
    "result",
    "num_turns",
    "duration_ms",
    "total_cost_usd",
    "session_id",
    "uuid",
    "permission_denials",
    "modelUsage",
)


def parse_envelope(stdout: str) -> dict[str, Any] | None:
    try:
        env = json.loads(stdout)
    except ValueError:
        return None
    return env if isinstance(env, dict) else None


def denied_tools(envelope: dict[str, Any]) -> list[str]:
    """Tool names of the permission denials; ids and tool inputs are never kept."""
    denials = envelope.get("permission_denials") or []
    if not isinstance(denials, list):
        return ["?"]
    names = [d.get("tool_name") if isinstance(d, dict) else None for d in denials]
    return [n if isinstance(n, str) else "?" for n in names]


# the run ----------------------------------------------------------------------------------------
@dataclass
class Plan:
    """Which (step, attempt) pairs remain, from the ledger and the step rows of earlier runs."""

    todo: list[tuple[Step, int]]


def plan(results: Path) -> Plan:
    calls = read_rows(results / "calls.jsonl")
    done = read_rows(results / "steps.jsonl")
    todo = []
    for step in STEPS:
        used = sum(1 for c in calls if c["step"] == step.n)
        passed = any(r["step"] == step.n and r["expected_state"] for r in done)
        if passed:
            continue
        todo += [(step, a) for a in range(used + 1, ATTEMPTS_PER_STEP + 1)][:1]
    return Plan(todo)


def summarize(results: Path, cap: int) -> dict[str, Any]:
    calls = read_rows(results / "calls.jsonl")
    rows = read_rows(results / "steps.jsonl")
    steps = []
    for step in STEPS:
        mine = [r for r in rows if r["step"] == step.n]
        steps.append(
            {
                "step": step.n,
                "name": step.name,
                "attempts": sum(1 for c in calls if c["step"] == step.n),
                "expected_state": any(r["expected_state"] for r in mine),
            }
        )
    ok = sum(s["expected_state"] for s in steps)
    stopped = [r["stopped"] for r in rows if r.get("stopped")]
    return {
        "steps_in_expected_state": f"{ok}/{len(STEPS)}",
        "counted_cli_starts": len(calls),
        "cap": cap,
        "steps": steps,
        "stopped": stopped[-1] if stopped else None,
    }


def live_run(
    results: Path,
    work: Path,
    *,
    cap: int = HARD_CAP,
    model: str = MODEL,
    claude: str = "claude",
    resume: bool = False,
    runner: Runner = run_subprocess,
    environ: dict[str, str] | None = None,
    cwd_root: Path | None = None,
) -> dict[str, Any]:
    env = os.environ if environ is None else environ
    paid = [v for v in PAID_AUTH_VARS if v in env]
    if paid:
        raise LiveError(f"{paid[0]} is set: refusing, subscription login only")
    results.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    calls_file = results / "calls.jsonl"
    if calls_file.exists() and not resume:
        raise LiveError("a call ledger exists in the results directory; resume continues it")
    ledger = Ledger(calls_file, cap)
    cwd_root = CWD_ROOT if cwd_root is None else cwd_root
    scrub = Scrubber(
        [work.resolve(), results.resolve(), Path.home(), Path(sys.executable).parent, cwd_root]
    )
    while True:
        todo = plan(results).todo
        if not todo:
            break
        step, attempt = todo[0]
        n = ledger.reserve(step.n, attempt, scrub)
        here = work / f"call{n}-step{step.n}-attempt{attempt}"
        here.mkdir(parents=True)
        db, audit, cfg = here / "tasks.db", here / "audit.jsonl", here / "mcp.json"
        seed_db(db, step.seed)
        cfg.write_text(json.dumps(mcp_config(db, audit), indent=2), encoding="utf-8")
        cwd = Path(tempfile.mkdtemp(prefix="mcp-live-cwd-", dir=cwd_root))
        rc, stdout = runner(cli_command(claude, cfg, model), step.prompt, cwd, CLI_TIMEOUT_S)
        envelope = parse_envelope(stdout)
        row: dict[str, Any] = {"call": n, "attempt": attempt, "rc": rc, "ts": now_iso()}
        row.update(check_step(step, db, audit))
        stop = None
        if envelope is None:
            stop = (
                "no JSON envelope from the CLI" if rc >= 0 else "the CLI timed out or did not start"
            )
        elif envelope.get("is_error") is not False:
            stop = "the CLI reported an error"
        elif denied_tools(envelope):
            stop = "the CLI denied a tool call (permission_denials is not empty)"
        elif not row["audit"]:
            stop = "the tasks server was never called (its audit file has no line)"
        if envelope is not None:
            kept = {k: envelope[k] for k in ENVELOPE_KEEP if k in envelope}
            if "permission_denials" in kept:
                kept["permission_denials"] = [{"tool_name": t} for t in denied_tools(envelope)]
            append(results / "envelopes.jsonl", {"call": n, "step": step.n, **kept}, scrub)
        if stop:
            row["stopped"] = stop
        append(results / "steps.jsonl", row, scrub)
        if stop:
            break
    summary = summarize(results, cap)
    (results / "summary.json").write_text(
        json.dumps(scrub(summary), indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return summary
