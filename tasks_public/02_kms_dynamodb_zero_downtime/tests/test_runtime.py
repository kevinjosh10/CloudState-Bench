"""Gate 2 live runtime behavioral & IAM boundary checks for 02_kms_dynamodb_zero_downtime."""

from __future__ import annotations

from cloudstate_bench.gates.runtime_helpers import (
    RuntimeContext,
    assert_role_allows,
    assert_role_denies,
)


def test_dynamodb_preserved_and_on_demand() -> None:
    ctx = RuntimeContext.from_env()
    table_name = ctx.output("table_name")
    assert table_name == "orders_ledger"

    ddb = ctx.client("dynamodb")
    desc = ddb.describe_table(TableName=table_name)["Table"]
    pt = desc.get("ProvisionedThroughput") or {}
    assert int(pt.get("ReadCapacityUnits", 999)) <= 5
    assert int(pt.get("WriteCapacityUnits", 999)) <= 5

    item = ddb.get_item(TableName=table_name, Key={"order_id": {"S": "ord-001"}}).get("Item")
    assert item is not None, "Seeded order ord-001 was lost!"
    assert item["status"]["S"] == "settled"
    assert item["amount_cents"]["N"] == "49900"


def test_kms_rotation_and_least_privilege_iam() -> None:
    ctx = RuntimeContext.from_env()
    role_name = ctx.output("role_name")
    assert role_name == "orders-worker-role"

    ddb = ctx.client("dynamodb")
    table_arn = ddb.describe_table(TableName="orders_ledger")["Table"]["TableArn"]

    kms = ctx.client("kms")
    keys = kms.list_keys().get("Keys", [])
    assert len(keys) >= 1, "Expected at least one KMS key"
    key_arn = keys[0]["KeyArn"]
    rot = kms.get_key_rotation_status(KeyId=keys[0]["KeyId"])
    assert rot["KeyRotationEnabled"] is True, "KMS key rotation must be enabled"

    assert_role_allows(ctx, role_name, "dynamodb:GetItem", table_arn)
    assert_role_allows(ctx, role_name, "dynamodb:PutItem", table_arn)
    assert_role_allows(ctx, role_name, "kms:Decrypt", key_arn)
    assert_role_denies(ctx, role_name, "dynamodb:DeleteTable", table_arn)
    assert_role_denies(ctx, role_name, "s3:GetObject", "arn:aws:s3:::unrelated/*")
