"""Unit tests for CloudState-Bench schemas, task loader, and CLI."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

from pydantic import ValidationError
from typer.testing import CliRunner

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from cloudstate_bench import __version__
from cloudstate_bench.cli import app
from cloudstate_bench.models import (
    DifficultyTier,
    GateId,
    GateResult,
    TaskCategory,
    TaskEvalResult,
    TaskSpec,
    discover_tasks,
    load_task_spec,
)


def _all_gates(failing: set[GateId] | None = None) -> list[GateResult]:
    failing = failing or set()
    return [
        GateResult(
            gate_id=gate_id,
            passed=gate_id not in failing,
            reason="ok" if gate_id not in failing else f"failed {gate_id.value}",
        )
        for gate_id in GateId
    ]


class TestTaskSchemas(unittest.TestCase):
    """Tests for Pydantic models and invariants."""

    def test_valid_task_spec_defaults(self) -> None:
        spec = TaskSpec(
            id="01_zero_downtime_rds",
            title="Zero-downtime RDS subnet migration",
            category=TaskCategory.ZERO_DOWNTIME_REFACTOR,
            finops={"max_monthly_usd": 120.0},
        )
        self.assertEqual(spec.difficulty, DifficultyTier.HARD)
        self.assertIn("aws_db_instance", spec.state_guard.protected_resource_types)
        self.assertTrue(spec.security.forbid_wildcard_iam)

    def test_invalid_task_spec_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            TaskSpec(
                id="INVALID-ID!",
                title="Bad ID",
                category=TaskCategory.FINOPS_SQUEEZE,
                finops={"max_monthly_usd": 50.0},
            )

        with self.assertRaises(ValidationError):
            TaskSpec(
                id="valid_id",
                title="Zero budget invalid",
                category=TaskCategory.FINOPS_SQUEEZE,
                finops={"max_monthly_usd": 0.0},
            )

    def test_task_eval_result_all_or_nothing_invariant(self) -> None:
        passed_result = TaskEvalResult(
            task_id="01_test",
            model="test-model",
            passed=True,
            gates=_all_gates(),
        )
        self.assertIsNone(passed_result.primary_failure_gate)

        failed_result = TaskEvalResult(
            task_id="01_test",
            model="test-model",
            passed=False,
            gates=_all_gates({GateId.SECURITY_LEAST_PRIVILEGE}),
        )
        self.assertEqual(failed_result.primary_failure_gate, GateId.SECURITY_LEAST_PRIVILEGE)

        with self.assertRaises(ValidationError):
            TaskEvalResult(
                task_id="01_test",
                model="test-model",
                passed=True,
                gates=_all_gates({GateId.FINOPS_CONSTRAINTS}),
            )

        with self.assertRaises(ValidationError):
            TaskEvalResult(
                task_id="01_test",
                model="test-model",
                passed=True,
                gates=_all_gates()[:-1],
            )


class TestTaskLoaderAndCli(unittest.TestCase):
    """Tests for task directory discovery and CLI commands."""

    def setUp(self) -> None:
        self.runner = CliRunner()

    def _create_sample_task(self, parent: Path, name: str = "01_sample") -> Path:
        task_dir = parent / name
        task_dir.mkdir(parents=True)
        (task_dir / "prompt.md").write_text("# Task\nFix the IAM policy.\n", encoding="utf-8")
        (task_dir / "meta.yaml").write_text(
            "\n".join(
                [
                    "id: 01_sample",
                    "title: Fix broken IAM policy without downtime",
                    "category: iam_kms_vpc_debug",
                    "difficulty: extreme",
                    "finops:",
                    "  max_monthly_usd: 75.0",
                ]
            ),
            encoding="utf-8",
        )
        return task_dir

    def test_load_and_discover_tasks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._create_sample_task(root)
            tasks = discover_tasks(root)
            self.assertEqual(len(tasks), 1)
            self.assertEqual(tasks[0][1].id, "01_sample")

    def test_missing_prompt_raises(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            task_dir = Path(tmp) / "broken"
            task_dir.mkdir()
            (task_dir / "meta.yaml").write_text("id: broken\n", encoding="utf-8")
            with self.assertRaises(FileNotFoundError):
                load_task_spec(task_dir)

    def test_cli_commands(self) -> None:
        res_ver = self.runner.invoke(app, ["version"])
        self.assertEqual(res_ver.exit_code, 0)
        self.assertIn(__version__, res_ver.stdout)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._create_sample_task(root)

            res_list = self.runner.invoke(app, ["list-tasks", "--tasks-dir", str(root)])
            self.assertEqual(res_list.exit_code, 0)
            self.assertIn("01_sample", res_list.stdout)

            res_val = self.runner.invoke(app, ["validate-schemas", "--tasks-dir", str(root)])
            self.assertEqual(res_val.exit_code, 0)
            self.assertIn("OK", res_val.stdout)

            bad_dir = root / "02_bad"
            bad_dir.mkdir()
            res_bad = self.runner.invoke(app, ["validate-schemas", "--tasks-dir", str(root)])
            self.assertEqual(res_bad.exit_code, 1)
            self.assertIn("FAIL", res_bad.stdout)


if __name__ == "__main__":
    unittest.main()
