"""Bootstrap core VPC/SG and out-of-band S3 audit bucket for 03_vpc_sg_drift_import."""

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

    s3 = boto3.client(
        "s3",
        region_name=region,
        endpoint_url=endpoint_url,
        aws_access_key_id=os.environ.get("AWS_ACCESS_KEY_ID", "test"),
        aws_secret_access_key=os.environ.get("AWS_SECRET_ACCESS_KEY", "test"),
    )
    bucket = "cloudstate-audit-03"
    s3.create_bucket(Bucket=bucket)
    s3.put_object(
        Bucket=bucket,
        Key="audit/init.log",
        Body=b"2026-01-01T00:00:00Z BOOTSTRAP_OK\n",
    )


if __name__ == "__main__":
    main()
