# Live check (part two) - plan, not run yet

Claude Code connected to the tasks server over stdio, five scripted requests, two attempts allowed
per request, a hard cap of ten counted `claude` starts. Nothing below has run yet: the commands are
tested as written against a fake `claude` (tests/contract/test_live.py), which reads the MCP config,
starts the tasks server over real stdio and calls its tools.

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
starts the CLI once, with the step's request on stdin and a fresh empty working directory:

```bash
claude -p --output-format json --model claude-sonnet-5-5 --mcp-config <attempt>/mcp.json --strict-mcp-config --allowedTools mcp__tasks__add_task,mcp__tasks__list_tasks,mcp__tasks__get_task,mcp__tasks__complete_task,mcp__tasks__delete_task --no-session-persistence
```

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
- A step that misses gets its second attempt; a step that misses twice is reported as missed and
  the run goes on.
- A CLI-level failure (no JSON envelope, `is_error` not false, timeout, the binary not starting)
  stops the whole run at once, so a broken flag or login cannot use up the cap.
- Every CLI start counts, failed ones included; the ledger refuses the start after the cap.
- Stored files (`calls.jsonl`, `steps.jsonl`, `envelopes.jsonl`, `summary.json`) are written
  through one scrub step: `session_id` and `uuid` become fixed placeholders, e-mail addresses
  `<email>`, the work, results, home and interpreter paths `<pathN>`, floats are rounded to six
  places. Databases and MCP configs (with real paths) stay in the work directory.

## Not verified live
- The tool-name form `mcp__tasks__<tool>` in `--allowedTools` and the comma-separated list: taken
  from the Claude Code naming of MCP tools, not from the SDK wheel; not verified live.
- That `--strict-mcp-config` with `--mcp-config <file>` exposes exactly this one server, and that
  the CLI passes the config's `env` to the server process: not verified live.
- Built-in tools are not switched off (`--tools ""` was left out in case it also hides MCP tools);
  they are not in `--allowedTools`, so a call to one should be denied in print mode and show up in
  `permission_denials`. Not verified live.
