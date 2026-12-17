# Changelog

All notable changes to **CloudState-Bench** are documented in this file.

## [0.1.0] - 2026-12-17

### Added
- **Core Package & Schemas:** Pydantic v2 models (`TaskSpec`, `GateResult`, `TaskEvalResult`) with strict all-or-nothing 4-gate invariants and Typer CLI (`cloudstate-bench`).
- **Isolated AWS Sandboxes:** `MotoSandbox` (pure-Python HTTP server with `/moto-api/reset`), `LocalStackSandbox` (Docker/CI adapter), and `TerraformRunner` with 21-service endpoint overrides.
- **4 Deterministic Grading Gates:**
  - Gate 1 (`gate1_state.py`): State preservation, anti-replace, physical ID/ARN tracking, and drift analysis.
  - Gate 2 (`gate2_runtime.py` + `runtime_helpers.py`): Live `pytest` + `boto3` runner, JUnit XML parser, zero-skip enforcement, and live IAM policy evaluator (`assert_role_allows` / `assert_role_denies`).
  - Gate 3 (`gate3_security.py`): IAM AST wildcard/principal auditor, network ingress/encryption checks, and Checkov integration.
  - Gate 4 (`gate4_finops.py`): Offline deterministic AWS monthly pricing estimator, Infracost adapter, and banned/required resource checks.
- **Evaluation Harnesses:** Path-jailed `AgentWorkspace`, OpenAI-compatible multi-turn runner (`run_openai_compat_task`) tracking prompt/completion/total tokens and cost, and native `inspect_ai` task (`build_inspect_task`).
- **Zero-Cost Validator & Leaderboard:** `validate-tasks` (`workspace/` = FAIL, `solution/` = PASS), `build-leaderboard`, interactive Chart.js Pareto site (`docs/index.html`), and 12 public tasks across 5 categories (`tasks_public/`).
- **Container & CI Infrastructure:** Air-gapped `docker/Dockerfile` + `docker/docker-compose.yml` (`internal: true`) and GitHub Actions CI (`.github/workflows/ci.yml`).
