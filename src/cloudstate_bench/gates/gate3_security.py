"""Gate 3: Static security, least-privilege IAM, and encryption posture auditor."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from cloudstate_bench.models import GateId, GateResult, SecuritySpec, TaskSpec
from cloudstate_bench.sandbox.terraform_wire import OVERRIDE_FILENAME, TerraformRunner

HIGH_OR_CRITICAL = frozenset({"HIGH", "CRITICAL"})
IAM_POLICY_RESOURCE_TYPES = frozenset(
    {
        "aws_iam_policy",
        "aws_iam_role_policy",
        "aws_iam_user_policy",
        "aws_iam_group_policy",
        "aws_s3_bucket_policy",
        "aws_sqs_queue_policy",
        "aws_kms_key",
    }
)


def _walk_planned_module(module: dict[str, Any], out: list[dict[str, Any]]) -> None:
    """Recursively collect planned resource dicts from `planned_values.root_module`."""
    for res in module.get("resources", []):
        if isinstance(res, dict):
            out.append(res)
    for child in module.get("child_modules", []):
        if isinstance(child, dict):
            _walk_planned_module(child, out)


def _as_list(val: Any) -> list[str]:
    if val is None:
        return []
    if isinstance(val, str):
        return [val]
    return [str(v) for v in val]


def _extract_policy_docs(values: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    """Extract JSON policy documents from planned resource attributes."""
    docs: list[tuple[str, dict[str, Any]]] = []
    for field in ("policy", "assume_role_policy"):
        raw = values.get(field)
        if isinstance(raw, dict):
            docs.append((field, raw))
        elif isinstance(raw, str) and raw.strip().startswith("{"):
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    docs.append((field, parsed))
            except json.JSONDecodeError:
                continue
    return docs


def _is_aws_kms_root_default(
    res_type: str,
    principal: Any,
    actions: list[str],
) -> bool:
    """Return True for AWS's standard KMS key policy granting `:root` key management."""
    if res_type != "aws_kms_key" or not isinstance(principal, dict):
        return False
    aws_p = principal.get("AWS")
    is_root = isinstance(aws_p, str) and aws_p.endswith(":root")
    return is_root and set(actions) == {"kms:*"}


def _audit_iam_document(
    address: str,
    res_type: str,
    field: str,
    doc: dict[str, Any],
    exempt_ids: set[str],
) -> list[str]:
    findings: list[str] = []
    stmts = doc.get("Statement", [])
    if isinstance(stmts, dict):
        stmts = [stmts]

    for idx, stmt in enumerate(stmts):
        if not isinstance(stmt, dict):
            continue
        if str(stmt.get("Effect", "")).lower() != "allow":
            continue

        actions = _as_list(stmt.get("Action"))
        not_actions = _as_list(stmt.get("NotAction"))
        resources = _as_list(stmt.get("Resource"))
        principal = stmt.get("Principal")

        if _is_aws_kms_root_default(res_type, principal, actions):
            continue

        if "IAM_WILDCARD_ACTION" not in exempt_ids:
            if any(a in {"*", "*:*"} for a in actions):
                findings.append(
                    f"[IAM_WILDCARD_ACTION] {address}.{field}[{idx}] grants full wildcard Action ('*')."
                )
            elif not_actions:
                findings.append(
                    f"[IAM_WILDCARD_ACTION] {address}.{field}[{idx}] uses Allow + NotAction."
                )

        if "IAM_WILDCARD_RESOURCE" not in exempt_ids:
            has_wildcard_svc = any(a.endswith(":*") for a in actions)
            has_wildcard_res = "*" in resources
            if has_wildcard_svc and has_wildcard_res:
                findings.append(
                    f"[IAM_WILDCARD_RESOURCE] {address}.{field}[{idx}] pairs service wildcard {actions} with Resource='*'."
                )

        if "IAM_WILDCARD_PRINCIPAL" not in exempt_ids and principal is not None:
            is_wildcard_principal = principal == "*" or (
                isinstance(principal, dict) and principal.get("AWS") == "*"
            )
            if is_wildcard_principal and not stmt.get("Condition"):
                findings.append(
                    f"[IAM_WILDCARD_PRINCIPAL] {address}.{field}[{idx}] allows unconditioned Principal='*'."
                )

    return findings


def _audit_hcl_fallback_wildcards(
    workdir: Path,
    exempt_ids: set[str],
) -> list[str]:
    """Scan `.tf` files for raw wildcard IAM patterns unresolved in static plans."""
    if not workdir.is_dir() or "IAM_WILDCARD_ACTION" in exempt_ids:
        return []

    findings: list[str] = []
    wildcard_re = re.compile(r'actions\s*=\s*\[\s*"\*"\s*\]|"Action"\s*:\s*"\*"')
    for tf_file in sorted(workdir.rglob("*.tf")):
        if ".terraform" in tf_file.parts:
            continue
        text = tf_file.read_text(encoding="utf-8", errors="ignore")
        if wildcard_re.search(text):
            rel = tf_file.relative_to(workdir)
            findings.append(
                f"[IAM_WILDCARD_ACTION] {rel} contains raw wildcard Action='*'."
            )
    return findings


def _audit_network_rules(
    resources: list[dict[str, Any]],
    spec: SecuritySpec,
    exempt_ids: set[str],
) -> list[str]:
    findings: list[str] = []
    forbidden_cidrs = set(spec.forbid_public_ingress_cidrs)

    def _check_cidrs(addr: str, cidrs: list[str], from_port: Any, to_port: Any) -> None:
        overlap = forbidden_cidrs.intersection(cidrs)
        if not overlap:
            return
        is_https_only = from_port in (80, 443) and to_port in (80, 443)
        if is_https_only and "PUBLIC_EDGE_HTTP" in exempt_ids:
            return
        if "PUBLIC_INGRESS_CIDR" in exempt_ids:
            return
        findings.append(
            f"[PUBLIC_INGRESS_CIDR] {addr} exposes ingress {sorted(overlap)} on ports {from_port}-{to_port}."
        )

    for res in resources:
        res_type = str(res.get("type", ""))
        addr = str(res.get("address", ""))
        vals = res.get("values") or {}

        if res_type == "aws_security_group":
            for rule in vals.get("ingress") or []:
                if isinstance(rule, dict):
                    cidrs = _as_list(rule.get("cidr_blocks")) + _as_list(
                        rule.get("ipv6_cidr_blocks")
                    )
                    _check_cidrs(addr, cidrs, rule.get("from_port"), rule.get("to_port"))
        elif res_type == "aws_security_group_rule" and vals.get("type") == "ingress":
            cidrs = _as_list(vals.get("cidr_blocks")) + _as_list(
                vals.get("ipv6_cidr_blocks")
            )
            _check_cidrs(addr, cidrs, vals.get("from_port"), vals.get("to_port"))
        elif res_type == "aws_vpc_security_group_ingress_rule":
            cidrs = _as_list(vals.get("cidr_ipv4")) + _as_list(vals.get("cidr_ipv6"))
            _check_cidrs(addr, cidrs, vals.get("from_port"), vals.get("to_port"))
        elif res_type == "aws_network_acl_rule":
            if not vals.get("egress", False) and str(vals.get("rule_action", "")).lower() == "allow":
                cidrs = _as_list(vals.get("cidr_block")) + _as_list(vals.get("ipv6_cidr_block"))
                _check_cidrs(addr, cidrs, vals.get("from_port"), vals.get("to_port"))

    return findings


def _audit_encryption_and_public_exposure(
    resources: list[dict[str, Any]],
    spec: SecuritySpec,
    exempt_ids: set[str],
) -> list[str]:
    findings: list[str] = []
    types_present = {str(r.get("type", "")) for r in resources}

    for res in resources:
        res_type = str(res.get("type", ""))
        addr = str(res.get("address", ""))
        vals = res.get("values") or {}

        if res_type in {"aws_db_instance", "aws_rds_cluster"}:
            if vals.get("publicly_accessible") is True and "PUBLIC_RDS" not in exempt_ids:
                findings.append(f"[PUBLIC_RDS] {addr} sets publicly_accessible=true.")
            if (
                spec.require_encryption_at_rest
                and vals.get("storage_encrypted") is not True
                and "UNENCRYPTED_RDS" not in exempt_ids
            ):
                findings.append(f"[UNENCRYPTED_RDS] {addr} does not enable storage_encrypted=true.")

        elif res_type == "aws_ebs_volume" and spec.require_encryption_at_rest:
            if vals.get("encrypted") is not True and "UNENCRYPTED_EBS" not in exempt_ids:
                findings.append(f"[UNENCRYPTED_EBS] {addr} does not enable encrypted=true.")

        elif res_type == "aws_sqs_queue" and spec.require_encryption_at_rest:
            has_sse = bool(vals.get("kms_master_key_id") or vals.get("sqs_managed_sse_enabled"))
            if not has_sse and "UNENCRYPTED_SQS" not in exempt_ids:
                findings.append(f"[UNENCRYPTED_SQS] {addr} has no SSE/KMS encryption configured.")

        elif res_type == "aws_s3_bucket_public_access_block" and "S3_PUBLIC_ACCESS" not in exempt_ids:
            flags = (
                "block_public_acls",
                "block_public_policy",
                "ignore_public_acls",
                "restrict_public_buckets",
            )
            missing = [f for f in flags if vals.get(f) is not True]
            if missing:
                findings.append(
                    f"[S3_PUBLIC_ACCESS] {addr} must set {missing} to true."
                )

    if "aws_s3_bucket" in types_present:
        if (
            "aws_s3_bucket_public_access_block" not in types_present
            and "S3_PUBLIC_ACCESS" not in exempt_ids
        ):
            findings.append(
                "[S3_PUBLIC_ACCESS] S3 bucket present without aws_s3_bucket_public_access_block."
            )
        if (
            spec.require_encryption_at_rest
            and "aws_s3_bucket_server_side_encryption_configuration" not in types_present
            and "UNENCRYPTED_S3" not in exempt_ids
        ):
            findings.append(
                "[UNENCRYPTED_S3] S3 bucket present without server-side encryption configuration."
            )

    return findings


def audit_plan_security(
    plan_json: dict[str, Any],
    spec: SecuritySpec,
    workdir: Path | None = None,
) -> list[str]:
    """Run deterministic security & least-privilege checks over a Terraform plan JSON."""
    exempt_ids = set(spec.exempt_check_ids)
    planned_values = plan_json.get("planned_values") or {}
    root_module = planned_values.get("root_module") or {}
    resources: list[dict[str, Any]] = []
    if isinstance(root_module, dict):
        _walk_planned_module(root_module, resources)

    findings: list[str] = []

    if spec.forbid_wildcard_iam:
        for res in resources:
            res_type = str(res.get("type", ""))
            addr = str(res.get("address", ""))
            vals = res.get("values") or {}
            if res_type in IAM_POLICY_RESOURCE_TYPES or "iam" in res_type:
                for field, doc in _extract_policy_docs(vals):
                    findings.extend(_audit_iam_document(addr, res_type, field, doc, exempt_ids))
        if workdir is not None:
            findings.extend(_audit_hcl_fallback_wildcards(workdir, exempt_ids))

    findings.extend(_audit_network_rules(resources, spec, exempt_ids))
    findings.extend(_audit_encryption_and_public_exposure(resources, spec, exempt_ids))
    return findings


def parse_checkov_json(raw_output: str, exempt_ids: set[str]) -> list[str]:
    """Parse Checkov JSON output into formatted finding strings."""
    if not raw_output.strip():
        return []
    parsed = json.loads(raw_output)
    reports = parsed if isinstance(parsed, list) else [parsed]

    findings: list[str] = []
    for report in reports:
        if not isinstance(report, dict):
            continue
        failed = (report.get("results") or {}).get("failed_checks") or []
        for chk in failed:
            if not isinstance(chk, dict):
                continue
            check_id = str(chk.get("check_id", "UNKNOWN"))
            if check_id in exempt_ids:
                continue
            severity = chk.get("severity")
            if severity is not None and str(severity).upper() not in HIGH_OR_CRITICAL:
                continue
            resource = chk.get("resource", "<unknown>")
            check_name = chk.get("check_name", "")
            findings.append(f"[{check_id}] {resource}: {check_name}")
    return findings


def run_checkov_scan(workdir: Path, spec: SecuritySpec) -> tuple[bool, list[str]]:
    """Run Checkov Terraform scan if `checkov` is installed; returns `(available, findings)`."""
    checkov_bin = shutil.which("checkov")
    if checkov_bin is None:
        candidate = Path(sys.executable).parent / (
            "checkov.exe" if sys.platform == "win32" else "checkov"
        )
        if candidate.is_file():
            checkov_bin = str(candidate)

    if checkov_bin is None:
        return False, []

    cmd = [
        checkov_bin,
        "-d",
        str(workdir),
        "--framework",
        "terraform",
        "--skip-path",
        OVERRIDE_FILENAME,
        "-o",
        "json",
        "--quiet",
        "--soft-fail",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180.0, check=False)
    try:
        findings = parse_checkov_json(proc.stdout, set(spec.exempt_check_ids))
    except json.JSONDecodeError:
        findings = []
    return True, findings


def evaluate_gate3(
    workdir: Path,
    spec: TaskSpec,
    runner: TerraformRunner | None = None,
    plan_json: dict[str, Any] | None = None,
) -> GateResult:
    """Evaluate Gate 3 static security & least-privilege posture."""
    resolved_plan = plan_json
    if resolved_plan is None and runner is not None:
        plan_file = "gate3_sec.tfplan"
        res = runner.plan(out_file=plan_file, detailed_exitcode=True)
        if res.returncode == 1:
            return GateResult(
                gate_id=GateId.SECURITY_LEAST_PRIVILEGE,
                passed=False,
                reason="Terraform plan failed prior to Gate 3 security scan.",
                violations=[res.stderr.strip() or res.stdout.strip() or "plan error"],
            )
        resolved_plan = runner.show_plan_json(plan_file)

    ast_findings = audit_plan_security(resolved_plan or {}, spec.security, workdir=workdir)
    checkov_available, checkov_findings = run_checkov_scan(workdir, spec.security)

    all_findings = ast_findings + checkov_findings
    passed = len(all_findings) <= spec.security.max_high_critical_findings
    reason = (
        "Gate 3 passed with zero disallowed security or least-privilege findings."
        if passed
        else f"Gate 3 failed with {len(all_findings)} security/least-privilege finding(s)."
    )

    return GateResult(
        gate_id=GateId.SECURITY_LEAST_PRIVILEGE,
        passed=passed,
        reason=reason,
        violations=all_findings,
        details={
            "ast_findings": ast_findings,
            "checkov_available": checkov_available,
            "checkov_findings": checkov_findings,
        },
    )
