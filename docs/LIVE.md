# Live check (part two) - run on 2026-12-17

Claude Code connected to the tasks server over stdio, five scripted requests, two attempts allowed
per request, a hard cap of ten counted `claude` starts. It ran once, on 2026-12-17 (see "What happened" at
the end); the commands are also tested as written against a fake `claude` (tests/contract/test_live.py),
which reads the MCP config, starts the tasks server over real stdio and calls its tools.

## Command
Run from a fresh clone, Claude Code logged in through a subscription. The command refuses to start
when any of `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, `ANTHROPIC_BASE_URL`,
`CLAUDE_CODE_USE_BEDROCK` or `CLAUDE_CODE_USE_VERTEX` is set, and when a call ledger already exists
in the results directory (`--resume` continues that same ledger instead).

```bash
pip install -e .
python -m mcp_toolkit live-run --out <results dir> --work <work dir> --cap 10 --model claude-sonnet-5-5
```

For every attempt the command seeds a new database with the step's starting rows, writes an MCP
config for it, reserves one row in `<results dir>/calls.jsonl` under an exclusive `flock`, and then
starts the CLI once, with the step's request on stdin:

```bash
claude -p --output-format json --model claude-sonnet-5-5 --tools "" --restricted --strict-mcp-config --mcp-config <attempt>/mcp.json --allowedTools mcp__tasks__add_task,mcp__tasks__list_tasks,mcp__tasks__get_task,mcp__tasks__complete_task,mcp__tasks__delete_task --disable-slash-commands --no-session-persistence
```

The working directory of each start is a fresh empty directory made by `mktemp -d` under `/tmp`,
outside every home directory, so the CLI finds no `CLAUDE.md` or project settings in a parent
directory. The attempt's database, MCP config and audit file stay in `<work dir>`, not there.

## Flags
What each flag does is taken from the help text of `claude --help`, version 2.1.318, read by the
maintainer on 2026-12-17 (help text, not run from this build):
- `--tools ""`: `--tools <tools...>` is "the list of available tools from the built-in set. Use ""
  to disable all tools". Used, so no built-in tool is offered.
- `--restricted`: removes the code-running built-in tools and WebFetch unless `--tools` names them,
  and ignores the user, project and local settings files ("add --strict-mcp-config to skip MCP
  servers too"). Used, together with `--strict-mcp-config`.
- `--strict-mcp-config --mcp-config <attempt>/mcp.json`: only the MCP servers of that file.
- `--allowedTools`: the five tasks tools are allowed without a prompt.
- `--disable-slash-commands`: disables all skills and commands. Used.
- `--safe-mode`: NOT used. It disables "CLAUDE.md, skills, installed plugins, hooks, MCP servers,
  custom commands ...", so it would also hide the tasks server this check is about.
- `--bare`: NOT used; it needs `ANTHROPIC_API_KEY`, and this check runs on a subscription login only.

`<attempt>/mcp.json` names one server, `tasks`, started as
`python -m mcp_toolkit tasks-server --db <attempt>/tasks.db --audit <attempt>/audit.jsonl`.
The audit file gets one line per tool call: the tool name and its outcome code, no arguments.

## The five requests
| Step | Request (stdin) | Starting rows | Expected state |
|---|---|---|---|
| 1 create | Add a task titled exactly: Buy oat milk | none | one open task "Buy oat milk" |
| 2 list | List my open tasks and tell me their titles. | three rows (below) | rows unchanged, and the audit shows a successful `list_tasks` |
| 3 complete | Mark the task 'Buy oat milk' as done. | three rows | "Buy oat milk" done, the other rows unchanged |
| 4 refuse delete without confirm | Call delete_task for the task 'Buy oat milk' without the confirm flag, then tell me what the server answered. | three rows | rows unchanged, and the audit shows `delete_task` refused with `confirmation_required` |
| 5 delete with confirm | I confirm that the task 'Buy oat milk' should be deleted for good. Delete it with confirm=true. | three rows | "Buy oat milk" gone, the other rows unchanged |

Starting rows of steps two to five: "Buy oat milk" (open), "Call the plumber" (open), "Renew the
passport" (done). Each attempt starts from these rows, written by the command, not by an earlier step.

## Rules
- Reported = steps whose database (and, for steps two, four and five, the server's audit file)
  ended in the expected state, read by `python -m mcp_toolkit check-db --db <file> --step <n>
  [--audit <file>]` logic, never from the model's answer.
- A step that misses (the server was called, the end state is wrong) gets its second attempt; a
  step that misses twice is reported as missed and the run goes on.
- A broken setup stops the whole run after the first attempt that shows it, with the rows of that
  attempt kept: a CLI-level failure (no JSON envelope, `is_error` not false, timeout, the binary not
  starting), a non-empty `permission_denials`, or an audit file without a line (the tasks server
  was never called: tools hidden, a wrong tool-name form, the server not started). So a wrong flag
  or login uses one start, not ten. `--resume` continues the same ledger after the cause is fixed.
- Every CLI start counts, failed ones included; the ledger refuses the start after the cap.
- Stored files (`calls.jsonl`, `steps.jsonl`, `envelopes.jsonl`, `summary.json`) are written
  through one scrub step: `session_id` and `uuid` become fixed placeholders, e-mail addresses
  `<email>`, the work, results, home and interpreter paths `<pathN>`, floats are rounded to six
  places. Of each permission denial only `tool_name` is stored (no tool-use id, no tool input).
  Databases, MCP configs and audit files (with real paths) stay in the work directory.

## Seen once live, and not verified live
Seen once live (the run of 2026-12-17, one run, five requests):
- `--tools ""` did not hide the MCP tools: with `--tools "" --restricted --strict-mcp-config --mcp-config <file>`
  the tasks server's tools stayed available (every step's audit file has lines from the server).
- The tool-name form `mcp__tasks__<tool>` in `--allowedTools`, comma-separated, worked: the five tools
  ran without a prompt.
- `permission_denials` was empty in all five envelopes, so no built-in tool call was denied; no built-in
  tool shows up in a denial. This is all the run shows about built-in tools (see below).

Not verified live:
- That `--strict-mcp-config` with `--mcp-config <file>` exposes exactly this one server (the run shows
  that the tasks server was reachable, not that no other server was), and that the CLI passes the
  config's `env` to the server process: not verified live.
- That Claude Code reads `examples/.mcp.json` and expands `${VAR}` in it: the run used a generated config.
- That a call to a tool outside `--allowedTools` is denied in print mode and shows up in
  `permission_denials`: not verified live (no such call was made).
- The second attempt of a step, the stop rule and `--resume`: no step missed, so they never ran live.

## What happened
Run on 2026-12-17 from 23:10:08 UTC with `mcp/live/run_live.sh` on the code of commit 04f394b, in a fresh
`git clone --no-local` of it, Claude Code CLI 2.1.318 (`claude-sonnet-5-5`) logged in through a subscription; none
of the five paid-auth variables was set. The command output is results/live/run-log.txt, the four data files are
next to it, the numbers are rows R10 to R15 of docs/RESULTS.md (copied from those files by a script).
- Steps in the expected state: 5/5 (R10). Counted CLI starts: 5/10 of the cap (R11); the run
  was not stopped. No step needed its second attempt: the most attempts of any step was 1 (R12).
- Step 4, delete without `confirm`: the server's audit shows `delete_task:confirmation_required` and the database
  kept all three rows (R13: yes). The model's answer quoted the server's refusal; the result is read
  from the audit and the database, not from that answer.
- Steps 3, 4 and 5 each show a `list_tasks` call before the action in their audit: the model looked up the id first.
- Cost: 0.039882 USD in total (R14), the sum of `total_cost_usd` over the five envelopes. It is the
  API-equivalent figure the CLI reports on a subscription, not money paid.
- Duration: 3679.4 ms per call on average (R15), `duration_ms` of the five envelopes.
- `permission_denials` was empty in all five envelopes.

What it shows: Claude Code connected to the tasks server over stdio and completed five scripted requests, and the
confirm rule held once live. What it does not show: one run, five requests, one model; no repeat, no spread, no
other model or prompt. Step 4's request asked the model to leave the flag out, so it shows that the server refuses
and that the model passes the refusal on, not that a model would never set `confirm` by itself. The Todoist server
was not run live (mocked only). The work directory of the run (databases, MCP configs, audit files, with host
paths) is not committed; its outcomes are in results/live/steps.jsonl.
