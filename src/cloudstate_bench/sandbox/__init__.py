"""AWS cloud sandbox package for CloudState-Bench."""

from __future__ import annotations

from cloudstate_bench.sandbox.base import AwsSandbox, SandboxBackend, SandboxConfig
from cloudstate_bench.sandbox.localstack_backend import LocalStackSandbox
from cloudstate_bench.sandbox.moto_backend import MotoSandbox
from cloudstate_bench.sandbox.terraform_wire import (
    CommandResult,
    TerraformRunner,
    build_override_payload,
    find_iac_binary,
    write_terraform_override,
)


def create_sandbox(config: SandboxConfig | None = None) -> AwsSandbox:
    """Instantiate an AwsSandbox matching the requested backend."""
    cfg = config or SandboxConfig()
    if cfg.backend == SandboxBackend.MOTO:
        return MotoSandbox(cfg)
    if cfg.backend == SandboxBackend.LOCALSTACK:
        return LocalStackSandbox(cfg)
    raise ValueError(f"Unsupported sandbox backend: {cfg.backend}")


__all__ = [
    "AwsSandbox",
    "CommandResult",
    "LocalStackSandbox",
    "MotoSandbox",
    "SandboxBackend",
    "SandboxConfig",
    "TerraformRunner",
    "build_override_payload",
    "create_sandbox",
    "find_iac_binary",
    "write_terraform_override",
]
