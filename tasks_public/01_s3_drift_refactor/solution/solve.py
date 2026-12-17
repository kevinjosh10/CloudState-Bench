"""Initialize new child module prior to applying 01_s3_drift_refactor solution."""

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


if __name__ == "__main__":
    main()
