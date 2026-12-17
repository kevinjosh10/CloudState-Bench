"""Unit tests for Gate 4 (FinOps monthly cost estimator and resource constraints)."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from typer.testing import CliRunner

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from cloudstate_bench.cli import app
from cloudstate_bench.gates import (
    estimate_plan_monthly_cost,
    evaluate_finops_plan,
    evaluate_gate4,
    parse_infracost_json,
)
from cloudstate_bench.models import FinOpsSpec, GateId, TaskCategory, TaskSpec


def _plan(resources: list[dict]) -> dict:
    return {
        "planned_values": {
            "root_module": {
                "resources": resources,
            }
        }
    }


class TestGate4FinOps(unittest.TestCase):
    """Tests for deterministic AWS cost estimation and FinOps constraints."""

    def test_cost_estimation_breakdown(self) -> None:
        plan = _plan(
            [
                {"address": "aws_nat_gateway.az1", "type": "aws_nat_gateway", "values": {}},
                {"address": "aws_nat_gateway.az2", "type": "aws_nat_gateway", "values": {}},
                {
                    "address": "aws_db_instance.prod",
                    "type": "aws_db_instance",
                    "values": {
                        "instance_class": "db.t3.medium",
                        "allocated_storage": 100,
                        "multi_az": True,
                    },
                },
                {
                    "address": "aws_vpc_endpoint.s3",
                    "type": "aws_vpc_endpoint",
                    "values": {"vpc_endpoint_type": "Gateway"},
                },
            ]
        )
        total, breakdown, types = estimate_plan_monthly_cost(plan)
        # 2 * 42.85 + (49.64 + 11.50) * 2 = 85.70 + 122.28 = 207.98
        self.assertAlmostEqual(total, 207.98, places=2)
        self.assertEqual(len(breakdown), 3)
        self.assertIn("aws_vpc_endpoint", types)

    def test_budget_cap_and_banned_required_resources(self) -> None:
        bloated_plan = _plan(
            [
                {"address": "aws_nat_gateway.main", "type": "aws_nat_gateway", "values": {}},
                {
                    "address": "aws_instance.app",
                    "type": "aws_instance",
                    "values": {"instance_type": "m5.large"},
                },
            ]
        )
        spec = FinOpsSpec(
            max_monthly_usd=80.0,
            banned_resource_types=["aws_nat_gateway"],
            required_resource_types=["aws_vpc_endpoint"],
        )
        res = evaluate_finops_plan(bloated_plan, spec)
        self.assertFalse(res.passed)
        self.assertEqual(res.gate_id, GateId.FINOPS_CONSTRAINTS)
        self.assertEqual(len(res.violations), 3)

        optimized_plan = _plan(
            [
                {
                    "address": "aws_vpc_endpoint.s3",
                    "type": "aws_vpc_endpoint",
                    "values": {"vpc_endpoint_type": "Gateway"},
                },
                {
                    "address": "aws_instance.app",
                    "type": "aws_instance",
                    "values": {"instance_type": "t3.small"},
                },
            ]
        )
        res_ok = evaluate_finops_plan(optimized_plan, spec)
        self.assertTrue(res_ok.passed)
        self.assertAlmostEqual(res_ok.details["estimated_monthly_usd"], 15.18, places=2)

    def test_infracost_json_parser_and_override(self) -> None:
        raw = json.dumps({"totalMonthlyCost": "142.567"})
        parsed = parse_infracost_json(raw)
        self.assertEqual(parsed, 142.57)

        res = evaluate_finops_plan(
            _plan([]),
            FinOpsSpec(max_monthly_usd=100.0),
            infracost_monthly_usd=parsed,
        )
        self.assertFalse(res.passed)
        self.assertIn("142.57", res.violations[0])

    def test_evaluate_gate4_and_cli(self) -> None:
        runner = CliRunner()
        with tempfile.TemporaryDirectory() as tmp:
            workdir = Path(tmp)
            plan_path = workdir / "plan.json"
            plan_path.write_text(
                json.dumps(
                    _plan(
                        [
                            {
                                "address": "aws_db_instance.big",
                                "type": "aws_db_instance",
                                "values": {"instance_class": "db.r5.xlarge", "allocated_storage": 100},
                            }
                        ]
                    )
                ),
                encoding="utf-8",
            )
            spec = TaskSpec(
                id="04_finops_test",
                title="Optimize RDS spend",
                category=TaskCategory.FINOPS_SQUEEZE,
                finops=FinOpsSpec(max_monthly_usd=100.0),
            )
            with patch(
                "cloudstate_bench.gates.gate4_finops.run_infracost_scan",
                return_value=(False, None),
            ):
                res_fail = evaluate_gate4(
                    workdir=workdir,
                    spec=spec,
                    plan_json=json.loads(plan_path.read_text(encoding="utf-8")),
                )
                self.assertFalse(res_fail.passed)

            cli_fail = runner.invoke(
                app,
                [
                    "check-gate4",
                    "--workdir",
                    str(workdir),
                    "--plan-json",
                    str(plan_path),
                    "--max-monthly-usd",
                    "100.0",
                ],
            )
            self.assertEqual(cli_fail.exit_code, 1)

            cli_ok = runner.invoke(
                app,
                [
                    "check-gate4",
                    "--workdir",
                    str(workdir),
                    "--plan-json",
                    str(plan_path),
                    "--max-monthly-usd",
                    "500.0",
                ],
            )
            self.assertEqual(cli_ok.exit_code, 0)
            self.assertIn("PASS", cli_ok.stdout)


if __name__ == "__main__":
    unittest.main()
