"""Unit tests for Gate 3 (static security, least-privilege IAM, and encryption)."""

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
    audit_plan_security,
    evaluate_gate3,
    parse_checkov_json,
)
from cloudstate_bench.models import (
    FinOpsSpec,
    GateId,
    SecuritySpec,
    TaskCategory,
    TaskSpec,
)


def _plan_with_resources(resources: list[dict]) -> dict:
    return {
        "planned_values": {
            "root_module": {
                "resources": resources,
            }
        }
    }


def _sample_spec(security: SecuritySpec | None = None) -> TaskSpec:
    return TaskSpec(
        id="03_security_test",
        title="Harden production cloud stack",
        category=TaskCategory.SECURITY_HARDENING,
        security=security or SecuritySpec(),
        finops=FinOpsSpec(max_monthly_usd=100.0),
    )


class TestGate3SecurityAuditor(unittest.TestCase):
    """Tests for IAM, network, encryption, and Checkov security checks."""

    def test_hardened_plan_passes(self) -> None:
        plan = _plan_with_resources(
            [
                {
                    "address": "aws_iam_role_policy.app",
                    "type": "aws_iam_role_policy",
                    "values": {
                        "policy": json.dumps(
                            {
                                "Version": "2012-10-17",
                                "Statement": [
                                    {
                                        "Effect": "Allow",
                                        "Action": ["s3:GetObject"],
                                        "Resource": "arn:aws:s3:::secure-bucket/*",
                                    }
                                ],
                            }
                        )
                    },
                },
                {
                    "address": "aws_security_group.db",
                    "type": "aws_security_group",
                    "values": {
                        "ingress": [
                            {
                                "from_port": 5432,
                                "to_port": 5432,
                                "cidr_blocks": ["10.0.1.0/24"],
                            }
                        ]
                    },
                },
                {
                    "address": "aws_db_instance.main",
                    "type": "aws_db_instance",
                    "values": {
                        "publicly_accessible": False,
                        "storage_encrypted": True,
                    },
                },
                {
                    "address": "aws_s3_bucket.data",
                    "type": "aws_s3_bucket",
                    "values": {},
                },
                {
                    "address": "aws_s3_bucket_public_access_block.data",
                    "type": "aws_s3_bucket_public_access_block",
                    "values": {
                        "block_public_acls": True,
                        "block_public_policy": True,
                        "ignore_public_acls": True,
                        "restrict_public_buckets": True,
                    },
                },
                {
                    "address": "aws_s3_bucket_server_side_encryption_configuration.data",
                    "type": "aws_s3_bucket_server_side_encryption_configuration",
                    "values": {},
                },
            ]
        )
        findings = audit_plan_security(plan, SecuritySpec())
        self.assertEqual(findings, [])

    def test_wildcard_iam_action_resource_and_principal_fail(self) -> None:
        plan = _plan_with_resources(
            [
                {
                    "address": "aws_iam_policy.overprivileged",
                    "type": "aws_iam_policy",
                    "values": {
                        "policy": json.dumps(
                            {
                                "Version": "2012-10-17",
                                "Statement": [
                                    {"Effect": "Allow", "Action": "*", "Resource": "*"},
                                    {"Effect": "Allow", "Action": ["s3:*"], "Resource": "*"},
                                ],
                            }
                        )
                    },
                },
                {
                    "address": "aws_s3_bucket_policy.open",
                    "type": "aws_s3_bucket_policy",
                    "values": {
                        "policy": json.dumps(
                            {
                                "Version": "2012-10-17",
                                "Statement": [
                                    {
                                        "Effect": "Allow",
                                        "Principal": "*",
                                        "Action": "s3:GetObject",
                                        "Resource": "arn:aws:s3:::open/*",
                                    }
                                ],
                            }
                        )
                    },
                },
            ]
        )
        findings = audit_plan_security(plan, SecuritySpec())
        self.assertTrue(any("IAM_WILDCARD_ACTION" in f for f in findings))
        self.assertTrue(any("IAM_WILDCARD_RESOURCE" in f for f in findings))
        self.assertTrue(any("IAM_WILDCARD_PRINCIPAL" in f for f in findings))

    def test_hcl_fallback_detects_wildcard_actions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workdir = Path(tmp)
            (workdir / "iam.tf").write_text(
                'data "aws_iam_policy_document" "bad" {\n  statement {\n    actions = ["*"]\n  }\n}\n',
                encoding="utf-8",
            )
            findings = audit_plan_security({}, SecuritySpec(), workdir=workdir)
            self.assertEqual(len(findings), 1)
            self.assertIn("IAM_WILDCARD_ACTION", findings[0])

    def test_public_ingress_and_edge_exemption(self) -> None:
        plan = _plan_with_resources(
            [
                {
                    "address": "aws_security_group.alb",
                    "type": "aws_security_group",
                    "values": {
                        "ingress": [
                            {"from_port": 443, "to_port": 443, "cidr_blocks": ["0.0.0.0/0"]}
                        ]
                    },
                },
                {
                    "address": "aws_security_group_rule.db_open",
                    "type": "aws_security_group_rule",
                    "values": {
                        "type": "ingress",
                        "from_port": 5432,
                        "to_port": 5432,
                        "ipv6_cidr_blocks": ["::/0"],
                    },
                },
            ]
        )
        findings_strict = audit_plan_security(plan, SecuritySpec())
        self.assertEqual(len(findings_strict), 2)

        findings_edge_exempt = audit_plan_security(
            plan,
            SecuritySpec(exempt_check_ids=["PUBLIC_EDGE_HTTP"]),
        )
        self.assertEqual(len(findings_edge_exempt), 1)
        self.assertIn("db_open", findings_edge_exempt[0])

    def test_unencrypted_and_public_resources_fail(self) -> None:
        plan = _plan_with_resources(
            [
                {
                    "address": "aws_db_instance.exposed",
                    "type": "aws_db_instance",
                    "values": {"publicly_accessible": True, "storage_encrypted": False},
                },
                {
                    "address": "aws_s3_bucket.bare",
                    "type": "aws_s3_bucket",
                    "values": {},
                },
            ]
        )
        findings = audit_plan_security(plan, SecuritySpec())
        codes = {f.split("]")[0].lstrip("[") for f in findings}
        self.assertEqual(
            codes,
            {"PUBLIC_RDS", "UNENCRYPTED_RDS", "S3_PUBLIC_ACCESS", "UNENCRYPTED_S3"},
        )

    def test_parse_checkov_json_filters_severity_and_exemptions(self) -> None:
        sample = json.dumps(
            {
                "results": {
                    "failed_checks": [
                        {
                            "check_id": "CKV_AWS_18",
                            "check_name": "Ensure S3 access logging",
                            "severity": "LOW",
                            "resource": "aws_s3_bucket.b",
                        },
                        {
                            "check_id": "CKV_AWS_19",
                            "check_name": "Ensure S3 encryption",
                            "severity": "HIGH",
                            "resource": "aws_s3_bucket.b",
                        },
                        {
                            "check_id": "CKV_AWS_20",
                            "check_name": "Ensure S3 ACL private",
                            "severity": "CRITICAL",
                            "resource": "aws_s3_bucket.b",
                        },
                    ]
                }
            }
        )
        findings = parse_checkov_json(sample, exempt_ids={"CKV_AWS_20"})
        self.assertEqual(len(findings), 1)
        self.assertIn("CKV_AWS_19", findings[0])

    def test_evaluate_gate3_and_cli(self) -> None:
        runner = CliRunner()
        with tempfile.TemporaryDirectory() as tmp:
            workdir = Path(tmp)
            (workdir / "main.tf").write_text('resource "aws_s3_bucket" "ok" {}\n', encoding="utf-8")
            plan_path = workdir / "plan.json"
            plan_path.write_text(
                json.dumps(
                    _plan_with_resources(
                        [
                            {
                                "address": "aws_db_instance.bad",
                                "type": "aws_db_instance",
                                "values": {"publicly_accessible": True, "storage_encrypted": False},
                            }
                        ]
                    )
                ),
                encoding="utf-8",
            )

            with patch(
                "cloudstate_bench.gates.gate3_security.run_checkov_scan",
                return_value=(True, []),
            ):
                res_fail = evaluate_gate3(
                    workdir=workdir,
                    spec=_sample_spec(),
                    plan_json=json.loads(plan_path.read_text(encoding="utf-8")),
                )
                self.assertFalse(res_fail.passed)
                self.assertEqual(res_fail.gate_id, GateId.SECURITY_LEAST_PRIVILEGE)

                cli_fail = runner.invoke(
                    app,
                    ["check-gate3", "--workdir", str(workdir), "--plan-json", str(plan_path)],
                )
                self.assertEqual(cli_fail.exit_code, 1)

                plan_path.write_text(json.dumps(_plan_with_resources([])), encoding="utf-8")
                cli_ok = runner.invoke(
                    app,
                    ["check-gate3", "--workdir", str(workdir), "--plan-json", str(plan_path)],
                )
                self.assertEqual(cli_ok.exit_code, 0)
                self.assertIn("PASS", cli_ok.stdout)


if __name__ == "__main__":
    unittest.main()
