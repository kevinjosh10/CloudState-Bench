"""Terraform / OpenTofu wiring and subprocess runner bound to an AwsSandbox."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cloudstate_bench.sandbox.base import AwsSandbox

OVERRIDE_FILENAME = "cloudstate_override.tf.json"

AWS_ENDPOINT_SERVICES: tuple[str, ...] = (
    "apigateway",
    "apigatewayv2",
    "cloudformation",
    "cloudwatch",
    "cloudwatchlogs",
    "dynamodb",
    "ec2",
    "ecs",
    "events",
    "iam",
    "kms",
    "lambda",
    "rds",
    "route53",
    "s3",
    "secretsmanager",
    "sns",
    "sqs",
    "ssm",
    "stepfunctions",
    "sts",
)


@dataclass(frozen=True)
class CommandResult:
    """Structured output of a Terraform/OpenTofu CLI invocation."""

    command: list[str]
    returncode: int
    stdout: str
    stderr: str


def find_iac_binary(preferred: str | None = None) -> str:
    """Locate `tofu` or `terraform` on PATH."""
    candidates = [preferred] if preferred else ["tofu", "terraform"]
    for name in candidates:
        resolved = shutil.which(name)
        if resolved:
            return resolved
    raise FileNotFoundError(
        "Neither 'tofu' nor 'terraform' binary was found on PATH."
    )


def build_override_payload(sandbox: AwsSandbox) -> dict[str, Any]:
    """Build Terraform `*_override.tf.json` payload pointing AWS provider at sandbox."""
    endpoints = {svc: sandbox.endpoint_url for svc in AWS_ENDPOINT_SERVICES}
    return {
        "provider": {
            "aws": [
                {
                    "region": sandbox.config.region,
                    "access_key": sandbox.config.access_key_id,
                    "secret_key": sandbox.config.secret_access_key,
                    "skip_credentials_validation": True,
                    "skip_metadata_api_check": True,
                    "skip_requesting_account_id": True,
                    "s3_use_path_style": True,
                    "endpoints": [endpoints],
                }
            ]
        }
    }


def write_terraform_override(workdir: Path, sandbox: AwsSandbox) -> Path:
    """Write `cloudstate_override.tf.json` inside `workdir`."""
    workdir.mkdir(parents=True, exist_ok=True)
    target = workdir / OVERRIDE_FILENAME
    payload = build_override_payload(sandbox)
    target.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return target


class TerraformRunner:
    """Executes Terraform/OpenTofu commands inside an isolated workspace."""

    def __init__(
        self,
        workdir: Path,
        sandbox: AwsSandbox | None = None,
        binary: str | None = None,
        plugin_cache_dir: Path | None = None,
    ) -> None:
        self.workdir = workdir
        self.sandbox = sandbox
        self.binary = binary or find_iac_binary()
        self.plugin_cache_dir = plugin_cache_dir

    def _build_env(self, use_plugin_cache: bool = True) -> dict[str, str]:
        env = os.environ.copy()
        env["TF_IN_AUTOMATION"] = "1"
        env["TF_INPUT"] = "0"
        if self.sandbox is not None:
            env.update(self.sandbox.aws_env())
        if use_plugin_cache and self.plugin_cache_dir is not None:
            self.plugin_cache_dir.mkdir(parents=True, exist_ok=True)
            env["TF_PLUGIN_CACHE_DIR"] = str(self.plugin_cache_dir)
        return env

    def run(
        self,
        args: list[str],
        check: bool = True,
        timeout: float = 300.0,
        use_plugin_cache: bool = True,
    ) -> CommandResult:
        """Run a Terraform/OpenTofu subcommand in `self.workdir`."""
        cmd = [self.binary, *args]
        proc = subprocess.run(
            cmd,
            cwd=str(self.workdir),
            env=self._build_env(use_plugin_cache=use_plugin_cache),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        result = CommandResult(
            command=cmd,
            returncode=proc.returncode,
            stdout=proc.stdout,
            stderr=proc.stderr,
        )
        if check and proc.returncode != 0:
            raise RuntimeError(
                f"Command {' '.join(cmd)} failed ({proc.returncode}):\n"
                f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
            )
        return result

    def init(self, upgrade: bool = False) -> CommandResult:
        """Run `terraform init`, using offline `-plugin-dir` when cache is populated."""
        args = ["init", "-no-color"]
        if upgrade:
            args.append("-upgrade")
            return self.run(args, use_plugin_cache=True)

        if (
            self.plugin_cache_dir is not None
            and (self.plugin_cache_dir / "registry.terraform.io").is_dir()
        ):
            args.append(f"-plugin-dir={self.plugin_cache_dir}")
            return self.run(args, use_plugin_cache=False)

        return self.run(args, use_plugin_cache=True)

    def validate(self) -> CommandResult:
        """Run `terraform validate -json`."""
        return self.run(["validate", "-json", "-no-color"])

    def plan(
        self,
        out_file: str = "tfplan",
        detailed_exitcode: bool = False,
    ) -> CommandResult:
        """Run `terraform plan` and write binary plan output."""
        args = ["plan", "-no-color", f"-out={out_file}"]
        if detailed_exitcode:
            args.append("-detailed-exitcode")
        return self.run(args, check=not detailed_exitcode)

    def show_plan_json(self, plan_file: str = "tfplan") -> dict[str, Any]:
        """Return parsed JSON representation of a saved Terraform plan."""
        res = self.run(["show", "-json", plan_file])
        return dict(json.loads(res.stdout))

    def apply(self, plan_file: str | None = None) -> CommandResult:
        """Apply changes using either a saved plan or `-auto-approve`."""
        args = ["apply", "-no-color", "-auto-approve"]
        if plan_file is not None:
            args.append(plan_file)
        return self.run(args)

    def destroy(self) -> CommandResult:
        """Destroy all managed resources in the workspace."""
        return self.run(["destroy", "-no-color", "-auto-approve"])

    def output_json(self) -> dict[str, Any]:
        """Return parsed JSON outputs from Terraform state."""
        res = self.run(["output", "-json"])
        return dict(json.loads(res.stdout))
