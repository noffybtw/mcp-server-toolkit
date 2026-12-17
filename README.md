# mcp-server-toolkit - a small toolkit for safe MCP servers, two servers built with it, and a contract harness

## What it does
A tool server for an AI assistant gets bad arguments, risky requests and a flaky upstream API. This
toolkit gives tool authors input validation, clear errors that never leak internals, pagination,
bounded upstream retry and a "confirm before a destructive action" rule. It ships a local tasks
server (SQLite) and a Todoist server, both meant to connect to Claude Code or any MCP client over
stdio (tested with the SDK's own client; live numbers: part two, not run yet), and a harness that lists and calls every tool through a real MCP client session.

## Architecture
```mermaid
flowchart LR
  CC[Claude Code or any MCP client] <-->|stdio| S[server built with toolkit]
  S --> VAL[input validation, pydantic]
  VAL --> POL[policy: read-only vs destructive, confirm flag]
  POL --> T1[tasks server: SQLite, parameterised SQL]
  POL --> T2[todoist server: HTTP client, retry on 429/5xx]
  S --> ERR[error mapping: user-fixable vs internal]
  H[contract harness: in-memory client] --> S
```
`toolkit/registry.py` is the one call path every tool goes through: `validation.py` checks the
arguments against a pydantic model (unknown fields refused, errors name fields, never values),
`policy.py` refuses a destructive call without `confirm=true`, the handler runs, its result is
checked against the output model, and `errors.py` turns any failure into a user-fixable message or a
fixed internal-error text with a reference. `lint.py` refuses to register a tool whose metadata holds
instruction-like text. `retry.py` (full jitter, Retry-After, one deadline, injected clock) and
`pagination.py` (signed cursors, a bounded page walker) serve the Todoist client. No LLM runs inside
this repo; the model is whatever client connects. Tool reference: [docs/TOOLS.md](docs/TOOLS.md)
(generated from the schemas). What the servers refuse: [docs/SECURITY.md](docs/SECURITY.md).

## Key decisions
| Decision | Options considered | Why this one | Trade-off |
|---|---|---|---|
| Build on the SDK's low-level `Server` with one shared call path | `MCPServer` decorators | the toolkit owns schemas, validation messages, policy and error mapping; `MCPServer` returns pydantic's error text, which echoes input values | more code than a decorator per tool |
| Every tool declares read-only and destructive; destructive needs a strict boolean `confirm` | trust the model; ask in the description | the check runs before the handler and is enforced when the server starts | a model can still set the flag itself; the client's own confirmation is the real guard |
| Errors are user-fixable (code + what to change) or one internal text with a reference | pass exception text through | no traceback, SQL, path or upstream body reaches the model; the log keeps the details | debugging needs the server log |
| Parameterised SQL only, keyset pages, signed cursors | offsets; plain cursors | injection is impossible by construction; cursors cannot be forged or reused across filters | a cursor dies with the server process |
| Bounded retry: three attempts, full jitter, one deadline, long Retry-After gives up at once | retry until it works; no retry | a throttled upstream gives a "retry later" error instead of a stall or a loop | some calls that would pass after a long wait are refused |
| Tool-poisoning lint at registration | no check; a model-based check | cheap, deterministic, runs in the tests | a pattern list only catches known shapes |
| Todoist client from the public API reference, tested on mocked HTTP | a live account | no account or token needed; shapes follow the documented schemas | mocked only, never run against the live API |

## How quality is checked
- Tests: unit (validation, policy, errors, retry, pagination, lint, registry), contract (both servers through the SDK's in-memory client session in both session modes, the tasks server over real stdio, the Todoist client on mocked HTTP with docs-based fixtures, the live-check machinery against fakes) and hypothesis properties; run with `pytest`: 193 [R9] tests passed on the code commit
- Bad samples (tests/unit/test_bad_samples.py): (a) the title `'); DROP TABLE tasks;--` is stored as text and the table still exists, with more injection strings in tests/bad_samples/sql_titles.json; (b) `delete_task` without `confirm=true` is refused with a clear message and the row stays; (c) three `429` answers from Todoist become a `retry_later` error, not a stack trace and not an endless loop; (d) instruction-like tool text (tests/bad_samples/poisoned_tools.json, one sample per lint rule) fails the lint and cannot be registered; 27/27 [R8] bad-sample tests passed (table: results/20261217-fix-bad-samples/table.md)
- Properties (hypothesis): any string as a task title round-trips and never changes another row (database and tool level); retries never pass the attempt bound or the deadline
- Contract: every tool of both servers is listed and called; schemas, annotations and every result's shape are checked; `python -m mcp_toolkit demo` gave 19/19 [R6] calls with the expected outcome on the tasks server and 13/13 [R7] on the Todoist server (against the in-memory fake)
- Eval: no eval: the repo makes no claim about model answers
- Cost and latency: no live run yet; live numbers: part two, not run yet ([docs/LIVE.md](docs/LIVE.md))
- CI: GitHub Actions, lint and tests, offline, no secrets

## Failure modes and limits
- Nothing ran live yet: no Claude Code client was connected from this build. The live check (five scripted requests, two attempts each, a cap of ten counted CLI starts) is prepared and tested only against a fake `claude`. Not verified live (docs/LIVE.md): the MCP tool-name form in `--allowedTools`; whether `--strict-mcp-config` exposes exactly the one server; whether the CLI passes the config's environment to the server; that built-in tools are denied in print mode; whether `--tools ""` also hides MCP tools (if it does, the run stops after one start); that Claude Code reads `examples/.mcp.json` and expands `${VAR}` in it.
- A Todoist create, close or delete that times out after sending, loses its connection or gets a server error is not sent again: it may have been applied, so the tool answers `outcome_unknown` and the caller checks the task list before calling again. Reads are retried.
- The Todoist server is mocked only, never run against the live API: fixtures are docs-based (Todoist API v1 docs fetched 2026-12-17), not captured, with invented values. The docs do not say that task endpoints answer `429` or send a Retry-After; both are assumptions (docs/DECISIONS.md). A Retry-After is read as seconds only.
- The lint is a pattern list, not a full defence: a reworded instruction passes, and it checks only these servers' own tools.
- `confirm=true` shows that the model set the flag, not that a person agreed.
- Task titles and Todoist content go back to the model as data and are not filtered.
- Cursors of the tasks server are valid only within one server process.
- The stdio servers have no authentication; whoever starts the process can use the tools.
- Tests ran on Linux with Python 3.12 only; CI and the pinned action SHAs were not run on a GitHub runner from this build.

## Run it
`pip install -e . && python -m mcp_toolkit demo` (offline: the contract harness over the tasks server and over the Todoist server backed by an in-memory fake; prints every call and where the output went). Connect a client (live numbers: part two, not run yet): copy [examples/.mcp.json](examples/.mcp.json) into a project, then `python -m mcp_toolkit tasks-server --db tasks.db` is what the client starts; the Todoist entry reads `TODOIST_API_TOKEN` from the environment. Regenerate the tool reference: `python -m mcp_toolkit tools-doc --write`.

## Stack
- mcp - the protocol: low-level server, stdio transport, in-process client for the harness
- pydantic - tool input and output models and their JSON schemas
- httpx - the Todoist client (mockable with respx)
- jsonschema - the harness checks results against the declared output schemas
- anyio - async runner for servers, harness and clock
- pytest, pytest-socket, respx, hypothesis, ruff - dev only (tests offline by force, mocked HTTP, properties, lint and format)

## How this was built
Designed and reviewed by Yaroslav Kostyk; code written with Claude Code agents under review (see commit trailers).

## License
MIT
