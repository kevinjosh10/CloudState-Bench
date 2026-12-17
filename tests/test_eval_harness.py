"""Unit tests for AgentWorkspace path-jailing and multi-turn eval harness."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from typer.testing import CliRunner

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from cloudstate_bench.agent_tools import AgentWorkspace
from cloudstate_bench.cli import app
from cloudstate_bench.eval_harness import prepare_task_workspace, run_openai_compat_task
from cloudstate_bench.models import GateId, GateResult, TaskEvalResult
from cloudstate_bench.sandbox import MotoSandbox, SandboxBackend, SandboxConfig


def _passing_eval(task_id: str, model: str, turns: int = 2) -> TaskEvalResult:
    return TaskEvalResult(
        task_id=task_id,
        model=model,
        passed=True,
        gates=[GateResult(gate_id=g, passed=True, reason="ok") for g in GateId],
        turns_used=turns,
        prompt_tokens=150,
        completion_tokens=50,
        total_tokens=200,
        cost_usd=0.002,
        latency_seconds=1.5,
    )


class TestAgentWorkspace(unittest.TestCase):
    """Tests for sandboxed AgentWorkspace tools and anti-cheat path jail."""

    def test_path_jail_and_blocked_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            workdir = root / "workspace"
            workdir.mkdir()
            (root / "secret.txt").write_text("hidden", encoding="utf-8")
            (workdir / "main.tf").write_text("# tf\n", encoding="utf-8")
            (workdir / "cloudstate_override.tf.json").write_text("{}", encoding="utf-8")

            ws = AgentWorkspace(workdir=workdir, sandbox=MagicMock())

            self.assertEqual(ws.list_files(), "main.tf")
            self.assertIn("# tf", ws.read_file("main.tf"))

            with self.assertRaises(PermissionError):
                ws.read_file("../secret.txt")

            with self.assertRaises(PermissionError):
                ws.read_file("cloudstate_override.tf.json")

            with self.assertRaises(PermissionError):
                ws.write_file("cloudstate_override.tf.json", "hacked")

            self.assertIn("not allowed", ws.run_terraform("destroy"))

            msg = ws.dispatch_tool(
                "write_file",
                json.dumps({"path": "vars.tf", "content": 'variable "x" {}\n'}),
            )
            self.assertIn("Wrote", msg)
            self.assertTrue((workdir / "vars.tf").is_file())

    def test_query_aws_live_moto(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, MotoSandbox(SandboxConfig()) as sb:
            ws = AgentWorkspace(workdir=Path(tmp), sandbox=sb)
            sb.boto3_client("s3").create_bucket(Bucket="agent-tool-check")
            out = ws.query_aws("s3", "list_buckets", "{}")
            self.assertIn("agent-tool-check", out)


class TestEvalHarness(unittest.TestCase):
    """Tests for workspace preparation, OpenAI-compat loop, and run-eval CLI."""

    def _create_task(self, task_dir: Path) -> None:
        (task_dir / "workspace").mkdir(parents=True)
        (task_dir / "tests").mkdir(parents=True)
        (task_dir / "prompt.md").write_text("# Fix S3\nAdd encryption.\n", encoding="utf-8")
        (task_dir / "meta.yaml").write_text(
            "id: 08_eval_test\ntitle: Eval harness test task\n"
            "category: security_hardening\nfinops:\n  max_monthly_usd: 50.0\n",
            encoding="utf-8",
        )
        (task_dir / "workspace" / "main.tf").write_text("# initial\n", encoding="utf-8")
        (task_dir / "bootstrap.py").write_text(
            (
                "import json, os\n"
                "from pathlib import Path\n"
                "state = {'version': 4, 'resources': []}\n"
                "(Path(os.environ['CLOUDSTATE_WORKDIR']) / 'terraform.tfstate').write_text(json.dumps(state))\n"
            ),
            encoding="utf-8",
        )

    def test_prepare_task_workspace_runs_bootstrap(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            task_dir = root / "task"
            dest_dir = root / "dest"
            self._create_task(task_dir)

            sb = MagicMock()
            sb.endpoint_url = "http://127.0.0.1:4566"
            sb.config = SandboxConfig(backend=SandboxBackend.LOCALSTACK)
            sb.aws_env.return_value = {"AWS_ENDPOINT_URL": "http://127.0.0.1:4566"}

            baseline = prepare_task_workspace(task_dir, dest_dir, sb)
            self.assertIsNotNone(baseline)
            self.assertEqual(baseline["version"], 4)
            self.assertTrue((dest_dir / "cloudstate_override.tf.json").is_file())

    def test_run_openai_compat_task_multi_turn_loop(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            task_dir = Path(tmp) / "task"
            self._create_task(task_dir)

            turn1 = {
                "usage": {
                    "prompt_tokens": 90,
                    "completion_tokens": 30,
                    "total_tokens": 120,
                    "cost": 0.001,
                },
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [
                                {
                                    "id": "call_1",
                                    "type": "function",
                                    "function": {
                                        "name": "write_file",
                                        "arguments": {"path": "main.tf", "content": "# fixed\n"},
                                    },
                                }
                            ],
                        }
                    }
                ],
            }
            turn2 = {
                "usage": {
                    "prompt_tokens": 60,
                    "completion_tokens": 20,
                    "total_tokens": 80,
                    "cost": 0.001,
                },
                "choices": [{"message": {"role": "assistant", "content": "Done."}}],
            }

            with (
                patch(
                    "cloudstate_bench.eval_harness._post_chat_completion",
                    side_effect=[turn1, turn2],
                ),
                patch(
                    "cloudstate_bench.eval_harness.score_task",
                    side_effect=lambda **kw: _passing_eval("08_eval_test", kw["model_name"], kw["turns_used"]),
                ) as mock_score,
            ):
                res = run_openai_compat_task(
                    task_dir=task_dir,
                    model="openrouter/free-test",
                    base_url="https://openrouter.ai/api/v1",
                    api_key="sk-test",
                    backend=SandboxBackend.MOTO,
                )
                self.assertTrue(res.passed)
                self.assertEqual(res.turns_used, 2)
                self.assertEqual(mock_score.call_args.kwargs["prompt_tokens"], 150)
                self.assertEqual(mock_score.call_args.kwargs["completion_tokens"], 50)
                self.assertEqual(mock_score.call_args.kwargs["total_tokens"], 200)
                self.assertAlmostEqual(mock_score.call_args.kwargs["cost_usd"], 0.002, places=6)

    def test_cli_run_eval(self) -> None:
        runner = CliRunner()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tasks_dir = root / "tasks"
            self._create_task(tasks_dir / "08_eval_test")
            out_json = root / "results" / "out.json"

            with patch.dict(os.environ, {"OPENROUTER_API_KEY": ""}, clear=False):
                res_no_key = runner.invoke(
                    app,
                    ["run-eval", "--tasks-dir", str(tasks_dir), "--model", "test-m"],
                )
                self.assertEqual(res_no_key.exit_code, 1)

            with (
                patch.dict(os.environ, {"OPENROUTER_API_KEY": "sk-ok"}, clear=False),
                patch(
                    "cloudstate_bench.cli.run_openai_compat_task",
                    return_value=_passing_eval("08_eval_test", "test-m"),
                ),
            ):
                res_ok = runner.invoke(
                    app,
                    [
                        "run-eval",
                        "--tasks-dir",
                        str(tasks_dir),
                        "--model",
                        "test-m",
                        "--out-json",
                        str(out_json),
                    ],
                )
                self.assertEqual(res_ok.exit_code, 0)
                self.assertTrue(out_json.is_file())
                self.assertIn("pass_rate=100.0%", res_ok.stdout)
                self.assertIn("Total Tokens", res_ok.stdout)
                self.assertIn("Gate 1 (State)", res_ok.stdout)


if __name__ == "__main__":
    unittest.main()
