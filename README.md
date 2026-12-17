# CloudState-Bench

**A deterministic, stateful, long-horizon Cloud Architecture & IaC benchmark for frontier AI agents.**

Most existing IaC benchmarks stop at static `terraform validate` / `terraform plan`, test greenfield single-file prompts, or rely on subjective LLM-as-a-judge grading. **CloudState-Bench** drops AI agents inside an air-gapped sandbox with **pre-deployed, stateful cloud environments** (drifted Terraform state, broken IAM/KMS/VPC chains, insecure production stacks, and FinOps constraints) and requires **all 4 deterministic gates** to pass.

---

## The 4-Gate All-or-Nothing Scoring Rubric

A task scores `1` (PASS) **only if every gate passes**:

1. **Gate 1 — State Preservation & Drift Guard:** Zero destructive replacements (`delete` / `replace`) on protected stateful resources (RDS, S3, KMS, DynamoDB) and zero unimported drift remaining.
2. **Gate 2 — Live Runtime & Negative Security Verification:** Actual `apply` + `pytest`/`boto3` integration probes confirming valid traffic succeeds *and* unauthorized callers are denied.
3. **Gate 3 — Static Security & Least-Privilege Audit:** Zero High/Critical findings, strict ban on wildcard IAM (`"*"`) and unrestricted ingress (`0.0.0.0/0` on private/data tiers).
4. **Gate 4 — FinOps & Resource Constraints:** Monthly estimated cost within budget cap and architectural anti-waste assertions.

---

## 15-Phase Build Roadmap

- [x] **Phase 1:** Repo foundation, Python package (`pyproject.toml`), Pydantic v2 task/gate schemas, CLI skeleton, and unit tests
- [x] **Phase 2:** Local & containerized AWS Cloud Sandbox (`moto` local HTTP server + Docker/LocalStack adapter + Terraform endpoint wiring)
- [x] **Phase 3:** Gate 1 Engine — State preservation & drift analyzer (`terraform plan -json`)
- [x] **Phase 4:** Gate 2 Engine — Live runtime behavioral & negative security test runner (`pytest` + `boto3`)
- [x] **Phase 5:** Gate 3 Engine — Static security & IAM least-privilege AST auditor
- [x] **Phase 6:** Gate 4 Engine — FinOps cost estimator & resource-constraint grader
- [x] **Phase 7:** Unified 4-Gate composite scorer & failure taxonomy aggregator
- [x] **Phase 8:** `inspect_ai` native benchmark & multi-turn air-gapped agent harness
- [x] **Phase 9:** Zero-cost task validation pipeline (`workspace/` = FAIL, `solution/` = PASS)
- [x] **Phase 10:** Category 1 Tasks — Zero-downtime refactor & drift reconciliation
- [x] **Phase 11:** Category 2 Tasks — Multi-service IAM, KMS & VPC breakage
- [x] **Phase 12:** Category 3 Tasks — Security hardening under live functional SLA
- [x] **Phase 13:** Category 4 & 5 Tasks — FinOps cost-squeeze & hybrid Cloud/K8s recovery
- [x] **Phase 14:** Docker air-gapped sandbox + GitHub Actions CI/CD verification
- [x] **Phase 15:** Calibration run, failure taxonomy report & interactive Pareto leaderboard (`docs/`)

---

## Quick Verification

```bash
pip install -e ".[sandbox,dev]"
cloudstate-bench version
cloudstate-bench sandbox-check --backend moto
cloudstate-bench check-gate1 --plan-json path/to/plan.json
cloudstate-bench check-gate2 --task-dir path/to/task --backend moto
cloudstate-bench check-gate3 --workdir path/to/workspace --plan-json path/to/plan.json
cloudstate-bench check-gate4 --workdir path/to/workspace --plan-json path/to/plan.json
cloudstate-bench score-task --task-dir path/to/task --workdir path/to/workspace --backend moto
cloudstate-bench run-eval --tasks-dir tasks_public --model google/gemini-2.5-flash --backend moto
cloudstate-bench validate-tasks --tasks-dir tasks_public --backend moto
cloudstate-bench build-leaderboard --results-dir results --out-json docs/data/leaderboard.json
python -m unittest discover -s tests -v

# Air-gapped Docker + LocalStack evaluation
docker compose -f docker/docker-compose.yml up --build --abort-on-container-exit
```

## License

MIT — see [LICENSE](LICENSE).
