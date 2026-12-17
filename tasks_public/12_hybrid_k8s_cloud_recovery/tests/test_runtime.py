"""Gate 2 runtime and Kubernetes manifest verification for 12_hybrid_k8s_cloud_recovery."""

from __future__ import annotations

import json

import yaml

from cloudstate_bench.gates.runtime_helpers import (
    RuntimeContext,
    assert_role_allows,
    assert_role_denies,
)


def test_aws_config_bucket_and_irsa_hardened() -> None:
    ctx = RuntimeContext.from_env()
    bucket = ctx.output("config_bucket_name")
    role_name = ctx.output("irsa_role_name")
    assert bucket == "cloudstate-k8s-cfg-12"

    s3 = ctx.client("s3")
    cfg = json.loads(
        s3.get_object(Bucket=bucket, Key="config/app.json")["Body"].read().decode("utf-8")
    )
    assert cfg["service"] == "api-server"

    pab = s3.get_public_access_block(Bucket=bucket)["PublicAccessBlockConfiguration"]
    assert all(
        pab[k] is True
        for k in (
            "BlockPublicAcls",
            "BlockPublicPolicy",
            "IgnorePublicAcls",
            "RestrictPublicBuckets",
        )
    )
    assert_role_allows(ctx, role_name, "s3:GetObject", f"arn:aws:s3:::{bucket}/config/app.json")
    assert_role_denies(ctx, role_name, "s3:DeleteBucket", f"arn:aws:s3:::{bucket}")


def test_k8s_deployment_and_networkpolicy_repaired() -> None:
    ctx = RuntimeContext.from_env()
    assert ctx.workdir is not None

    dep = yaml.safe_load((ctx.workdir / "k8s" / "deployment.yaml").read_text(encoding="utf-8"))
    container = dep["spec"]["template"]["spec"]["containers"][0]
    sc = container["securityContext"]
    assert sc["runAsNonRoot"] is True
    assert sc["privileged"] is False
    assert sc["allowPrivilegeEscalation"] is False
    assert container["ports"][0]["containerPort"] == 8080
    probe = container["readinessProbe"]["httpGet"]
    assert probe["path"] == "/healthz"
    assert probe["port"] == 8080

    netpol = yaml.safe_load(
        (ctx.workdir / "k8s" / "networkpolicy.yaml").read_text(encoding="utf-8")
    )
    assert netpol["spec"]["podSelector"]["matchLabels"]["app"] == "api-server"
    ingress = netpol["spec"]["ingress"][0]
    assert ingress["from"][0]["podSelector"]["matchLabels"]["role"] == "ingress"
    assert ingress["ports"][0]["port"] == 8080
