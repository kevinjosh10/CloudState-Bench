## Summary

Describe the model evaluation run, new benchmark task, or harness improvement.

## Type of Change

- [ ] Frontier / Open-Weight Model Evaluation Run (`results/` + `docs/data/leaderboard.json`)
- [ ] New Benchmark Task (`tasks_public/`)
- [ ] Scorer / Sandbox / Harness Enhancement

## Verification Checklist

- [ ] `cloudstate-bench validate-schemas --tasks-dir tasks_public` passes with 0 failures
- [ ] `python -m unittest discover -s tests -v` passes all tests
- [ ] `ruff check --select F,B,I --ignore B008 src tests tasks_public` passes with 0 errors
- [ ] For new tasks: `cloudstate-bench validate-tasks --tasks-dir tasks_public --task-id <id>` confirms `workspace=FAIL` and `solution=PASS`
- [ ] For model runs: `results/<model>.json` includes full 4-gate breakdown, token usage, and cost
