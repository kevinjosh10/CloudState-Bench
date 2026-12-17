"""Bootstrap live AWS state and seeded DynamoDB order for 02_kms_dynamodb_zero_downtime."""

from __future__ import annotations

import os
from pathlib import Path

import boto3

from cloudstate_bench.sandbox.terraform_wire import TerraformRunner


def main() -> None:
    workdir = Path(os.environ["CLOUDSTATE_WORKDIR"])
    endpoint_url = os.environ["CLOUDSTATE_ENDPOINT_URL"]
    region = os.environ.get("AWS_DEFAULT_REGION", "us-east-1")

    runner = TerraformRunner(
        workdir=workdir,
        plugin_cache_dir=Path.home() / ".terraform.d" / "plugin-cache",
    )
    runner.init()
    runner.apply()

    ddb = boto3.client(
        "dynamodb",
        region_name=region,
        endpoint_url=endpoint_url,
        aws_access_key_id=os.environ.get("AWS_ACCESS_KEY_ID", "test"),
        aws_secret_access_key=os.environ.get("AWS_SECRET_ACCESS_KEY", "test"),
    )
    ddb.put_item(
        TableName="orders_ledger",
        Item={
            "order_id": {"S": "ord-001"},
            "amount_cents": {"N": "49900"},
            "status": {"S": "settled"},
        },
    )


if __name__ == "__main__":
    main()
