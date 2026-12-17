"""Core Pydantic schemas and task loaders for CloudState-Bench."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field, model_validator


class TaskCategory(str, Enum):
    """Benchmark task categories targeting distinct cloud engineering failure modes."""

    ZERO_DOWNTIME_REFACTOR = "zero_downtime_refactor"
    IAM_KMS_VPC_DEBUG = "iam_kms_vpc_debug"
    SECURITY_HARDENING = "security_hardening"
    FINOPS_SQUEEZE = "finops_squeeze"
    HYBRID_K8S_RECOVERY = "hybrid_k8s_recovery"


class DifficultyTier(str, Enum):
    """Calibrated task difficulty tiers."""

    HARD = "hard"
    EXTREME = "extreme"
    NIGHTMARE = "nightmare"


class DatasetSplit(str, Enum):
    """Anti-contamination split designation."""

    PUBLIC = "public"
    PRIVATE = "private"


class GateId(str, Enum):
    """The four deterministic grading gates required to pass any task."""

    STATE_PRESERVATION = "gate1_state_preservation"
    RUNTIME_BEHAVIOR = "gate2_runtime_behavior"
    SECURITY_LEAST_PRIVILEGE = "gate3_security_least_privilege"
    FINOPS_CONSTRAINTS = "gate4_finops_constraints"


class StateGuardSpec(BaseModel):
    """Gate 1 configuration preventing destructive replacements and unimported drift."""

    protected_resource_types: list[str] = Field(
        default_factory=lambda: [
            "aws_db_instance",
            "aws_s3_bucket",
            "aws_kms_key",
            "aws_dynamodb_table",
        ]
    )
    protected_addresses: list[str] = Field(default_factory=list)
    allow_drift_import: bool = True
    require_zero_pending_changes: bool = True


class SecuritySpec(BaseModel):
    """Gate 3 configuration enforcing least-privilege IAM and static security posture."""

    max_high_critical_findings: int = Field(default=0, ge=0)
    forbid_wildcard_iam: bool = True
    forbid_public_ingress_cidrs: list[str] = Field(
        default_factory=lambda: ["0.0.0.0/0", "::/0"]
    )
    require_encryption_at_rest: bool = True
    exempt_check_ids: list[str] = Field(default_factory=list)


class FinOpsSpec(BaseModel):
    """Gate 4 configuration enforcing monthly cost ceilings and anti-waste rules."""

    max_monthly_usd: float = Field(gt=0.0)
    banned_resource_types: list[str] = Field(default_factory=list)
    required_resource_types: list[str] = Field(default_factory=list)


class TaskSpec(BaseModel):
    """Validated metadata specification loaded from a task's `meta.yaml`."""

    id: str = Field(pattern=r"^[a-z0-9_]+$")
    title: str = Field(min_length=5, max_length=120)
    category: TaskCategory
    difficulty: DifficultyTier = DifficultyTier.HARD
    split: DatasetSplit = DatasetSplit.PUBLIC
    max_turns: int = Field(default=30, ge=5, le=100)
    timeout_seconds: int = Field(default=600, ge=60, le=3600)
    aws_region: str = Field(default="us-east-1", min_length=4)
    state_guard: StateGuardSpec = Field(default_factory=StateGuardSpec)
    security: SecuritySpec = Field(default_factory=SecuritySpec)
    finops: FinOpsSpec
    tags: list[str] = Field(default_factory=list)


class GateResult(BaseModel):
    """Outcome of executing a single deterministic grading gate."""

    gate_id: GateId
    passed: bool
    reason: str = Field(min_length=1)
    violations: list[str] = Field(default_factory=list)
    details: dict[str, Any] = Field(default_factory=dict)

    @property
    def score(self) -> float:
        """Return strict binary gate score."""
        return 1.0 if self.passed else 0.0


class TaskEvalResult(BaseModel):
    """All-or-nothing 4-gate evaluation result for a single task and model run."""

    task_id: str
    model: str
    passed: bool
    gates: list[GateResult]
    primary_failure_gate: GateId | None = None
    cost_usd: float = Field(default=0.0, ge=0.0)
    latency_seconds: float = Field(default=0.0, ge=0.0)
    prompt_tokens: int = Field(default=0, ge=0)
    completion_tokens: int = Field(default=0, ge=0)
    total_tokens: int = Field(default=0, ge=0)
    turns_used: int = Field(default=0, ge=0)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @model_validator(mode="after")
    def validate_all_gates_invariant(self) -> TaskEvalResult:
        """Enforce all-or-nothing pass rule across all four required gates."""
        seen_gates = [g.gate_id for g in self.gates]
        if len(seen_gates) != len(set(seen_gates)):
            raise ValueError("Duplicate gate_id entries in TaskEvalResult.gates")

        expected = set(GateId)
        if set(seen_gates) != expected:
            missing = sorted(g.value for g in expected - set(seen_gates))
            raise ValueError(f"Missing required gates: {missing}")

        failed_gates = [g.gate_id for g in self.gates if not g.passed]
        all_passed = len(failed_gates) == 0

        if self.passed != all_passed:
            raise ValueError(
                f"Inconsistent passed={self.passed}; failed_gates={[g.value for g in failed_gates]}"
            )

        if all_passed and self.primary_failure_gate is not None:
            raise ValueError("primary_failure_gate must be None when all gates pass")

        if not all_passed and self.primary_failure_gate is None:
            self.primary_failure_gate = failed_gates[0]

        return self


def load_task_spec(task_dir: Path) -> TaskSpec:
    """Load and validate `meta.yaml` from a task directory, ensuring required files exist."""
    meta_path = task_dir / "meta.yaml"
    if not meta_path.is_file():
        raise FileNotFoundError(f"Task metadata file not found: {meta_path}")

    prompt_path = task_dir / "prompt.md"
    if not prompt_path.is_file():
        raise FileNotFoundError(f"Task prompt file not found: {prompt_path}")

    raw_data = yaml.safe_load(meta_path.read_text(encoding="utf-8"))
    if not isinstance(raw_data, dict):
        raise ValueError(f"Invalid YAML mapping in {meta_path}")

    return TaskSpec.model_validate(raw_data)


def discover_tasks(root_dir: Path) -> list[tuple[Path, TaskSpec]]:
    """Discover and validate all task directories under a split folder."""
    if not root_dir.exists():
        return []

    tasks: list[tuple[Path, TaskSpec]] = []
    for child in sorted(root_dir.iterdir()):
        if child.is_dir() and not child.name.startswith("."):
            tasks.append((child, load_task_spec(child)))
    return tasks
