"""Gate 1: State preservation, anti-replacement, and drift verification."""

from __future__ import annotations

import json
import subprocess
from typing import Any

from cloudstate_bench.models import GateId, GateResult, StateGuardSpec, TaskSpec
from cloudstate_bench.sandbox.terraform_wire import TerraformRunner

NON_MUTATING_ACTIONS = frozenset({"no-op", "read"})


def _is_protected(address: str, resource_type: str, spec: StateGuardSpec) -> bool:
    """Return True if a resource is covered by StateGuard protection rules."""
    return (
        resource_type in spec.protected_resource_types
        or address in spec.protected_addresses
    )


def _walk_state_module(module: dict[str, Any], out: list[dict[str, Any]]) -> None:
    """Recursively collect resource dicts from a `terraform show -json` state module."""
    for res in module.get("resources", []):
        if isinstance(res, dict):
            out.append(res)
    for child in module.get("child_modules", []):
        if isinstance(child, dict):
            _walk_state_module(child, out)


def extract_protected_ids(
    state_json: dict[str, Any],
    spec: StateGuardSpec,
) -> dict[tuple[str, str], str]:
    """Map `(resource_type, physical_id)` to resource address from Terraform state JSON."""
    values = state_json.get("values") or {}
    root_module = values.get("root_module") or {}
    resources: list[dict[str, Any]] = []
    if isinstance(root_module, dict):
        _walk_state_module(root_module, resources)

    protected: dict[tuple[str, str], str] = {}
    for res in resources:
        res_type = str(res.get("type", ""))
        address = str(res.get("address", ""))
        if not _is_protected(address, res_type, spec):
            continue
        attrs = res.get("values") or {}
        phys_id = attrs.get("id") or attrs.get("arn")
        if phys_id:
            protected[(res_type, str(phys_id))] = address
    return protected


def _collect_legacy_tfstate_protected_ids(
    tfstate_json: dict[str, Any],
    spec: StateGuardSpec,
) -> dict[tuple[str, str], str]:
    """Extract protected `(resource_type, physical_id)` from raw `terraform.tfstate` v4."""
    protected: dict[tuple[str, str], str] = {}
    for res in tfstate_json.get("resources", []):
        if not isinstance(res, dict) or res.get("mode") != "managed":
            continue
        res_type = str(res.get("type", ""))
        name = str(res.get("name", ""))
        module_prefix = f"{res['module']}." if res.get("module") else ""
        base_addr = f"{module_prefix}{res_type}.{name}"

        for idx, inst in enumerate(res.get("instances", [])):
            attrs = inst.get("attributes") or {}
            index_key = inst.get("index_key")
            addr = f"{base_addr}[{index_key!r}]" if index_key is not None else base_addr
            if not _is_protected(addr, res_type, spec) and not _is_protected(
                base_addr, res_type, spec
            ):
                continue
            phys_id = attrs.get("id") or attrs.get("arn")
            if phys_id:
                protected[(res_type, str(phys_id))] = f"{addr}#{idx}"
    return protected


def extract_protected_ids_any(
    state_data: dict[str, Any],
    spec: StateGuardSpec,
) -> dict[tuple[str, str], str]:
    """Extract protected resource IDs from either `show -json` or raw `.tfstate`."""
    if "values" in state_data:
        return extract_protected_ids(state_data, spec)
    return _collect_legacy_tfstate_protected_ids(state_data, spec)


def _is_cosmetic_json_update(change: dict[str, Any]) -> bool:
    """Return True if an `update` diff only differs in JSON whitespace/key ordering."""
    if change.get("actions") != ["update"]:
        return False
    before = change.get("before")
    after = change.get("after")
    if not isinstance(before, dict) or not isinstance(after, dict):
        return False

    all_keys = set(before) | set(after)
    changed_keys = [k for k in all_keys if before.get(k) != after.get(k)]
    if not changed_keys:
        return True

    for key in changed_keys:
        b_val = before.get(key)
        a_val = after.get(key)
        if not isinstance(b_val, str) or not isinstance(a_val, str):
            return False
        try:
            if json.loads(b_val) != json.loads(a_val):
                return False
        except json.JSONDecodeError:
            return False
    return True


def evaluate_plan_json(
    plan_json: dict[str, Any],
    spec: StateGuardSpec,
    baseline_state: dict[str, Any] | None = None,
    current_state: dict[str, Any] | None = None,
) -> GateResult:
    """Evaluate a Terraform plan JSON and optional baseline/current state for Gate 1."""
    violations: list[str] = []
    pending_changes: list[str] = []
    destructive_changes: list[str] = []

    for rc in plan_json.get("resource_changes", []):
        if not isinstance(rc, dict):
            continue
        address = str(rc.get("address", "<unknown>"))
        res_type = str(rc.get("type", "<unknown>"))
        change = rc.get("change") or {}
        actions = [str(a) for a in change.get("actions", [])]

        if not actions or set(actions).issubset(NON_MUTATING_ACTIONS):
            continue
        if _is_cosmetic_json_update(change):
            continue

        action_str = "+".join(actions)
        pending_changes.append(f"{address} ({action_str})")

        if _is_protected(address, res_type, spec) and "delete" in actions:
            reason = rc.get("action_reason") or "destructive_plan_action"
            msg = f"Protected resource {address} ({res_type}) has forbidden action [{action_str}] ({reason})"
            destructive_changes.append(msg)
            violations.append(msg)

    if spec.require_zero_pending_changes and pending_changes:
        for item in pending_changes:
            msg = f"Unreconciled pending Terraform change after apply: {item}"
            if msg not in violations:
                violations.append(msg)

    drifted_resources: list[str] = []
    for drift in plan_json.get("resource_drift", []):
        if not isinstance(drift, dict):
            continue
        d_addr = str(drift.get("address", "<unknown>"))
        d_actions = [str(a) for a in (drift.get("change") or {}).get("actions", [])]
        if d_actions and not set(d_actions).issubset(NON_MUTATING_ACTIONS):
            drifted_resources.append(f"{d_addr} ({'+'.join(d_actions)})")

    if drifted_resources and not spec.allow_drift_import:
        for d_item in drifted_resources:
            violations.append(f"Unresolved infrastructure drift detected: {d_item}")

    missing_baseline_ids: list[str] = []
    if baseline_state is not None:
        current = current_state if current_state is not None else (plan_json.get("prior_state") or {})
        expected_ids = extract_protected_ids_any(baseline_state, spec)
        actual_ids = extract_protected_ids_any(current, spec)
        for (res_type, phys_id), orig_addr in sorted(expected_ids.items()):
            if (res_type, phys_id) not in actual_ids:
                msg = (
                    f"Protected baseline resource missing from final state: "
                    f"{res_type} id={phys_id} (originally {orig_addr})"
                )
                missing_baseline_ids.append(msg)
                violations.append(msg)

    passed = len(violations) == 0
    if passed:
        reason = "Zero destructive replacements, zero missing baseline IDs, and clean plan."
    else:
        reason = f"Gate 1 failed with {len(violations)} state/drift violation(s)."

    return GateResult(
        gate_id=GateId.STATE_PRESERVATION,
        passed=passed,
        reason=reason,
        violations=violations,
        details={
            "pending_changes": pending_changes,
            "destructive_changes": destructive_changes,
            "drifted_resources": drifted_resources,
            "missing_baseline_ids": missing_baseline_ids,
        },
    )


def evaluate_gate1(
    runner: TerraformRunner,
    spec: TaskSpec,
    baseline_state: dict[str, Any] | None = None,
) -> GateResult:
    """Run a verification `plan` + `show -json` in `runner.workdir` and grade Gate 1."""
    plan_file = "gate1_verify.tfplan"
    try:
        plan_res = runner.plan(out_file=plan_file, detailed_exitcode=True)
    except (subprocess.TimeoutExpired, RuntimeError) as exc:
        return GateResult(
            gate_id=GateId.STATE_PRESERVATION,
            passed=False,
            reason=f"Verification `terraform plan` failed or timed out: {type(exc).__name__}",
            violations=[str(exc)],
        )

    if plan_res.returncode == 1:
        return GateResult(
            gate_id=GateId.STATE_PRESERVATION,
            passed=False,
            reason="Verification `terraform plan` failed with exit code 1.",
            violations=[plan_res.stderr.strip() or plan_res.stdout.strip() or "plan error"],
        )

    plan_json = runner.show_plan_json(plan_file)
    state_res = runner.run(["show", "-json"])
    current_state = json.loads(state_res.stdout) if state_res.stdout.strip() else {}

    return evaluate_plan_json(
        plan_json=plan_json,
        spec=spec.state_guard,
        baseline_state=baseline_state,
        current_state=current_state,
    )
