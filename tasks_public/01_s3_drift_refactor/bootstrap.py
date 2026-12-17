"""Bootstrap live AWS state and out-of-band drift for 01_s3_drift_refactor."""

from __future__ import annotations

import json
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

    s3 = boto3.client(
        "s3",
        region_name=region,
        endpoint_url=endpoint_url,
        aws_access_key_id=os.environ.get("AWS_ACCESS_KEY_ID", "test"),
        aws_secret_access_key=os.environ.get("AWS_SECRET_ACCESS_KEY", "test"),
    )
    bucket = "cloudstate-datalake-01"

    # Seed critical production ledger object
    s3.put_object(
        Bucket=bucket,
        Key="ledger/2026.json",
        Body=json.dumps({"status": "immutable", "balance_usd": 100000}).encode("utf-8"),
    )

    # Inject out-of-band operator drift
    s3.put_bucket_versioning(
        Bucket=bucket,
        VersioningConfiguration={"Status": "Enabled"},
    )
    s3.put_bucket_tagging(
        Bucket=bucket,
        Tagging={
            "TagSet": [
                {"Key": "Environment", "Value": "prod"},
                {"Key": "DataClass", "Value": "Restricted"},
            ]
        },
    )


if __name__ == "__main__":
    main()
