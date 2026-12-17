"""Unit and live-Moto integration tests for the CloudState-Bench AWS sandbox."""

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
from cloudstate_bench.sandbox import (
    LocalStackSandbox,
    MotoSandbox,
    SandboxBackend,
    SandboxConfig,
    TerraformRunner,
    build_override_payload,
    create_sandbox,
    find_iac_binary,
    write_terraform_override,
)


class TestSandboxConfigAndOverride(unittest.TestCase):
    """Tests for sandbox factories, LocalStack adapter, and Terraform overrides."""

    def test_create_sandbox_factory(self) -> None:
        moto_sb = create_sandbox(SandboxConfig(backend=SandboxBackend.MOTO))
        self.assertIsInstance(moto_sb, MotoSandbox)

        ls_sb = create_sandbox(SandboxConfig(backend=SandboxBackend.LOCALSTACK))
        self.assertIsInstance(ls_sb, LocalStackSandbox)
        self.assertEqual(ls_sb.endpoint_url, "http://127.0.0.1:4566")

    def test_localstack_endpoint_override_and_health(self) -> None:
        cfg = SandboxConfig(
            backend=SandboxBackend.LOCALSTACK,
            endpoint_url_override="http://localstack:4566/",
            startup_timeout_seconds=0.3,
        )
        sb = LocalStackSandbox(cfg)
        self.assertEqual(sb.endpoint_url, "http://localstack:4566")

        with patch("urllib.request.urlopen") as mock_open:
            mock_open.return_value.__enter__.return_value.status = 200
            self.assertTrue(sb.is_healthy())
            self.assertIs(sb.start(), sb)

    def test_write_terraform_override_json(self) -> None:
        sb = LocalStackSandbox(
            SandboxConfig(
                backend=SandboxBackend.LOCALSTACK,
                region="us-west-2",
                port=4566,
            )
        )
        with tempfile.TemporaryDirectory() as tmp:
            workdir = Path(tmp)
            override_path = write_terraform_override(workdir, sb)
            self.assertTrue(override_path.is_file())
            parsed = json.loads(override_path.read_text(encoding="utf-8"))
            aws_cfg = parsed["provider"]["aws"][0]
            self.assertEqual(aws_cfg["region"], "us-west-2")
            self.assertTrue(aws_cfg["s3_use_path_style"])
            self.assertTrue(aws_cfg["skip_credentials_validation"])
            endpoints = aws_cfg["endpoints"][0]
            self.assertEqual(endpoints["s3"], "http://127.0.0.1:4566")
            self.assertEqual(endpoints["iam"], "http://127.0.0.1:4566")
            self.assertEqual(endpoints["rds"], "http://127.0.0.1:4566")

            expected = build_override_payload(sb)
            self.assertEqual(parsed, expected)

    def test_terraform_runner_env_injection(self) -> None:
        sb = LocalStackSandbox(SandboxConfig(backend=SandboxBackend.LOCALSTACK))
        with tempfile.TemporaryDirectory() as tmp:
            runner = TerraformRunner(
                workdir=Path(tmp),
                sandbox=sb,
                binary="terraform",
                plugin_cache_dir=Path(tmp) / "tf_cache",
            )
            env = runner._build_env()
            self.assertEqual(env["TF_IN_AUTOMATION"], "1")
            self.assertEqual(env["AWS_ENDPOINT_URL"], "http://127.0.0.1:4566")
            self.assertEqual(env["AWS_EC2_METADATA_DISABLED"], "true")
            self.assertTrue((Path(tmp) / "tf_cache").is_dir())

    def test_find_iac_binary_missing_raises(self) -> None:
        with patch("shutil.which", return_value=None):
            with self.assertRaises(FileNotFoundError):
                find_iac_binary()


class TestMotoSandboxLive(unittest.TestCase):
    """Live subprocess integration tests against MotoSandbox."""

    def test_moto_lifecycle_boto3_and_reset(self) -> None:
        with MotoSandbox(SandboxConfig(region="us-east-1")) as sb:
            self.assertTrue(sb.is_healthy())
            s3 = sb.boto3_client("s3")
            s3.create_bucket(Bucket="cloudstate-unit-bucket")
            buckets = [b["Name"] for b in s3.list_buckets().get("Buckets", [])]
            self.assertEqual(buckets, ["cloudstate-unit-bucket"])

            sb.reset()
            buckets_after = [b["Name"] for b in s3.list_buckets().get("Buckets", [])]
            self.assertEqual(buckets_after, [])

        self.assertFalse(sb.is_healthy())

    def test_cli_sandbox_check(self) -> None:
        runner = CliRunner()
        res = runner.invoke(app, ["sandbox-check", "--backend", "moto"])
        self.assertEqual(res.exit_code, 0)
        self.assertIn("Sandbox OK", res.stdout)


if __name__ == "__main__":
    unittest.main()
