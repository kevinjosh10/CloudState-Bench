# AGENTS.md

Instructions for AI coding and evaluation agents working in **CloudState-Bench**.

## Repository Layout
- `src/cloudstate_bench/` — Core benchmark package, CLI (`cli.py`), 4-gate scorers (`gates/`), sandbox backends (`sandbox/`), agent tools (`agent_tools.py`), eval harness (`eval_harness.py`), zero-cost validator (`validator.py`), and leaderboard generator (`leaderboard.py`).
- `tasks_public/` — 12 reproducible public benchmark tasks (`01`–`12`) across 5 categories.
- `tasks_private/` — Held-out split directory (anti-contamination).
- `tests/` — Unit and live-Moto integration test suite (`54` tests).
- `docs/` — GitHub Pages Pareto leaderboard (`index.html`, `data/leaderboard.json`).

## Non-Negotiable Rules
1. Never introduce subjective LLM-as-a-judge scoring; all 4 gates must remain 100% deterministic.
2. Never add hidden naming traps in tasks; state all expected outputs and constraints in `prompt.md`.
3. Every new or modified task must pass:
   - `cloudstate-bench validate-schemas --tasks-dir tasks_public`
   - `cloudstate-bench validate-tasks --tasks-dir tasks_public --task-id <id> --backend moto`
4. Run lint and tests before committing:
   - `ruff check --select F,B,I --ignore B008 src tests tasks_public`
   - `python -m unittest discover -s tests -v`
