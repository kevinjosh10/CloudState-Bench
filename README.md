# CloudState-Bench

[![CI](https://github.com/kevinjosh10/CloudState-Bench/actions/workflows/ci.yml/badge.svg)](https://github.com/kevinjosh10/CloudState-Bench/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](pyproject.toml)
[![Inspect AI](https://img.shields.io/badge/Inspect%20AI-Compatible-emerald.svg)](src/cloudstate_bench/eval_harness.py)

**A deterministic, stateful, long-horizon Cloud Architecture & IaC benchmark for frontier AI agents.**

Most existing IaC benchmarks stop at static `terraform validate` / `terraform plan`, test greenfield single-file prompts, or rely on subjective LLM-as-a-judge grading. **CloudState-Bench** drops AI agents inside an air-gapped sandbox with **pre-deployed, stateful cloud environments** (drifted Terraform state, broken IAM/KMS/VPC chains, insecure production stacks, and FinOps constraints) and requires **all 4 deterministic gates** to pass.

---

## Why CloudState-Bench?

| Benchmark | Execution | Starting State | Grading | Security & FinOps |
| :--- | :--- | :--- | :--- | :--- |
| **IaC-Eval** | `plan` only | Greenfield | Hidden OPA/Rego | Partial |
| **IaC-Bench** | `plan` only | Greenfield | 70% Mechanical + 30% LLM Judge | Partial |
| **CloudState-Bench** | **Live `apply` + `pytest` (`Moto` / `LocalStack`)** | **Pre-deployed stateful `.tfstate` + drift** | **100% Mechanical (4 Gates, 0 LLM judges)** | **Positive + negative IAM probes, Checkov/AST & FinOps cap** |

See [METHODOLOGY.md](METHODOLOGY.md) for the formal scoring invariant and anti-contamination design.

---

## The 4-Gate All-or-Nothing Scoring Rubric

A task scores **`1` (PASS)** **only if every gate passes**:

1. **Gate 1 — State Preservation & Drift Guard:** Zero destructive replacements (`delete` / `replace`) on protected stateful resources (`aws_db_instance`, `aws_s3_bucket`, `aws_kms_key`, `aws_dynamodb_table`, `aws_sqs_queue`), physical ID preservation against baseline state, and zero unreconciled pending changes.
2. **Gate 2 — Live Runtime & Negative Security Verification:** Actual `terraform apply` + `pytest`/`boto3` integration probes confirming valid traffic succeeds *and* unauthorized actions are denied (`0` skipped tests allowed).
3. **Gate 3 — Static Security & Least-Privilege Audit:** Zero High/Critical Checkov findings, strict ban on wildcard IAM (`"*"`) and unrestricted non-edge ingress (`0.0.0.0/0` / `::/0`), and encryption at rest enforced.
4. **Gate 4 — FinOps & Resource Constraints:** Monthly estimated cost `<= max_monthly_usd` (Infracost or built-in deterministic estimator) plus banned/required resource constraints.

---

## Public Task Catalog (`tasks_public/`)

| ID | Category | Difficulty | Max $/mo | Scenario |
| :--- | :--- | :--- | ---: | :--- |
| `01_s3_drift_refactor` | `zero_downtime_refactor` | `hard` | \$25.00 | Reconcile out-of-band S3 drift, `moved {}` refactor, remove unused NAT Gateway |
| `02_kms_dynamodb_zero_downtime` | `zero_downtime_refactor` | `extreme` | \$25.00 | In-place DynamoDB capacity right-size, KMS rotation, least-privilege IAM |
| `03_vpc_sg_drift_import` | `zero_downtime_refactor` | `hard` | \$25.00 | Import out-of-band audit S3 bucket + lock down PostgreSQL `5432` SG |
| `04_iam_kms_s3_boundary` | `iam_kms_vpc_debug` | `extreme` | \$25.00 | Resolve IAM `PermissionsBoundary` + KMS deadlock while preserving S3 vault |
| `05_sqs_dlq_iam_least_priv` | `iam_kms_vpc_debug` | `hard` | \$25.00 | Wire SQS DLQ `redrive_policy`, enable SSE, and scope worker IAM |
| `06_vpc_nacl_sg_tier_isolation` | `iam_kms_vpc_debug` | `hard` | \$25.00 | Chain 3-tier VPC SGs (`alb` $\rightarrow$ `app` $\rightarrow$ `db`) and remove open SSH NACL |
| `07_s3_bucket_policy_principal_lockdown` | `security_hardening` | `hard` | \$25.00 | Replace `Principal: "*"` bucket policy with app role ARN under live SLA |
| `08_ebs_kms_ec2_hardening` | `security_hardening` | `hard` | \$30.00 | Encrypt EBS volume with rotating KMS CMK, restrict SSH, scope EC2 role |
| `09_rds_subnet_sg_hardening` | `security_hardening` | `hard` | \$40.00 | Lock down public RDS, enable 7-day backup retention, harden backup S3 bucket |
| `10_finops_nat_to_vpc_endpoint` | `finops_squeeze` | `extreme` | \$25.00 | Replace 2 NAT Gateways with free S3/DynamoDB Gateway VPC Endpoints |
| `11_finops_rds_cache_rightsize` | `finops_squeeze` | `extreme` | \$75.00 | Right-size Multi-AZ RDS (`db.t3.small`) + ElastiCache + DynamoDB under HA SLA |
| `12_hybrid_k8s_cloud_recovery` | `hybrid_k8s_recovery` | `nightmare` | \$25.00 | Fix K8s `Deployment` securityContext/probes + `NetworkPolicy` + AWS IRSA/S3 |

---

## Quickstart

### 1. Local Installation & Verification (`$0` API Cost)

```bash
pip install -e ".[sandbox,dev]"
cloudstate-bench version
cloudstate-bench validate-schemas --tasks-dir tasks_public
cloudstate-bench sandbox-check --backend moto
python -m unittest discover -s tests -v
```

### 2. Run Against Any Model (OpenRouter, OpenAI, Gemini, Groq, Ollama)

```bash
export OPENROUTER_API_KEY="sk-or-..."
cloudstate-bench run-eval \
  --tasks-dir tasks_public \
  --model anthropic/claude-opus-4 \
  --backend moto \
  --out-json results/claude_opus_4.json

# Rebuild Pareto leaderboard & Markdown report
cloudstate-bench build-leaderboard \
  --results-dir results \
  --out-json docs/data/leaderboard.json \
  --out-md results/LEADERBOARD.md
```

### 3. Native `inspect_ai` Execution

```python
from cloudstate_bench.eval_harness import build_inspect_task

task = build_inspect_task(tasks_dir="tasks_public", backend="moto")
```

### 4. Air-Gapped Docker + LocalStack Execution

```bash
docker compose -f docker/docker-compose.yml up --build --abort-on-container-exit
```

---

## Documentation & Governance

- [METHODOLOGY.md](METHODOLOGY.md) — 4-gate scoring invariant, failure taxonomy, and anti-contamination design
- [CONTRIBUTING.md](CONTRIBUTING.md) — Submitting frontier model runs and authoring new tasks
- [SECURITY.md](SECURITY.md) — Sandbox isolation guarantees and vulnerability reporting
- [CHANGELOG.md](CHANGELOG.md) — Release history
- [CITATION.cff](CITATION.cff) — Academic citation metadata
- [docs/index.html](docs/index.html) — Interactive Pareto Leaderboard (`Pass Rate vs. Cost`)

## License

MIT — see [LICENSE](LICENSE).
