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
    "evaluate_gate1",
    "evaluate_gate2",
    "evaluate_plan_json",
    "evaluate_role_permission",
    "extract_protected_ids",
    "extract_protected_ids_any",
    "parse_junit_report",
]
