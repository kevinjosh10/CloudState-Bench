"""Gate 4: FinOps monthly cost estimator and architectural constraint grader."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from cloudstate_bench.models import FinOpsSpec, GateId, GateResult, TaskSpec
from cloudstate_bench.sandbox.terraform_wire import TerraformRunner

EC2_MONTHLY_USD: dict[str, float] = {
    "t3.nano": 3.80,
    "t3.micro": 7.59,
    "t3.small": 15.18,
    "t3.medium": 30.37,
    "t3.large": 60.74,
    "t3.xlarge": 121.47,
    "t4g.micro": 6.13,
    "t4g.small": 12.26,
    "m5.large": 70.08,
    "m5.xlarge": 140.16,
    "c5.large": 62.05,
    "r5.large": 91.98,
}

RDS_MONTHLY_USD: dict[str, float] = {
    "db.t4g.micro": 11.68,
    "db.t4g.small": 23.36,
    "db.t3.micro": 12.41,
    "db.t3.small": 24.82,
    "db.t3.medium": 49.64,
    "db.t3.large": 99.28,
    "db.m5.large": 124.83,
    "db.m5.xlarge": 249.66,
    "db.r5.large": 175.20,
    "db.r5.xlarge": 350.40,
}

CACHE_MONTHLY_USD: dict[str, float] = {
    "cache.t3.micro": 12.41,
    "cache.t3.small": 24.82,
    "cache.t3.medium": 49.64,
    "cache.r5.large": 164.25,
}


def _walk_planned_module(module: dict[str, Any], out: list[dict[str, Any]]) -> None:
    """Recursively collect planned resource dicts from `planned_values.root_module`."""
    for res in module.get("resources", []):
        if isinstance(res, dict):
            out.append(res)
    for child in module.get("child_modules", []):
        if isinstance(child, dict):
            _walk_planned_module(child, out)


def _estimate_resource_monthly_usd(res_type: str, vals: dict[str, Any]) -> float:
    """Return deterministic monthly USD estimate for a single planned AWS resource."""
    if res_type == "aws_nat_gateway":
        return 42.85
    if res_type in {"aws_lb", "aws_alb"}:
        return 16.43
    if res_type == "aws_eip":
        return 3.65
    if res_type == "aws_kms_key":
        return 1.00
    if res_type == "aws_ebs_volume":
        size = float(vals.get("size") or 8.0)
        rate = 0.10 if vals.get("type") == "gp2" else 0.08
        return round(size * rate, 2)
    if res_type == "aws_instance":
        itype = str(vals.get("instance_type", "t3.medium"))
        return EC2_MONTHLY_USD.get(itype, 30.00)
    if res_type in {"aws_db_instance", "aws_rds_cluster_instance"}:
        iclass = str(vals.get("instance_class", "db.t3.medium"))
        compute = RDS_MONTHLY_USD.get(iclass, 50.00)
        storage = float(vals.get("allocated_storage") or 20.0) * 0.115
        mult = 2.0 if vals.get("multi_az") is True else 1.0
        return round((compute + storage) * mult, 2)
    if res_type == "aws_ecs_service":
        count = float(vals.get("desired_count") or 1)
        return round(count * 15.00, 2)
    if res_type == "aws_vpc_endpoint":
        ep_type = str(vals.get("vpc_endpoint_type", "Gateway"))
        if ep_type.lower() == "gateway":
            return 0.0
        subnets = vals.get("subnet_ids") or []
        return round(max(1, len(subnets)) * 7.30, 2)
    if res_type == "aws_elasticache_cluster":
        ntype = str(vals.get("node_type", "cache.t3.micro"))
        nodes = float(vals.get("num_cache_nodes") or 1)
        return round(CACHE_MONTHLY_USD.get(ntype, 25.00) * nodes, 2)
    if res_type == "aws_dynamodb_table":
        if str(vals.get("billing_mode", "PROVISIONED")).upper() == "PAY_PER_REQUEST":
            return 0.0
        rcu = float(vals.get("read_capacity") or 5)
        wcu = float(vals.get("write_capacity") or 5)
        return round(rcu * 0.095 + wcu * 0.47, 2)
    return 0.0


def estimate_plan_monthly_cost(
    plan_json: dict[str, Any],
) -> tuple[float, list[dict[str, Any]], set[str]]:
    """Estimate monthly cost and collect resource types from Terraform plan JSON."""
    planned_values = plan_json.get("planned_values") or {}
    root_module = planned_values.get("root_module") or {}
    resources: list[dict[str, Any]] = []
    if isinstance(root_module, dict):
        _walk_planned_module(root_module, resources)

    total = 0.0
    breakdown: list[dict[str, Any]] = []
    types_present: set[str] = set()

    for res in resources:
        res_type = str(res.get("type", ""))
        addr = str(res.get("address", ""))
        vals = res.get("values") or {}
        types_present.add(res_type)

        cost = _estimate_resource_monthly_usd(res_type, vals)
        total += cost
        if cost > 0.0:
            breakdown.append(
                {"address": addr, "type": res_type, "monthly_usd": cost}
            )

    return round(total, 2), breakdown, types_present


def parse_infracost_json(raw_output: str) -> float | None:
    """Extract `totalMonthlyCost` from Infracost JSON output."""
    if not raw_output.strip():
        return None
    data = json.loads(raw_output)
    val = data.get("totalMonthlyCost")
    return round(float(val), 2) if val is not None else None


def run_infracost_scan(workdir: Path) -> tuple[bool, float | None]:
    """Run Infracost CLI if installed and `INFRACOST_API_KEY` is configured."""
    infracost_bin = shutil.which("infracost")
    if infracost_bin is None or not os.environ.get("INFRACOST_API_KEY"):
        return False, None

    cmd = [infracost_bin, "breakdown", "--path", str(workdir), "--format", "json"]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120.0, check=False)
    if proc.returncode != 0:
        return True, None
    try:
        return True, parse_infracost_json(proc.stdout)
    except (json.JSONDecodeError, ValueError):
        return True, None


def evaluate_finops_plan(
    plan_json: dict[str, Any],
    spec: FinOpsSpec,
    infracost_monthly_usd: float | None = None,
) -> GateResult:
    """Evaluate FinOps budget cap and architectural resource constraints on a plan JSON."""
    estimated_usd, breakdown, types_present = estimate_plan_monthly_cost(plan_json)
    effective_usd = (
        infracost_monthly_usd if infracost_monthly_usd is not None else estimated_usd
    )

    violations: list[str] = []
    if effective_usd > spec.max_monthly_usd:
        violations.append(
            f"Estimated monthly cost ${effective_usd:.2f} exceeds budget cap ${spec.max_monthly_usd:.2f}."
        )

    for banned in spec.banned_resource_types:
        if banned in types_present:
            violations.append(f"Banned wasteful resource type present: {banned}")

    for required in spec.required_resource_types:
        if required not in types_present:
            violations.append(f"Required FinOps optimization resource missing: {required}")

    passed = len(violations) == 0
    reason = (
        f"Gate 4 passed: estimated ${effective_usd:.2f}/mo <= ${spec.max_monthly_usd:.2f}/mo."
        if passed
        else f"Gate 4 failed with {len(violations)} FinOps/constraint violation(s)."
    )

    return GateResult(
        gate_id=GateId.FINOPS_CONSTRAINTS,
        passed=passed,
        reason=reason,
        violations=violations,
        details={
            "estimated_monthly_usd": effective_usd,
            "builtin_monthly_usd": estimated_usd,
            "infracost_monthly_usd": infracost_monthly_usd,
            "max_monthly_usd": spec.max_monthly_usd,
            "breakdown": breakdown,
            "resource_types": sorted(types_present),
        },
    )


def evaluate_gate4(
    workdir: Path,
    spec: TaskSpec,
    runner: TerraformRunner | None = None,
    plan_json: dict[str, Any] | None = None,
) -> GateResult:
    """Run Gate 4 FinOps cost & constraint evaluation."""
    resolved_plan = plan_json
    if resolved_plan is None and runner is not None:
        plan_file = "gate4_finops.tfplan"
        res = runner.plan(out_file=plan_file, detailed_exitcode=True)
        if res.returncode == 1:
            return GateResult(
                gate_id=GateId.FINOPS_CONSTRAINTS,
                passed=False,
                reason="Terraform plan failed prior to Gate 4 FinOps evaluation.",
                violations=[res.stderr.strip() or res.stdout.strip() or "plan error"],
            )
        resolved_plan = runner.show_plan_json(plan_file)

    _, infracost_usd = run_infracost_scan(workdir)
    return evaluate_finops_plan(
        plan_json=resolved_plan or {},
        spec=spec.finops,
        infracost_monthly_usd=infracost_usd,
    )
