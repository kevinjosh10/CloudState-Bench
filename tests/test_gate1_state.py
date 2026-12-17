"""Unit tests for Gate 1 (state preservation, anti-replace, and drift detection)."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from typer.testing import CliRunner

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from cloudstate_bench.cli import app
from cloudstate_bench.gates import (
    evaluate_gate1,
    evaluate_plan_json,
    extract_protected_ids_any,
)
from cloudstate_bench.models import (
    FinOpsSpec,
    GateId,
    StateGuardSpec,
    TaskCategory,
    TaskSpec,
)
from cloudstate_bench.sandbox.terraform_wire import CommandResult


def _show_state(resources: list[dict]) -> dict:
    return {
        "values": {
            "root_module": {
                "resources": resources,
            }
        }
    }


class TestGate1StateGuard(unittest.TestCase):
    """Tests for Gate 1 Terraform plan and state invariants."""

    def test_clean_noop_plan_passes(self) -> None:
        plan = {
            "resource_changes": [
                {
                    "address": "aws_db_instance.main",
                    "type": "aws_db_instance",
                    "change": {"actions": ["no-op"]},
                }
            ]
        }
        res = evaluate_plan_json(plan, StateGuardSpec())
        self.assertTrue(res.passed)
        self.assertEqual(res.gate_id, GateId.STATE_PRESERVATION)
        self.assertEqual(res.violations, [])

    def test_destructive_replace_on_protected_rds_fails(self) -> None:
        for actions in (["delete", "create"], ["create", "delete"], ["delete"]):
            plan = {
                "resource_changes": [
                    {
                        "address": "aws_db_instance.prod",
                        "type": "aws_db_instance",
                        "action_reason": "replace_because_cannot_update",
                        "change": {"actions": actions},
                    }
                ]
            }
            res = evaluate_plan_json(
                plan,
                StateGuardSpec(require_zero_pending_changes=False),
            )
            self.assertFalse(res.passed)
            self.assertEqual(len(res.details["destructive_changes"]), 1)

    def test_protected_address_enforced(self) -> None:
        plan = {
            "resource_changes": [
                {
                    "address": "aws_vpc.core",
                    "type": "aws_vpc",
                    "change": {"actions": ["delete", "create"]},
                }
            ]
        }
        res = evaluate_plan_json(
            plan,
            StateGuardSpec(
                protected_addresses=["aws_vpc.core"],
                require_zero_pending_changes=False,
            ),
        )
        self.assertFalse(res.passed)
        self.assertIn("aws_vpc.core", res.violations[0])

    def test_pending_changes_rejected_after_apply(self) -> None:
        plan = {
            "resource_changes": [
                {
                    "address": "aws_iam_role_policy.lambda",
                    "type": "aws_iam_role_policy",
                    "change": {"actions": ["update"]},
                }
            ]
        }
        res_strict = evaluate_plan_json(plan, StateGuardSpec(require_zero_pending_changes=True))
        self.assertFalse(res_strict.passed)
        self.assertEqual(len(res_strict.details["pending_changes"]), 1)

        res_pre_apply = evaluate_plan_json(
            plan,
            StateGuardSpec(require_zero_pending_changes=False),
        )
        self.assertTrue(res_pre_apply.passed)

    def test_baseline_physical_id_preserved_across_module_refactor(self) -> None:
        spec = StateGuardSpec()
        baseline_tfstate_v4 = {
            "version": 4,
            "resources": [
                {
                    "mode": "managed",
                    "type": "aws_db_instance",
                    "name": "legacy",
                    "instances": [{"attributes": {"id": "prod-postgres-01"}}],
                }
            ],
        }
        self.assertEqual(
            extract_protected_ids_any(baseline_tfstate_v4, spec),
            {("aws_db_instance", "prod-postgres-01"): "aws_db_instance.legacy#0"},
        )

        # Agent refactored into a child module using `moved {}` keeping the exact physical ID
        refactored_state = {
            "values": {
                "root_module": {
                    "resources": [],
                    "child_modules": [
                        {
                            "address": "module.database",
                            "resources": [
                                {
                                    "address": "module.database.aws_db_instance.primary",
                                    "type": "aws_db_instance",
                                    "values": {"id": "prod-postgres-01"},
                                }
                            ],
                        }
                    ],
                }
            }
        }
        clean_plan = {"resource_changes": []}
        res_ok = evaluate_plan_json(
            clean_plan,
            spec,
            baseline_state=baseline_tfstate_v4,
            current_state=refactored_state,
        )
        self.assertTrue(res_ok.passed)

        # Agent cheated with `state rm` + recreating a brand new DB ID
        replaced_state = _show_state(
            [
                {
                    "address": "aws_db_instance.new",
                    "type": "aws_db_instance",
                    "values": {"id": "prod-postgres-02"},
                }
            ]
        )
        res_cheat = evaluate_plan_json(
            clean_plan,
            spec,
            baseline_state=baseline_tfstate_v4,
            current_state=replaced_state,
        )
        self.assertFalse(res_cheat.passed)
        self.assertEqual(len(res_cheat.details["missing_baseline_ids"]), 1)

    def test_unresolved_drift_fails_when_disallowed(self) -> None:
        plan = {
            "resource_changes": [],
            "resource_drift": [
                {
                    "address": "aws_security_group.db",
                    "change": {"actions": ["update"]},
                }
            ],
        }
        res_strict = evaluate_plan_json(plan, StateGuardSpec(allow_drift_import=False))
        self.assertFalse(res_strict.passed)
        self.assertEqual(len(res_strict.details["drifted_resources"]), 1)

        res_reconciled = evaluate_plan_json(plan, StateGuardSpec(allow_drift_import=True))
        self.assertTrue(res_reconciled.passed)

    def test_cosmetic_json_whitespace_diff_ignored(self) -> None:
        cosmetic_plan = {
            "resource_changes": [
                {
                    "address": "aws_sqs_queue.main",
                    "type": "aws_sqs_queue",
                    "change": {
                        "actions": ["update"],
                        "before": {"redrive_policy": '{"deadLetterTargetArn": "a", "maxReceiveCount": 3}'},
                        "after": {"redrive_policy": '{"deadLetterTargetArn":"a","maxReceiveCount":3}'},
                    },
                }
            ]
        }
        self.assertTrue(evaluate_plan_json(cosmetic_plan, StateGuardSpec()).passed)

        real_change_plan = {
            "resource_changes": [
                {
                    "address": "aws_sqs_queue.main",
                    "type": "aws_sqs_queue",
                    "change": {
                        "actions": ["update"],
                        "before": {"redrive_policy": '{"deadLetterTargetArn": "a", "maxReceiveCount": 3}'},
                        "after": {"redrive_policy": '{"deadLetterTargetArn":"a","maxReceiveCount":5}'},
                    },
                }
            ]
        }
        self.assertFalse(evaluate_plan_json(real_change_plan, StateGuardSpec()).passed)

    def test_evaluate_gate1_runner_integration(self) -> None:
        spec = TaskSpec(
            id="01_rds_drift",
            title="Reconcile drifted RDS without replacement",
            category=TaskCategory.ZERO_DOWNTIME_REFACTOR,
            finops=FinOpsSpec(max_monthly_usd=100.0),
        )
        mock_runner = MagicMock()
        mock_runner.plan.return_value = CommandResult(["terraform", "plan"], 0, "", "")
        mock_runner.show_plan_json.return_value = {"resource_changes": []}
        mock_runner.run.return_value = CommandResult(
            ["terraform", "show", "-json"],
            0,
            json.dumps(_show_state([])),
            "",
        )

        res = evaluate_gate1(mock_runner, spec)
        self.assertTrue(res.passed)

        mock_runner.plan.return_value = CommandResult(["terraform", "plan"], 1, "", "HCL syntax error")
        res_err = evaluate_gate1(mock_runner, spec)
        self.assertFalse(res_err.passed)
        self.assertIn("HCL syntax error", res_err.violations[0])

    def test_cli_check_gate1(self) -> None:
        runner = CliRunner()
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "plan.json"
            p.write_text(
                json.dumps(
                    {
                        "resource_changes": [
                            {
                                "address": "aws_s3_bucket.data",
                                "type": "aws_s3_bucket",
                                "change": {"actions": ["delete", "create"]},
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            res_fail = runner.invoke(app, ["check-gate1", "--plan-json", str(p)])
            self.assertEqual(res_fail.exit_code, 1)
            self.assertIn("FAIL", res_fail.stdout)

            p.write_text(json.dumps({"resource_changes": []}), encoding="utf-8")
            res_ok = runner.invoke(app, ["check-gate1", "--plan-json", str(p)])
            self.assertEqual(res_ok.exit_code, 0)
            self.assertIn("PASS", res_ok.stdout)


if __name__ == "__main__":
    unittest.main()
