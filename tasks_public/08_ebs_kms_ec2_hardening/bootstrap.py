"""Bootstrap live EBS/EC2/IAM state for 08_ebs_kms_ec2_hardening."""

from __future__ import annotations

import os
from pathlib import Path

from cloudstate_bench.sandbox.terraform_wire import TerraformRunner


def main() -> None:
    workdir = Path(os.environ["CLOUDSTATE_WORKDIR"])
    runner = TerraformRunner(
        workdir=workdir,
        plugin_cache_dir=Path.home() / ".terraform.d" / "plugin-cache",
    )
    runner.init()
    runner.apply()


if __name__ == "__main__":
    main()
