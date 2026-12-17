"""Deterministic grading gates for CloudState-Bench."""

from cloudstate_bench.gates.gate1_state import (
    evaluate_gate1,
    evaluate_plan_json,
    extract_protected_ids,
    extract_protected_ids_any,
)
from cloudstate_bench.gates.gate2_runtime import (
    evaluate_gate2,
    parse_junit_report,
)
from cloudstate_bench.gates.gate3_security import (
    audit_plan_security,
    evaluate_gate3,
    parse_checkov_json,
    run_checkov_scan,
)
from cloudstate_bench.gates.gate4_finops import (
    estimate_plan_monthly_cost,
    evaluate_finops_plan,
    evaluate_gate4,
    parse_infracost_json,
    run_infracost_scan,
)
from cloudstate_bench.gates.runtime_helpers import (
    RuntimeContext,
    assert_access_denied,
    assert_role_allows,
    assert_role_denies,
    evaluate_role_permission,
)

__all__ = [
    "RuntimeContext",
    "assert_access_denied",
    "assert_role_allows",
    "assert_role_denies",
    "audit_plan_security",
    "estimate_plan_monthly_cost",
    "evaluate_finops_plan",
    "evaluate_gate1",
    "evaluate_gate2",
    "evaluate_gate3",
    "evaluate_gate4",
    "evaluate_plan_json",
    "evaluate_role_permission",
    "extract_protected_ids",
    "extract_protected_ids_any",
    "parse_checkov_json",
    "parse_infracost_json",
    "parse_junit_report",
    "run_checkov_scan",
    "run_infracost_scan",
]
