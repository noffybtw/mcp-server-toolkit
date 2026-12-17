# Security - what the servers refuse and why

The model that calls these tools is not trusted to be careful, and tool metadata and upstream
answers are not trusted to be honest. Each rule below has a test.

| Refused | Why | Error code | Test |
|---|---|---|---|
| A destructive tool call without `confirm=true` (missing, false, or a string such as `"yes"`) | deleting cannot be undone; the flag makes the model ask first | `confirmation_required` / `invalid_arguments` | tests/unit/test_bad_samples.py (bad sample 2) |
| Registering a destructive tool without a strict boolean `confirm` that defaults to false, a read-only tool that is destructive, or `confirm` on a non-destructive tool | the policy is checked when the server starts, not left to each handler | registration error | tests/unit/test_toolkit.py |
| Unknown arguments, wrong types, out-of-range values | a typo must not be dropped silently | `invalid_arguments` (field names only, never the values) | tests/unit/test_toolkit.py |
| Tool metadata with instruction-like text to the model | tool poisoning: hidden instructions in a description are read by the model | registration error | tests/unit/test_bad_samples.py (bad sample 4) |
| A forged, edited or reused cursor | the cursor is signed with a per-process key and bound to the filters | `invalid_cursor` | tests/unit/test_toolkit.py |
| A Todoist id with a `tmp-` prefix, or with characters outside `[0-9A-Za-z_-]` | placeholder ids are not server ids (Todoist docs); no path tricks in the URL | `placeholder_id` / `invalid_arguments` | tests/contract/test_todoist_client.py |
| Retrying forever on `429` / `5xx` | bounded attempts and one deadline; a long Retry-After gives up at once | `retry_later` | tests/unit/test_bad_samples.py (bad sample 3) |
| Sending a Todoist write again after a read timeout, a broken connection or a `5xx` | the first request may have been applied: a duplicate task, or a recurring task closed twice | `outcome_unknown` | tests/contract/test_todoist_client.py |

## What a client never sees
- No traceback, SQL text, file path or exception name: an unexpected failure becomes
  `internal_error` with a random reference; the traceback goes to the server log (stderr).
- No upstream body text: Todoist errors are reported by status code and, when it has the documented
  shape, the `error_tag`.
- No Todoist token: it is read from `TODOIST_API_TOKEN` in the server's environment, sent only in
  the `Authorization` header, and replaced by `<redacted>` in every log line and error text the
  server writes (tests/contract/test_todoist_client.py feeds it back through an upstream body, a
  header and two exception texts).

## SQL
Every statement in `servers/tasks/db.py` is a constant string with `?` parameters. A title such as
`'); DROP TABLE tasks;--` is stored as text (bad sample 1), and a property test stores any string
of one to five hundred characters and reads it back unchanged without touching another row.

## What this does not cover
- The lint is a pattern list. It catches the shapes in `toolkit/lint.py` and nothing else; a
  reworded instruction passes. It runs on this server's own tools; it does not inspect other
  servers a client connects to.
- Task titles and Todoist content are returned to the model as data. A title can itself hold
  instruction-like text; the servers do not filter user data.
- `confirm=true` proves only that the model set the flag, not that a human agreed. A client that
  shows destructive calls to the user (the `destructiveHint` annotation) is the real guard.
- No authentication on the stdio servers: whoever can start the process can use the tools.
