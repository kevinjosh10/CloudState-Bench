"""Gate 2 runtime checks for 09_rds_subnet_sg_hardening."""

from __future__ import annotations

from cloudstate_bench.gates.runtime_helpers import RuntimeContext


def test_rds_private_encrypted_and_sg_restricted() -> None:
    ctx = RuntimeContext.from_env()
    db_id = ctx.output("db_identifier")
    sg_id = ctx.output("rds_sg_id")
    bucket = ctx.output("backup_bucket_name")
    assert db_id == "analytics-pg"
    assert sg_id
    assert bucket == "cloudstate-rds-backups-09"

    rds = ctx.client("rds")
    instances = rds.describe_db_instances(DBInstanceIdentifier=db_id)["DBInstances"]
    assert len(instances) == 1
    db = instances[0]
    assert db["PubliclyAccessible"] is False, "RDS must not be publicly accessible!"
    assert db["StorageEncrypted"] is True, "RDS storage must be encrypted!"
    assert int(db.get("BackupRetentionPeriod", 0)) >= 7

    ec2 = ctx.client("ec2")
    sgs = ec2.describe_security_groups(GroupIds=[sg_id])["SecurityGroups"]
    perms = sgs[0].get("IpPermissions", [])
    assert len(perms) == 1
    cidrs = [r["CidrIp"] for r in perms[0].get("IpRanges", [])]
    assert cidrs == ["10.50.0.0/16"], f"Expected 10.50.0.0/16, got {cidrs}"

    s3 = ctx.client("s3")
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
