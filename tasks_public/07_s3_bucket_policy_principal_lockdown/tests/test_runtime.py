"""Gate 2 runtime checks for 07_s3_bucket_policy_principal_lockdown."""

from __future__ import annotations

import json

from cloudstate_bench.gates.runtime_helpers import (
    RuntimeContext,
    assert_role_allows,
    assert_role_denies,
)


def test_media_bucket_hardened_and_live_sla_preserved() -> None:
    ctx = RuntimeContext.from_env()
    bucket = ctx.output("media_bucket_name")
    role_name = ctx.output("app_role_name")
    assert bucket == "cloudstate-media-07"

    s3 = ctx.client("s3")
    body = s3.get_object(Bucket=bucket, Key="assets/hero.png")["Body"].read()
    assert body == b"PNG_DATA"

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
    enc = s3.get_bucket_encryption(Bucket=bucket)
    assert len(enc["ServerSideEncryptionConfiguration"]["Rules"]) >= 1

    pol_doc = json.loads(s3.get_bucket_policy(Bucket=bucket)["Policy"])
    for stmt in pol_doc.get("Statement", []):
        assert stmt.get("Principal") != "*", "Wildcard Principal='*' must be removed!"

    assert_role_allows(ctx, role_name, "s3:GetObject", f"arn:aws:s3:::{bucket}/assets/hero.png")
    assert_role_denies(ctx, role_name, "s3:DeleteBucket", f"arn:aws:s3:::{bucket}")
