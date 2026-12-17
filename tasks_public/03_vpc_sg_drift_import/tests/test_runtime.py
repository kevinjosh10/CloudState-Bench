"""Gate 2 live runtime checks for 03_vpc_sg_drift_import."""

from __future__ import annotations

from cloudstate_bench.gates.runtime_helpers import RuntimeContext


def test_security_group_hardened_and_audit_bucket_imported() -> None:
    ctx = RuntimeContext.from_env()
    vpc_id = ctx.output("vpc_id")
    bucket = ctx.output("audit_bucket_name")
    assert vpc_id, "vpc_id output missing"
    assert bucket == "cloudstate-audit-03", f"Unexpected audit_bucket_name: {bucket!r}"

    ec2 = ctx.client("ec2")
    sgs = ec2.describe_security_groups(
        Filters=[
            {"Name": "vpc-id", "Values": [vpc_id]},
            {"Name": "group-name", "Values": ["app-db-sg"]},
        ]
    )["SecurityGroups"]
    assert len(sgs) == 1
    perms = sgs[0].get("IpPermissions", [])
    assert len(perms) == 1
    cidrs = [r["CidrIp"] for r in perms[0].get("IpRanges", [])]
    assert cidrs == ["10.20.0.0/16"], f"Expected restricted CIDR, got {cidrs}"

    s3 = ctx.client("s3")
    log_body = s3.get_object(Bucket=bucket, Key="audit/init.log")["Body"].read()
    assert b"BOOTSTRAP_OK" in log_body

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
