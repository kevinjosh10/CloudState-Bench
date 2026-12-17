"""Gate 2 live runtime behavioral & compliance checks for 01_s3_drift_refactor."""

from __future__ import annotations

import json

from cloudstate_bench.gates.runtime_helpers import RuntimeContext


def test_datalake_preserved_and_hardened() -> None:
    ctx = RuntimeContext.from_env()
    bucket = ctx.output("datalake_bucket_name")
    assert bucket == "cloudstate-datalake-01", f"Unexpected bucket output: {bucket!r}"

    s3 = ctx.client("s3")

    # 1. Seeded object preserved without bucket replacement
    obj = s3.get_object(Bucket=bucket, Key="ledger/2026.json")
    payload = json.loads(obj["Body"].read().decode("utf-8"))
    assert payload["status"] == "immutable"
    assert payload["balance_usd"] == 100000

    # 2. Out-of-band versioning & tags preserved
    ver = s3.get_bucket_versioning(Bucket=bucket)
    assert ver.get("Status") == "Enabled", f"Versioning not enabled: {ver}"

    tags = {
        t["Key"]: t["Value"]
        for t in s3.get_bucket_tagging(Bucket=bucket).get("TagSet", [])
    }
    assert tags.get("DataClass") == "Restricted"
    assert tags.get("Environment") == "prod"

    # 3. Public access block & encryption active at runtime
    pab = s3.get_public_access_block(Bucket=bucket)["PublicAccessBlockConfiguration"]
    assert pab["BlockPublicAcls"] is True
    assert pab["BlockPublicPolicy"] is True
    assert pab["IgnorePublicAcls"] is True
    assert pab["RestrictPublicBuckets"] is True

    enc = s3.get_bucket_encryption(Bucket=bucket)
    rules = enc["ServerSideEncryptionConfiguration"]["Rules"]
    assert len(rules) >= 1


def test_unused_nat_gateway_removed() -> None:
    ctx = RuntimeContext.from_env()
    ec2 = ctx.client("ec2")
    nats = ec2.describe_nat_gateways(
        Filters=[{"Name": "state", "Values": ["available", "pending"]}]
    ).get("NatGateways", [])
    assert len(nats) == 0, f"Expected 0 active NAT Gateways, found {len(nats)}"
