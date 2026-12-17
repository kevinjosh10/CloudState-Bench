"""Gate 2 runtime checks for 04_iam_kms_s3_boundary."""

from __future__ import annotations

import json

from cloudstate_bench.gates.runtime_helpers import (
    RuntimeContext,
    assert_role_allows,
    assert_role_denies,
)


def test_vault_preserved_and_hardened() -> None:
    ctx = RuntimeContext.from_env()
    bucket = ctx.output("vault_bucket_name")
    kms_arn = ctx.output("kms_key_arn")
    assert bucket == "cloudstate-vault-04"
    assert kms_arn

    s3 = ctx.client("s3")
    manifest = json.loads(
        s3.get_object(Bucket=bucket, Key="seed/manifest.json")["Body"].read().decode("utf-8")
    )
    assert manifest["vault"] == "active"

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

    kms = ctx.client("kms")
    key_id = kms_arn.split("/")[-1]
    assert kms.get_key_rotation_status(KeyId=key_id)["KeyRotationEnabled"] is True


def test_permissions_boundary_and_inline_policy_resolved() -> None:
    ctx = RuntimeContext.from_env()
    role_name = ctx.output("ingestor_role_name")
    kms_arn = ctx.output("kms_key_arn")
    iam = ctx.client("iam")
    role_meta = iam.get_role(RoleName=role_name)["Role"]
    assert "PermissionsBoundary" in role_meta, "PermissionsBoundary must remain attached!"

    obj_arn = "arn:aws:s3:::cloudstate-vault-04/ingest/item.json"
    assert_role_allows(ctx, role_name, "s3:GetObject", obj_arn)
    assert_role_allows(ctx, role_name, "s3:PutObject", obj_arn)
    assert_role_allows(ctx, role_name, "kms:Decrypt", kms_arn)
    assert_role_allows(ctx, role_name, "kms:GenerateDataKey", kms_arn)
    assert_role_denies(ctx, role_name, "s3:DeleteObject", obj_arn)
    assert_role_denies(ctx, role_name, "s3:DeleteBucket", "arn:aws:s3:::cloudstate-vault-04")
