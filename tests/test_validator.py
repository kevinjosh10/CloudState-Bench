"""Unit tests for the zero-cost task validation pipeline."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from typer.testing import CliRunner

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from cloudstate_bench.cli import app
from cloudstate_bench.models import GateId, GateResult, TaskEvalResult
from cloudstate_bench.sandbox import SandboxConfig
from cloudstate_bench.validator import (
    TaskValidationReport,
    validate_all_tasks,
    validate_single_task,
)


def _mock_sandbox() -> MagicMock:
    sb = MagicMock()
    sb.endpoint_url = "http://127.0.0.1:4566"
    sb.config = SandboxConfig()
    sb.aws_env.return_value = {"AWS_ENDPOINT_URL": "http://127.0.0.1:4566"}
    return sb


def _eval_result(task_id: str, passed: bool, fail_gate: GateId | None = None) -> TaskEvalResult:
    gates = [
        GateResult(
            gate_id=g,
            passed=(True if passed else g != fail_gate),
            reason="ok" if (passed or g != fail_gate) else "failed",
        )
        for g in GateId
    ]
    return TaskEvalResult(
        task_id=task_id,
        model="test",
        passed=passed,
        gates=gates,
    )


def _scaffold_task(task_dir: Path, with_solution: bool = True) -> None:
    (task_dir / "workspace").mkdir(parents=True)
    (task_dir / "tests").mkdir(parents=True)
    (task_dir / "prompt.md").write_text("# Task\nHarden bucket.\n", encoding="utf-8")
    (task_dir / "meta.yaml").write_text(
        "id: 09_val_test\ntitle: Zero-cost validator test task\n"
        "category: security_hardening\nfinops:\n  max_monthly_usd: 50.0\n",
        encoding="utf-8",
    )
    (task_dir / "workspace" / "main.tf").write_text("# broken\n", encoding="utf-8")
    if with_solution:
        (task_dir / "solution").mkdir(parents=True)
        (task_dir / "solution" / "main.tf").write_text("# fixed\n", encoding="utf-8")
        (task_dir / "solution" / "solve.py").write_text(
            "from pathlib import Path\nPath('solved.marker').write_text('ok')\n",
            encoding="utf-8",
        )


class TestTaskValidator(unittest.TestCase):
    """Tests for validate_single_task, validate_all_tasks, and CLI validate-tasks."""

    def test_missing_solution_is_invalid(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            task_dir = Path(tmp) / "09_val_test"
            _scaffold_task(task_dir, with_solution=False)
            rep = validate_single_task(task_dir)
            self.assertFalse(rep.valid)
            self.assertIn("solution", rep.error or "")

    def test_baseline_passing_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            task_dir = Path(tmp) / "09_val_test"
            _scaffold_task(task_dir, with_solution=True)

            with (
                patch("cloudstate_bench.validator.create_sandbox") as mock_sb,
                patch(
                    "cloudstate_bench.validator.score_task",
                    return_value=_eval_result("09_val_test", True),
                ),
            ):
                mock_sb.return_value.__enter__.return_value = _mock_sandbox()
                rep = validate_single_task(task_dir)
                self.assertFalse(rep.valid)
                self.assertIn("already passed", rep.error or "")

    def test_baseline_fail_and_solution_pass_is_valid(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tasks_root = Path(tmp) / "tasks"
            task_dir = tasks_root / "09_val_test"
            _scaffold_task(task_dir, with_solution=True)

            with (
                patch("cloudstate_bench.validator.create_sandbox") as mock_sb,
                patch(
                    "cloudstate_bench.validator.score_task",
                    side_effect=[
                        _eval_result("09_val_test", False, GateId.SECURITY_LEAST_PRIVILEGE),
                        _eval_result("09_val_test", True),
                    ],
                ),
            ):
                mock_sb.return_value.__enter__.return_value = _mock_sandbox()
                reports = validate_all_tasks(tasks_root)
                self.assertEqual(len(reports), 1)
                self.assertTrue(reports[0].valid)
                self.assertEqual(
                    reports[0].baseline_result.primary_failure_gate,
                    GateId.SECURITY_LEAST_PRIVILEGE,
                )

    def test_cli_validate_tasks(self) -> None:
        runner = CliRunner()
        with tempfile.TemporaryDirectory() as tmp:
            tasks_root = Path(tmp) / "tasks"
            _scaffold_task(tasks_root / "09_val_test", with_solution=True)

            valid_rep = TaskValidationReport(
                task_id="09_val_test",
                valid=True,
                baseline_result=_eval_result("09_val_test", False, GateId.RUNTIME_BEHAVIOR),
                solution_result=_eval_result("09_val_test", True),
            )
            with patch("cloudstate_bench.cli.validate_all_tasks", return_value=[valid_rep]):
                res_ok = runner.invoke(app, ["validate-tasks", "--tasks-dir", str(tasks_root)])
                self.assertEqual(res_ok.exit_code, 0)
                self.assertIn("VALID", res_ok.stdout)

            bad_rep = TaskValidationReport(task_id="09_val_test", valid=False, error="broken")
            with patch("cloudstate_bench.cli.validate_all_tasks", return_value=[bad_rep]):
                res_bad = runner.invoke(app, ["validate-tasks", "--tasks-dir", str(tasks_root)])
                self.assertEqual(res_bad.exit_code, 1)
                self.assertIn("INVALID", res_bad.stdout)


if __name__ == "__main__":
    unittest.main()
