# Results
Every number in README.md comes from a row below. Raw output of each run is in results/<run-id>/.

| ID | Metric | Value | Unit | Command | Date (UTC) | Environment | Commit | Raw |
|----|--------|-------|------|---------|------------|-------------|--------|-----|
| R1 | tests passed | 149 | tests | `pytest -p no:cacheprovider` | 2026-12-17 | E1 | eb8f264 | results/20261217-tests/pytest.txt |
| R2 | tool calls with the expected outcome, tasks server, contract harness through the SDK's in-memory client session | 19/19 | calls | `python -m mcp_toolkit demo` | 2026-12-17 | E1 | eb8f264 | results/20261217-contract/demo.txt |
| R3 | tool calls with the expected outcome, Todoist server against the in-memory fake Todoist, same harness | 13/13 | calls | `python -m mcp_toolkit demo` | 2026-12-17 | E1 | eb8f264 | results/20261217-contract/demo.txt |
| R4 | bad-sample tests passed (table: results/20261217-bad-samples/table.md) | 27/27 | tests | `pytest -p no:cacheprovider -v -v -k "test_bad_sample_" tests/unit/test_bad_samples.py` | 2026-12-17 | E1 | eb8f264 | results/20261217-bad-samples/pytest-v.txt |

All four rows ran in a fresh `git clone --no-local` of the code commit, as a separate sandbox user, in a venv
installed offline from a local wheel directory. R2 and R3 are offline: no LLM, no network, the Todoist server talks
to an in-memory fake built from the documented response shapes. The bad-sample table lists each test and its result.

Live numbers: part two, not run yet (docs/LIVE.md).

## Environments
E1: Linux x86_64, 6 vCPU, 11 GB RAM, Python 3.12.3, deps from requirements.lock; no LLM call, no network

## Live-call budget
Cap for this repo: 10 calls (counted claude starts of the live check). Used: 0 (run ids: none; part two not run yet). Provider: `claude -p --model claude-sonnet-5-5 --output-format json`, subscription.
Calls that failed or were retried count toward the cap.
