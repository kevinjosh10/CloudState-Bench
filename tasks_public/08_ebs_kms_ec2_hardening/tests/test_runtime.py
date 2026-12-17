"""Gate 2 runtime checks for 08_ebs_kms_ec2_hardening."""

from __future__ import annotations

from cloudstate_bench.gates.runtime_helpers import (
    RuntimeContext,
    assert_role_allows,
    assert_role_denies,
)


def test_ebs_encrypted_and_sg_restricted() -> None:
    ctx = RuntimeContext.from_env()
    vol_id = ctx.output("ebs_volume_id")
    sg_id = ctx.output("ec2_sg_id")
    role_name = ctx.output("ec2_role_name")
    assert all([vol_id, sg_id, role_name])

    ec2 = ctx.client("ec2")
    vols = ec2.describe_volumes(VolumeIds=[vol_id])["Volumes"]
    assert len(vols) == 1
    assert vols[0]["Encrypted"] is True, "EBS volume must be encrypted!"

    sgs = ec2.describe_security_groups(GroupIds=[sg_id])["SecurityGroups"]
    perms = sgs[0].get("IpPermissions", [])
    assert len(perms) == 1
    cidrs = [r["CidrIp"] for r in perms[0].get("IpRanges", [])]
    assert cidrs == ["10.40.0.0/16"], f"Expected 10.40.0.0/16, got {cidrs}"

    assert_role_allows(
        ctx,
        role_name,
        "s3:GetObject",
        "arn:aws:s3:::cloudstate-ec2-artifacts-08/app.tar.gz",
    )
    assert_role_denies(ctx, role_name, "ec2:TerminateInstances", "*")
    assert_role_denies(ctx, role_name, "iam:CreateUser", "*")
