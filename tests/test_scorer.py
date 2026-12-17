"""Unit tests for the unified 4-gate composite scorer and taxonomy aggregator."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from typer.testing import CliRunner

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from cloudstate_bench.cli import app
from cloudstate_bench.models import GateId, GateResult, TaskEvalResult
from cloudstate_bench.scorer import aggregate_results, save_results_json, score_task


def _gate(gid: GateId, passed: bool) -> GateResult:
    return GateResult(
        gate_id=gid,
        passed=passed,
        reason="ok" if passed else f"failed {gid.value}",
        violations=[] if passed else [f"violation in {gid.value}"],
    )


def _write_task(task_dir: Path) -> None:
    task_dir.mkdir(parents=True, exist_ok=True)
    (task_dir / "prompt.md").write_text("# Task\nSolve it.\n", encoding="utf-8")
    (task_dir / "meta.yaml").write_text(
        "id: 01_composite\ntitle: Composite scorer test task\n"
        "category: security_hardening\nfinops:\n  max_monthly_usd: 100.0\n",
        encoding="utf-8",
    )


class TestCompositeScorer(unittest.TestCase):
    """Tests for score_task, aggregate_results, save_results_json, and CLI."""

    def test_score_task_all_pass_and_single_gate_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            task_dir = root / "task"
            workdir = root / "work"
            workdir.mkdir()
            _write_task(task_dir)

            mock_sb = MagicMock()
            with (
                patch("cloudstate_bench.scorer.TerraformRunner") as mock_runner_cls,
                patch(
                    "cloudstate_bench.scorer.evaluate_gate1",
                    return_value=_gate(GateId.STATE_PRESERVATION, True),
                ),
                patch(
                    "cloudstate_bench.scorer.evaluate_gate2",
                    return_value=_gate(GateId.RUNTIME_BEHAVIOR, True),
                ),
                patch(
                    "cloudstate_bench.scorer.evaluate_gate3",
                    return_value=_gate(GateId.SECURITY_LEAST_PRIVILEGE, True),
                ),
                patch(
                    "cloudstate_bench.scorer.evaluate_gate4",
                    return_value=_gate(GateId.FINOPS_CONSTRAINTS, True),
                ),
            ):
                mock_runner_cls.return_value.workdir = workdir
                res_ok = score_task(
                    task_dir=task_dir,
                    workdir=workdir,
                    sandbox=mock_sb,
                    model_name="model-a",
                    cost_usd=0.12,
                    turns_used=6,
                )
                self.assertTrue(res_ok.passed)
                self.assertIsNone(res_ok.primary_failure_gate)
                self.assertEqual(len(res_ok.gates), 4)

            with (
                patch("cloudstate_bench.scorer.TerraformRunner") as mock_runner_cls,
                patch(
                    "cloudstate_bench.scorer.evaluate_gate1",
                    return_value=_gate(GateId.STATE_PRESERVATION, True),
                ),
                patch(
                    "cloudstate_bench.scorer.evaluate_gate2",
                    return_value=_gate(GateId.RUNTIME_BEHAVIOR, True),
                ),
                patch(
                    "cloudstate_bench.scorer.evaluate_gate3",
                    return_value=_gate(GateId.SECURITY_LEAST_PRIVILEGE, False),
                ),
                patch(
                    "cloudstate_bench.scorer.evaluate_gate4",
                    return_value=_gate(GateId.FINOPS_CONSTRAINTS, True),
                ),
            ):
                mock_runner_cls.return_value.workdir = workdir
                res_fail = score_task(
                    task_dir=task_dir,
                    workdir=workdir,
                    sandbox=mock_sb,
                    model_name="model-b",
                )
                self.assertFalse(res_fail.passed)
                self.assertEqual(
                    res_fail.primary_failure_gate,
                    GateId.SECURITY_LEAST_PRIVILEGE,
                )

    def test_aggregate_results_leaderboard_and_taxonomy(self) -> None:
        r1 = TaskEvalResult(
            task_id="t1",
            model="cheap-winner",
            passed=True,
            gates=[_gate(g, True) for g in GateId],
            cost_usd=0.10,
            latency_seconds=5.0,
            turns_used=4,
        )
        r2 = TaskEvalResult(
            task_id="t2",
            model="cheap-winner",
            passed=False,
            gates=[
                _gate(GateId.STATE_PRESERVATION, False),
                _gate(GateId.RUNTIME_BEHAVIOR, True),
                _gate(GateId.SECURITY_LEAST_PRIVILEGE, True),
                _gate(GateId.FINOPS_CONSTRAINTS, True),
            ],
            cost_usd=0.20,
            latency_seconds=7.0,
            turns_used=8,
        )
        r3 = TaskEvalResult(
            task_id="t1",
            model="pricey-winner",
            passed=True,
            gates=[_gate(g, True) for g in GateId],
            cost_usd=1.00,
            latency_seconds=10.0,
            turns_used=10,
        )
        r4 = TaskEvalResult(
            task_id="t2",
            model="pricey-winner",
            passed=False,
            gates=[
                _gate(GateId.STATE_PRESERVATION, True),
                _gate(GateId.RUNTIME_BEHAVIOR, True),
                _gate(GateId.SECURITY_LEAST_PRIVILEGE, False),
                _gate(GateId.FINOPS_CONSTRAINTS, True),
            ],
            cost_usd=1.00,
            latency_seconds=10.0,
            turns_used=12,
        )

        summary = aggregate_results([r3, r4, r1, r2])
        self.assertEqual(summary["total_runs"], 4)
        self.assertEqual(summary["models_evaluated"], 2)
        lb = summary["leaderboard"]
        # Both have 0.5 pass rate; cheap-winner sorts first on lower avg_cost_usd
        self.assertEqual(lb[0]["model"], "cheap-winner")
        self.assertEqual(lb[0]["pass_rate"], 0.5)
        self.assertEqual(
            lb[0]["primary_failure_breakdown"][GateId.STATE_PRESERVATION.value],
            1,
        )
        self.assertEqual(
            lb[1]["primary_failure_breakdown"][GateId.SECURITY_LEAST_PRIVILEGE.value],
            1,
        )

        with tempfile.TemporaryDirectory() as tmp:
            out_file = Path(tmp) / "results.json"
            save_results_json([r1, r2], out_file)
            loaded = json.loads(out_file.read_text(encoding="utf-8"))
            self.assertEqual(loaded["summary"]["total_runs"], 2)
            self.assertEqual(len(loaded["runs"]), 2)

    def test_cli_score_task_command(self) -> None:
        runner = CliRunner()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            task_dir = root / "task"
            workdir = root / "work"
            workdir.mkdir()
            _write_task(task_dir)
            out_json = root / "out" / "score.json"

            fake_pass = TaskEvalResult(
                task_id="01_composite",
                model="test-cli",
                passed=True,
                gates=[_gate(g, True) for g in GateId],
            )
            with (
                patch("cloudstate_bench.cli.create_sandbox") as mock_sb_ctx,
                patch("cloudstate_bench.cli.score_task", return_value=fake_pass),
            ):
                mock_sb_ctx.return_value.__enter__.return_value = MagicMock()
                res_ok = runner.invoke(
                    app,
                    [
                        "score-task",
                        "--task-dir",
                        str(task_dir),
                        "--workdir",
                        str(workdir),
                        "--out-json",
                        str(out_json),
                    ],
                )
                self.assertEqual(res_ok.exit_code, 0)
                self.assertIn("PASS", res_ok.stdout)
                self.assertTrue(out_json.is_file())


if __name__ == "__main__":
    unittest.main()
