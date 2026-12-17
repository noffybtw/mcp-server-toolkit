# Decisions

## SDK: `mcp` 2.3.0, low-level `Server`
The servers are built on `mcp.server.Server` (the low-level server), not on `MCPServer`. In 2.x
`FastMCP` is gone (`mcp/server/fastmcp.py` only raises an error pointing at `MCPServer`).
`MCPServer` builds the input schema from the function signature and, on bad arguments, returns
pydantic's own error text, which echoes the input values. The low-level server lets the toolkit own
the schema (pydantic models with unknown fields forbidden), the validation messages (field names
only), the policy check and the error mapping, in one `call` path that every tool shares.

## Tests use the SDK's in-process `Client`
`mcp.Client(server)` with `mode="legacy"` runs the initialize handshake and JSON-RPC framing over
in-memory streams (`InMemoryTransport`); `mode="auto"` uses the 2026-07-28 direct dispatch for an
in-process server. The contract harness runs in both. One test also starts the tasks server as a
subprocess over real stdio, the way `examples/.mcp.json` does. The SDK client also checks every
successful result against the tool's output schema; the harness checks it again with `jsonschema`
and adds the error-envelope rules.

## Dependencies
- `mcp` - the protocol (server, stdio transport, client for the harness).
- `pydantic` - tool input and output models, JSON schemas.
- `httpx` - the Todoist client. The SDK itself depends on `httpx2`; `respx` mocks `httpx` only,
  so the Todoist client stays on `httpx` to be testable with mocked HTTP.
- `jsonschema` - the harness validates results against the declared output schemas (also an SDK
  dependency, declared because the harness imports it).
- `anyio` - async runner for the servers, the harness and the injected clock's real sleep.
- Dev: `pytest`, `pytest-socket`, `respx`, `hypothesis`, `ruff`.

## Offline tests and unix sockets
`pytest-socket` runs with `--disable-socket --allow-unix-socket`: the asyncio event loop needs a
local socket pair for its self-pipe, while every network socket stays blocked.

## Retry policy
Three attempts, full jitter (uniform in zero to `min(8 s, 0.5 s * 2^n)`), a deadline of twenty
seconds per tool call, a Retry-After above thirty seconds or past the deadline ends the call at once
with `retry_later` instead of waiting. The deadline bounds the call: each attempt gets the time left
until it, and the Todoist client cuts its request timeout (fifteen seconds) to that time and cancels
a request that runs past it. Not retried: every other `4xx`.

Reads (`GET`) are retried on `429`, `5xx`, timeouts and connection errors. Writes (`POST` for create
and close, `DELETE`) are retried only on `429` and on connect errors and connect timeouts, where
the request never reached Todoist. After a read timeout, a broken connection or a `5xx` a write may
have been applied: a second create makes a duplicate task, a second close moves a recurring task
one more occurrence on, and the docs offer no request id that makes a retry safe (Todoist ignores
`X-Request-Id`). Such a write ends with `outcome_unknown`, a user-fixable error that says the call
may have been applied and to check the task list before calling again.

### Assumptions about Todoist (not in the saved docs)
The Todoist API v1 docs saved on 2026-12-17 (tasks, pagination, request limits, authorization,
introduction, OpenAPI file) were the only source. They do not state:
- that the task endpoints answer `429` when rate limited (the OpenAPI file lists `429` only for
  template and import endpoints; the request-limits page gives sync limits per fifteen minutes);
- that a `429` or `5xx` carries a `Retry-After` header, or in which form (the authorization page
  shows `Retry-After: 3`, in seconds, on a `401`, and says not to retry the same invalid token);
- the maximum length of a task's content.
So: `429` and `5xx` are treated as retryable, a Retry-After is read as seconds only (an HTTP date
is ignored and the jitter is used), and content is capped at five hundred characters by this server.
A `401` is never retried.

## Cursors
The tasks server pages by id (`id > last seen`), so a page stays stable while tasks are added. The
cursor is `base64url(position, digest of the filters)` plus an HMAC with a random key per process:
the client cannot forge or edit it, and a cursor from another process or filter is refused. The
Todoist server passes Todoist's own cursor through unchanged, checked against the documented
pattern, as the docs require.

## Confirm flag
A destructive tool must take `confirm` as a strict boolean that defaults to false, and the check
runs before the handler. It is a speed bump for the model, not proof of consent (docs/SECURITY.md).

## Live check design
Each attempt of the live check starts from rows the command writes itself, so a miss in one step
does not decide the next one. The outcome is read from the database and from the server's own audit
file (tool name and outcome code per call): for "list" an unchanged database alone would also pass
when the model did nothing, and for "refuse delete" the audit shows that the server, not the model,
refused. A broken setup stops the run after the first attempt that shows it (a CLI-level failure,
a non-empty `permission_denials`, or an audit file without a line, meaning the server was never
called), so a wrong flag uses one start, not ten.

The live command limits the model to the tasks server: `--tools ""` (no built-in tools),
`--restricted` (user, project and local settings files ignored), `--strict-mcp-config` with the
attempt's own config, `--disable-slash-commands` (no skills or commands), and a working directory
under `/tmp`, outside every home directory, so no `CLAUDE.md` of a parent directory is read.
`--safe-mode` is not used: by the help text it also disables MCP servers, so it would hide the
tasks server. `--bare` is not used: it needs `ANTHROPIC_API_KEY`. Whether `--tools ""` also hides
MCP tools is not known; if it does, the stop rule ends the run after one start (docs/LIVE.md).

## Module layout
The card's modules are all there. Three more: `toolkit/registry.py` (the shared call path and the
link to the SDK server), `toolkit/lint.py` (tool-poisoning lint) and `harness/fake_todoist.py`
(an in-memory Todoist for the offline demo), plus `live.py` and `tools_doc.py`.
