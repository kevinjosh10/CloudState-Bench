"""Unit tests for leaderboard data, Markdown taxonomy reports, and CLI."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

from typer.testing import CliRunner

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from cloudstate_bench.cli import app
from cloudstate_bench.leaderboard import (
    build_markdown_report,
    load_runs_from_dir,
    write_leaderboard_artifacts,
)
from cloudstate_bench.models import GateId, GateResult, TaskEvalResult
from cloudstate_bench.scorer import save_results_json


def _run(task_id: str, model: str, passed: bool) -> TaskEvalResult:
    gates = [
        GateResult(
            gate_id=g,
            passed=(True if passed else g != GateId.SECURITY_LEAST_PRIVILEGE),
            reason="ok" if passed else "failed",
        )
        for g in GateId
    ]
    return TaskEvalResult(
        task_id=task_id,
        model=model,
        passed=passed,
        gates=gates,
        cost_usd=0.05,
        latency_seconds=4.0,
    )


class TestLeaderboard(unittest.TestCase):
    """Tests for loading runs, building Markdown/JSON artifacts, and CLI."""

    def test_load_runs_and_write_artifacts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            res_dir = root / "results"
            save_results_json(
                [_run("01_t", "model-x", True), _run("02_t", "model-x", False)],
                res_dir / "model_x.json",
            )
            runs = load_runs_from_dir(res_dir)
            self.assertEqual(len(runs), 2)

            out_json = root / "docs" / "data" / "leaderboard.json"
            out_md = root / "results" / "LEADERBOARD.md"
            data = write_leaderboard_artifacts(runs, out_json=out_json, out_md=out_md)
            self.assertEqual(data["models_evaluated"], 1)
            self.assertTrue(out_json.is_file())
            self.assertTrue(out_md.is_file())

            md_text = out_md.read_text(encoding="utf-8")
            self.assertIn("`model-x`", md_text)
            self.assertIn("50.0%", md_text)
            self.assertEqual(build_markdown_report(data), md_text)

    def test_cli_build_leaderboard(self) -> None:
        runner = CliRunner()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            res_dir = root / "results"
            res_dir.mkdir()
            res_empty = runner.invoke(
                app, ["build-leaderboard", "--results-dir", str(res_dir)]
            )
            self.assertEqual(res_empty.exit_code, 1)

            save_results_json([_run("01_t", "model-y", True)], res_dir / "y.json")
            out_json = root / "lb.json"
            out_md = root / "lb.md"
            res_ok = runner.invoke(
                app,
                [
                    "build-leaderboard",
                    "--results-dir",
                    str(res_dir),
                    "--out-json",
                    str(out_json),
                    "--out-md",
                    str(out_md),
                ],
            )
            self.assertEqual(res_ok.exit_code, 0)
            self.assertIn("Leaderboard built", res_ok.stdout)
            parsed = json.loads(out_json.read_text(encoding="utf-8"))
            self.assertEqual(parsed["leaderboard"][0]["model"], "model-y")


if __name__ == "__main__":
    unittest.main()
