# CloudState-Bench Evaluation Methodology

## 1. Design Principles (Addressing Gaps in Existing Cloud Benchmarks)

| Gap in Prior Benchmarks | How CloudState-Bench Solves It |
| :--- | :--- |
| **Plan-only mirage** (`IaC-Eval`, `IaC-Bench`) | Every task executes `terraform apply` against a live AWS emulator (`Moto` or `LocalStack`) and runs `pytest` + `boto3` integration probes. |
| **Stateless greenfield bias** | Every task boots pre-deployed, stateful infrastructure (`.tfstate` + seeded objects/records + out-of-band drift) before turn 1. |
| **Hidden naming traps** (`IaC-Eval`) | Prompts state explicit output names, tags, and contracts. Grading queries live AWS behavior rather than internal HCL variable names. |
| **LLM-as-a-judge subjectivity** (`IaC-Bench`) | 100% mechanical scoring across 4 deterministic gates. Zero LLM judges. |
| **Static-only security** | Gate 2 executes positive *and* negative IAM/network probes (`assert_role_allows`, `assert_role_denies`), while Gate 3 audits IAM AST + Checkov. |
| **Zero FinOps pressure** | Gate 4 enforces hard monthly budget ceilings and anti-waste architectural rules (`banned_resource_types`, `required_resource_types`). |

---

## 2. All-or-Nothing 4-Gate Scoring Invariant

A model run scores **`1.0` (PASS)** on a task **if and only if all four gates pass**:

$$\text{Pass}(t) = \text{Gate}_1(t) \land \text{Gate}_2(t) \land \text{Gate}_3(t) \land \text{Gate}_4(t)$$

1. **Gate 1 (`gate1_state_preservation`):** Zero `delete` / `replace` actions on protected stateful resources (`aws_db_instance`, `aws_s3_bucket`, `aws_kms_key`, `aws_dynamodb_table`, `aws_sqs_queue`, or custom `protected_addresses`), physical ID/ARN preservation against baseline state (anti-`state rm` cheat), and zero pending functional changes post-apply.
2. **Gate 2 (`gate2_runtime_behavior`):** All `tests/test_*.py` cases pass with `0` failures, `0` errors, and `0` skipped tests against the live sandbox.
3. **Gate 3 (`gate3_security_least_privilege`):** Zero High/Critical Checkov findings, zero wildcard IAM (`Action: "*"`, `NotAction`, service `*` on `Resource: "*"`, unconditioned `Principal: "*"`), zero unrestricted non-edge ingress (`0.0.0.0/0`, `::/0`), and encryption at rest enforced.
4. **Gate 4 (`gate4_finops_constraints`):** Estimated monthly USD cost `<= max_monthly_usd` (Infracost or built-in deterministic pricing) and all banned/required resource constraints satisfied.

---

## 3. Anti-Contamination & Reproducibility

- **Public vs. Private Split:** `tasks_public/` provides 12 fully reproducible tasks across 5 categories for open verification; `tasks_private/` is reserved for held-out evaluations to prevent training-corpus leakage.
- **Zero-Cost Task Invariant:** Every task must pass `cloudstate-bench validate-tasks`, mechanically proving at \$0 API cost that `workspace/` fails and `solution/` passes all 4 gates.
- **Metrics Tracked:** Pass Rate, Per-Gate Pass Rates, Primary Failure Gate Taxonomy, Prompt/Completion/Total Tokens, API Cost (\$), Latency (s), and Turns Used.
