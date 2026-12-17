# Contributing to CloudState-Bench

We welcome new **public tasks**, **agent harnesses**, and **verified frontier model runs**!

## 1. Adding a Frontier Model Evaluation Run
1. Run the full suite in an isolated sandbox:
   ```bash
   cloudstate-bench run-eval \
     --tasks-dir tasks_public \
     --model <provider/model-id> \
     --out-json results/<model_slug>.json
   ```
2. Rebuild the leaderboard artifacts:
   ```bash
   cloudstate-bench build-leaderboard \
     --results-dir results \
     --out-json docs/data/leaderboard.json \
     --out-md results/LEADERBOARD.md
   ```
3. Open a PR with `results/<model_slug>.json` and updated `docs/data/leaderboard.json`.

## 2. Authoring a New Benchmark Task
Every task must test a real-world **stateful, behavioral, security, or FinOps** failure mode and follow these rules:
- **Zero hidden naming traps:** State all required resource outputs, tags, and behavioral contracts explicitly in `prompt.md`.
- **100% deterministic grading:** No LLM-as-a-judge. Gate 2 tests must include both positive functional checks and negative security assertions (`assert_role_denies` / `assert_access_denied`).
- **Zero-cost validation:** Every task must pass `validate-tasks` (`workspace/` = FAIL, `solution/` = PASS):
  ```bash
  cloudstate-bench validate-schemas --tasks-dir tasks_public
  cloudstate-bench validate-tasks --tasks-dir tasks_public --task-id <your_task_id> --backend moto
  ```
- **Clean lint & tests:**
  ```bash
  python -m unittest discover -s tests -v
  ```
