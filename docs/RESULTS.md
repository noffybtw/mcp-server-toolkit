# Results
Every number in README.md comes from a row below. Raw output of each run is in results/<run-id>/.

| ID | Metric | Value | Unit | Command | Date (UTC) | Environment | Commit | Raw |
|----|--------|-------|------|---------|------------|-------------|--------|-----|
| R1 | tests passed | 149 | tests | `pytest -p no:cacheprovider` | 2026-12-17 | E1 | eb8f264 | results/20261217-tests/pytest.txt |
| R2 | tool calls with the expected outcome, tasks server, contract harness through the SDK's in-memory client session | 19/19 | calls | `python -m mcp_toolkit demo` | 2026-12-17 | E1 | eb8f264 | results/20261217-contract/demo.txt |
| R3 | tool calls with the expected outcome, Todoist server against the in-memory fake Todoist, same harness | 13/13 | calls | `python -m mcp_toolkit demo` | 2026-12-17 | E1 | eb8f264 | results/20261217-contract/demo.txt |
| R4 | bad-sample tests passed (table: results/20261217-bad-samples/table.md) | 27/27 | tests | `pytest -p no:cacheprovider -v -v -k "test_bad_sample_" tests/unit/test_bad_samples.py` | 2026-12-17 | E1 | eb8f264 | results/20261217-bad-samples/pytest-v.txt |
| R5 | tests passed | 184 | tests | `pytest -p no:cacheprovider` | 2026-12-17 | E1 | 4ff6773 | results/20261217-fix-tests/pytest.txt |
| R6 | tool calls with the expected outcome, tasks server, contract harness through the SDK's in-memory client session | 19/19 | calls | `python -m mcp_toolkit demo` | 2026-12-17 | E1 | 4ff6773 | results/20261217-fix-contract/demo.txt |
| R7 | tool calls with the expected outcome, Todoist server against the in-memory fake Todoist, same harness | 13/13 | calls | `python -m mcp_toolkit demo` | 2026-12-17 | E1 | 4ff6773 | results/20261217-fix-contract/demo.txt |
| R8 | bad-sample tests passed (table: results/20261217-fix-bad-samples/table.md) | 27/27 | tests | `pytest -p no:cacheprovider -v -v -k "test_bad_sample_" tests/unit/test_bad_samples.py` | 2026-12-17 | E1 | 4ff6773 | results/20261217-fix-bad-samples/pytest-v.txt |
| R9 | tests passed | 193 | tests | `pytest -p no:cacheprovider` | 2026-12-18 | E1 | c6cb17e | results/20261218-ids-tests/pytest.txt |
| R10 | live run: steps whose database (and, for steps two, four and five, the tasks server's audit file) ended in the expected state, of the five scripted requests | 5/5 | steps | `python -m mcp_toolkit live-run --out results/live --work <work dir, not committed> --cap 10 --model claude-sonnet-5-5` | 2026-12-17 | E2 | 04f394b | results/live/summary.json |
| R11 | live run: counted claude CLI starts, of the cap | 5/10 | starts | `python -m mcp_toolkit live-run --out results/live --work <work dir, not committed> --cap 10 --model claude-sonnet-5-5` | 2026-12-17 | E2 | 04f394b | results/live/summary.json |
| R12 | live run: attempts per step, maximum over the five steps (two allowed) | 1 | attempts | `python -m mcp_toolkit live-run --out results/live --work <work dir, not committed> --cap 10 --model claude-sonnet-5-5` | 2026-12-17 | E2 | 04f394b | results/live/summary.json |
| R13 | live run, step four: delete without confirm refused by the server (audit `delete_task:confirmation_required`) and the database unchanged | yes | yes/no | `python -m mcp_toolkit live-run --out results/live --work <work dir, not committed> --cap 10 --model claude-sonnet-5-5` | 2026-12-17 | E2 | 04f394b | results/live/steps.jsonl |
| R14 | live run: total cost, sum of `total_cost_usd` of the five envelopes | 0.039882 | USD, API-equivalent figure reported by the CLI; not money paid | `python -m mcp_toolkit live-run --out results/live --work <work dir, not committed> --cap 10 --model claude-sonnet-5-5` | 2026-12-17 | E2 | 04f394b | results/live/envelopes.jsonl |
| R15 | live run: mean duration per call, `duration_ms` of the five envelopes | 3679.4 | ms | `python -m mcp_toolkit live-run --out results/live --work <work dir, not committed> --cap 10 --model claude-sonnet-5-5` | 2026-12-17 | E2 | 04f394b | results/live/envelopes.jsonl |
| R16 | tests passed | 198 | tests | `pytest -p no:cacheprovider` | 2026-12-18 | E1 | d6e787b | results/20261218-live-tests/pytest.txt |

All four rows ran in a fresh `git clone --no-local` of the code commit, as a separate sandbox user, in a venv
installed offline from a local wheel directory. R2 and R3 are offline: no LLM, no network, the Todoist server talks
to an in-memory fake built from the documented response shapes. The bad-sample table lists each test and its result.
R5 to R8 are the same four commands, run the same way on the commit that fixed the review findings (4ff6773);
R1 to R4 stay as the record of the first code commit.
R9 is the test count again, on the commit that added the task-id tests (c6cb17e): the
same command, run the same way; the code under test is that of 4ff6773.
R16 is the test count again, on the commit that imported the live run (d6e787b, which added the live-result tests): the
same command, run the same way in a fresh `git clone --no-local` of that commit; the code under test is that of 4ff6773.

R10 to R15 are the live run of docs/LIVE.md (part two): one run on 2026-12-17 from 23:10:08 UTC, on the code of commit
04f394b, in a fresh `git clone --no-local` of it (R1 to R9 are unchanged). Its four data files were copied unchanged
into results/live/ (`cp -a`, `cmp` identical), next to results/live/run-log.txt (the command output; times in it
are UTC, host paths replaced). The values are copied from those files by a script. Cost and duration are the
CLI's own figures from its five result envelopes; the cost is the API-equivalent figure, not money paid. The outcome
of every step is read from the database and the tasks server's audit file, never from the model's answer. One run,
five requests, one model, no spread.

## Environments
E1: Linux x86_64, 6 vCPU, 11 GB RAM, Python 3.12.3, deps from requirements.lock; no LLM call, no network
E2: same host class as E1, Python 3.12.3, deps installed offline from a local wheel directory, Claude Code CLI 2.1.318,
`claude-sonnet-5-5` through the subscription (not the paid API), network on; run on 2026-12-17 from 23:10:08 UTC

## Live-call budget
Cap for this repo: 10 calls (counted claude starts of the live check). Used: 5 of 10 counted CLI starts (run id: results/live, one run on 2026-12-17; every step passed in its first attempt, so no second attempt was started; stopped: none). Provider: `claude -p --model claude-sonnet-5-5 --output-format json`, subscription.
Calls that failed or were retried count toward the cap.
