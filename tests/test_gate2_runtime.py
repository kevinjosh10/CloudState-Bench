"""Unit and live-Moto integration tests for Gate 2 runtime behavioral evaluation."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from botocore.exceptions import ClientError
from typer.testing import CliRunner

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from cloudstate_bench.cli import app
from cloudstate_bench.gates import (
    RuntimeContext,
    assert_access_denied,
    assert_role_allows,
    assert_role_denies,
    evaluate_gate2,
    parse_junit_report,
)
from cloudstate_bench.gates.runtime_helpers import _evaluate_policy_list
from cloudstate_bench.models import FinOpsSpec, GateId, TaskCategory, TaskSpec
from cloudstate_bench.sandbox import MotoSandbox, SandboxConfig


def _sample_spec(task_id: str = "02_runtime_test") -> TaskSpec:
    return TaskSpec(
        id=task_id,
        title="Verify runtime positive and negative IAM behavior",
        category=TaskCategory.IAM_KMS_VPC_DEBUG,
        finops=FinOpsSpec(max_monthly_usd=50.0),
    )


class TestRuntimeHelpersAndParser(unittest.TestCase):
    """Tests for RuntimeContext, assert_access_denied, and JUnit XML parsing."""

    def test_runtime_context_from_env_unwraps_terraform_outputs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_file = Path(tmp) / "outputs.json"
            out_file.write_text(
                json.dumps(
                    {
                        "bucket_name": {"value": "prod-bucket", "type": "string"},
                        "raw_flag": True,
                    }
                ),
                encoding="utf-8",
            )
            env_patch = {
                "CLOUDSTATE_ENDPOINT_URL": "http://127.0.0.1:5000/",
                "CLOUDSTATE_REGION": "eu-west-1",
                "CLOUDSTATE_TF_OUTPUTS_FILE": str(out_file),
                "CLOUDSTATE_WORKDIR": tmp,
            }
            with patch.dict(os.environ, env_patch, clear=False):
                ctx = RuntimeContext.from_env()
                self.assertEqual(ctx.endpoint_url, "http://127.0.0.1:5000")
                self.assertEqual(ctx.region, "eu-west-1")
                self.assertEqual(ctx.output("bucket_name"), "prod-bucket")
                self.assertIs(ctx.output("raw_flag"), True)

    def test_assert_access_denied_positive_and_negative(self) -> None:
        def denied_call() -> None:
            raise ClientError(
                {"Error": {"Code": "AccessDenied", "Message": "Denied"}},
                "PutObject",
            )

        exc = assert_access_denied(denied_call)
        self.assertEqual(exc.response["Error"]["Code"], "AccessDenied")

        with self.assertRaises(AssertionError):
            assert_access_denied(lambda: "unexpected_success")

        def unrelated_error() -> None:
            raise ClientError(
                {"Error": {"Code": "NoSuchBucket", "Message": "Missing"}},
                "GetObject",
            )

        with self.assertRaises(AssertionError):
            assert_access_denied(unrelated_error)

    def test_parse_junit_report_counts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            xml_path = Path(tmp) / "junit.xml"
            xml_path.write_text(
                (
                    '<testsuites><testsuite name="pytest" tests="3" failures="1" '
                    'errors="0" skipped="1">'
                    '<testcase classname="t" name="test_ok"/>'
                    '<testcase classname="t" name="test_fail">'
                    '<failure message="boom">trace</failure></testcase>'
                    '<testcase classname="t" name="test_skip">'
                    '<skipped message="skip"/></testcase>'
                    "</testsuite></testsuites>"
                ),
                encoding="utf-8",
            )
            summary = parse_junit_report(xml_path)
            self.assertEqual(summary["total"], 3)
            self.assertEqual(summary["passed"], 1)
            self.assertEqual(summary["failures"], 1)
            self.assertEqual(summary["skipped"], 1)
            self.assertEqual(len(summary["failed_cases"]), 2)

    def test_iam_policy_explicit_deny_overrides_allow(self) -> None:
        docs = [
            {
                "Statement": [
                    {"Effect": "Allow", "Action": "s3:*", "Resource": "*"},
                    {
                        "Effect": "Deny",
                        "Action": "s3:DeleteBucket",
                        "Resource": "arn:aws:s3:::prod-*",
                    },
                ]
            }
        ]
        self.assertEqual(_evaluate_policy_list(docs, "s3:GetObject", "arn:aws:s3:::prod-data/a"), "Allow")
        self.assertEqual(_evaluate_policy_list(docs, "s3:DeleteBucket", "arn:aws:s3:::prod-data"), "ExplicitDeny")
        self.assertEqual(_evaluate_policy_list(docs, "dynamodb:PutItem", "*"), "ImplicitDeny")


class TestGate2LiveMoto(unittest.TestCase):
    """Live MotoSandbox tests for Gate 2 execution and anti-cheat rules."""

    def test_missing_or_empty_tests_dir_fails(self) -> None:
        spec = _sample_spec()
        with tempfile.TemporaryDirectory() as tmp, MotoSandbox(SandboxConfig()) as sb:
            task_dir = Path(tmp)
            res_missing = evaluate_gate2(task_dir, sb, spec)
            self.assertFalse(res_missing.passed)
            self.assertEqual(res_missing.gate_id, GateId.RUNTIME_BEHAVIOR)

            (task_dir / "tests").mkdir()
            res_empty = evaluate_gate2(task_dir, sb, spec)
            self.assertFalse(res_empty.passed)

    def test_skipped_test_is_rejected(self) -> None:
        spec = _sample_spec()
        with tempfile.TemporaryDirectory() as tmp, MotoSandbox(SandboxConfig()) as sb:
            task_dir = Path(tmp)
            tests_dir = task_dir / "tests"
            tests_dir.mkdir()
            (tests_dir / "test_runtime.py").write_text(
                "import pytest\n\n@pytest.mark.skip(reason='bypass')\ndef test_skip():\n    assert True\n",
                encoding="utf-8",
            )
            res = evaluate_gate2(task_dir, sb, spec)
            self.assertFalse(res.passed)
            self.assertEqual(res.details["summary"]["skipped"], 1)

    def test_live_moto_positive_and_negative_iam_probe_and_cli(self) -> None:
        spec = _sample_spec()
        with tempfile.TemporaryDirectory() as tmp, MotoSandbox(SandboxConfig()) as sb:
            task_dir = Path(tmp)
            (task_dir / "prompt.md").write_text("# Prompt\nTest\n", encoding="utf-8")
            (task_dir / "meta.yaml").write_text(
                "id: 02_runtime_test\ntitle: Live Gate 2 IAM runtime probe\n"
                "category: iam_kms_vpc_debug\nfinops:\n  max_monthly_usd: 50.0\n",
                encoding="utf-8",
            )

            # Seed S3 bucket + read-only IAM role in Moto
            s3 = sb.boto3_client("s3")
            s3.create_bucket(Bucket="gate2-secret-bucket")
            s3.put_object(Bucket="gate2-secret-bucket", Key="data.txt", Body=b"ok")

            iam = sb.boto3_client("iam")
            role_arn = iam.create_role(
                RoleName="gate2-reader-role",
                AssumeRolePolicyDocument=json.dumps(
                    {
                        "Version": "2012-10-17",
                        "Statement": [
                            {
                                "Effect": "Allow",
                                "Principal": {"AWS": "*"},
                                "Action": "sts:AssumeRole",
                            }
                        ],
                    }
                ),
            )["Role"]["Arn"]
            iam.put_role_policy(
                RoleName="gate2-reader-role",
                PolicyName="read-only-s3",
                PolicyDocument=json.dumps(
                    {
                        "Version": "2012-10-17",
                        "Statement": [
                            {
                                "Effect": "Allow",
                                "Action": ["s3:GetObject"],
                                "Resource": "arn:aws:s3:::gate2-secret-bucket/*",
                            }
                        ],
                    }
                ),
            )

            tests_dir = task_dir / "tests"
            tests_dir.mkdir()
            (tests_dir / "test_runtime.py").write_text(
                (
                    "from cloudstate_bench.gates.runtime_helpers import (\n"
                    "    RuntimeContext,\n"
                    "    assert_role_allows,\n"
                    "    assert_role_denies,\n"
                    ")\n\n"
                    "def test_s3_roundtrip_and_iam_boundary():\n"
                    "    ctx = RuntimeContext.from_env()\n"
                    "    s3 = ctx.client('s3')\n"
                    "    obj = s3.get_object(Bucket='gate2-secret-bucket', Key='data.txt')\n"
                    "    assert obj['Body'].read() == b'ok'\n"
                    f"    ro_s3 = ctx.client_with_role({role_arn!r}, 's3')\n"
                    "    assert ro_s3.get_object(Bucket='gate2-secret-bucket', Key='data.txt')['Body'].read() == b'ok'\n"
                    "    assert_role_allows(ctx, 'gate2-reader-role', 's3:GetObject', 'arn:aws:s3:::gate2-secret-bucket/data.txt')\n"
                    "    assert_role_denies(ctx, 'gate2-reader-role', 's3:PutObject', 'arn:aws:s3:::gate2-secret-bucket/hack.txt')\n"
                ),
                encoding="utf-8",
            )

            res = evaluate_gate2(task_dir, sb, spec)
            self.assertTrue(res.passed, msg=f"Violations: {res.violations}")
            self.assertEqual(res.details["summary"]["passed"], 1)

            # Verify failing runtime assertion fails Gate 2 cleanly
            (tests_dir / "test_runtime.py").write_text(
                "def test_broken():\n    assert False, 'expected endpoint failure'\n",
                encoding="utf-8",
            )
            res_fail = evaluate_gate2(task_dir, sb, spec)
            self.assertFalse(res_fail.passed)
            self.assertTrue(any("test_broken" in v for v in res_fail.violations))

            # Verify CLI check-gate2 fails cleanly on broken runtime test
            runner = CliRunner()
            cli_res = runner.invoke(
                app,
                ["check-gate2", "--task-dir", str(task_dir), "--backend", "moto"],
            )
            self.assertEqual(cli_res.exit_code, 1)
            self.assertIn("FAIL", cli_res.stdout)


if __name__ == "__main__":
    unittest.main()
