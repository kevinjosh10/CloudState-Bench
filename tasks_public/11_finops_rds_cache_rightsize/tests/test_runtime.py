"""Gate 2 runtime checks for 11_finops_rds_cache_rightsize."""

from __future__ import annotations

from cloudstate_bench.gates.runtime_helpers import RuntimeContext


def test_rightsized_data_tier_preserves_ha_and_encryption() -> None:
    ctx = RuntimeContext.from_env()
    db_id = ctx.output("db_identifier")
    cache_id = ctx.output("cache_cluster_id")
    ddb_name = ctx.output("ddb_table_name")
    assert all([db_id, cache_id, ddb_name])

    rds = ctx.client("rds")
    db = rds.describe_db_instances(DBInstanceIdentifier=db_id)["DBInstances"][0]
    assert db["MultiAZ"] is True, "Multi-AZ HA SLA must be preserved!"
    assert db["PubliclyAccessible"] is False
    assert db["StorageEncrypted"] is True
    assert db["DBInstanceClass"] == "db.t3.small"

    ec = ctx.client("elasticache")
    cluster = ec.describe_cache_clusters(CacheClusterId=cache_id)["CacheClusters"][0]
    assert cluster["CacheNodeType"] == "cache.t3.micro"

    ddb = ctx.client("dynamodb")
    table = ddb.describe_table(TableName=ddb_name)["Table"]
    pt = table.get("ProvisionedThroughput") or {}
    assert int(pt.get("ReadCapacityUnits", 999)) <= 5
    assert int(pt.get("WriteCapacityUnits", 999)) <= 5
