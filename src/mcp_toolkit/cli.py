"""Command line: servers over stdio, the offline demo, the tools doc, the live check."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import sys
from pathlib import Path

import anyio

from .live import STEPS, LiveError, check_step, live_run

TOOLS_MD = Path("docs/TOOLS.md")


def _serve_logging() -> None:
    # stdout is the protocol channel; logs go to stderr only
    logging.basicConfig(stream=sys.stderr, level=logging.WARNING, format="%(name)s: %(message)s")


def demo(out_root: Path) -> int:
    from .harness.contract import run_all

    run_dir = out_root / dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%SZ-demo")
    run_dir.mkdir(parents=True, exist_ok=True)
    reports = anyio.run(run_all, run_dir / "tasks.db")
    lines = [line for r in reports for line in r.lines()]
    (run_dir / "contract.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    ok = all(r.ok for r in reports)
    print(f"contract: {'OK' if ok else 'FAILED'}; output written to {run_dir / 'contract.txt'}")
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="mcp_toolkit")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("demo", help="offline: the contract harness over both servers")
    p.add_argument("--out", type=Path, default=Path("results/tmp"))
    p = sub.add_parser("tasks-server", help="run the SQLite tasks server over stdio")
    p.add_argument("--db", type=Path, default=Path("tasks.db"))
    p.add_argument("--audit", type=Path, default=None, help="append one line per tool call")
    sub.add_parser("todoist-server", help="run the Todoist server over stdio (TODOIST_API_TOKEN)")
    p = sub.add_parser("tools-doc", help="print docs/TOOLS.md, or --write / --check it")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--write", action="store_true")
    g.add_argument("--check", action="store_true")
    p = sub.add_parser("check-db", help="is a live step's database in the expected state?")
    p.add_argument("--db", type=Path, required=True)
    p.add_argument("--step", type=int, required=True, choices=[s.n for s in STEPS])
    p.add_argument("--audit", type=Path, default=None)
    p = sub.add_parser("live-run", help="part two: five scripted claude -p requests, capped")
    p.add_argument("--out", type=Path, required=True, help="results directory (ledger lives here)")
    p.add_argument("--work", type=Path, required=True, help="databases and MCP configs")
    p.add_argument("--cap", type=int, default=10)
    p.add_argument("--model", default="claude-sonnet-5-5")
    p.add_argument("--claude", default="claude", help="the claude executable")
    p.add_argument("--resume", action="store_true")
    args = parser.parse_args(argv)

    if args.command == "demo":
        return demo(args.out)
    if args.command == "tasks-server":
        from .servers.tasks.server import build_tasks_server

        _serve_logging()
        build_tasks_server(args.db, audit_path=args.audit).run_stdio()
        return 0
    if args.command == "todoist-server":
        from .servers.todoist.server import build_todoist_server

        _serve_logging()
        build_todoist_server().run_stdio()
        return 0
    if args.command == "tools-doc":
        from .tools_doc import render

        text = render()
        if args.check:
            same = TOOLS_MD.exists() and TOOLS_MD.read_text(encoding="utf-8") == text
            print("tools-doc: up to date" if same else "tools-doc: docs/TOOLS.md is stale")
            return 0 if same else 1
        if args.write:
            TOOLS_MD.write_text(text, encoding="utf-8")
            print(f"tools-doc: wrote {TOOLS_MD}")
            return 0
        print(text, end="")
        return 0
    if args.command == "check-db":
        if not args.db.exists():
            print(f"check-db: no database at {args.db}", file=sys.stderr)
            return 2
        step = next(s for s in STEPS if s.n == args.step)
        result = check_step(step, args.db, args.audit)
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result["expected_state"] else 1
    if args.command == "live-run":
        try:
            summary = live_run(
                args.out,
                args.work,
                cap=args.cap,
                model=args.model,
                claude=args.claude,
                resume=args.resume,
            )
        except LiveError as exc:
            print(f"live-run refused: {exc}", file=sys.stderr)
            return 2
        print(json.dumps(summary, indent=2))
        all_ok = summary["steps_in_expected_state"] == f"{len(STEPS)}/{len(STEPS)}"
        return 0 if all_ok and not summary["stopped"] else 1
    return 2
