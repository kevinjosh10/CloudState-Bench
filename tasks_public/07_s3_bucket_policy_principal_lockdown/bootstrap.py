"""Bootstrap live media S3 bucket and asset for 07_s3_bucket_policy_principal_lockdown."""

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
    s3.put_object(Bucket="cloudstate-media-07", Key="assets/hero.png", Body=b"PNG_DATA")


if __name__ == "__main__":
    main()
