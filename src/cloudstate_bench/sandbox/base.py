"""Abstract AWS cloud sandbox contract and configuration models."""

from __future__ import annotations

from abc import ABC, abstractmethod
from enum import Enum
from typing import Any

import boto3
from pydantic import BaseModel, Field


class SandboxBackend(str, Enum):
    """Supported local/containerized AWS emulation backends."""

    MOTO = "moto"
    LOCALSTACK = "localstack"


class SandboxConfig(BaseModel):
    """Configuration for starting or connecting to an isolated AWS sandbox."""

    backend: SandboxBackend = SandboxBackend.MOTO
    region: str = Field(default="us-east-1", min_length=4)
    host: str = Field(default="127.0.0.1", min_length=1)
    port: int = Field(default=0, ge=0, le=65535)
    access_key_id: str = Field(default="test", min_length=1)
    secret_access_key: str = Field(default="test", min_length=1)
    session_token: str = Field(default="test", min_length=1)
    startup_timeout_seconds: float = Field(default=20.0, gt=0.0)
    endpoint_url_override: str | None = None


class AwsSandbox(ABC):
    """Context-managed isolated AWS sandbox supporting boto3 and Terraform."""

    def __init__(self, config: SandboxConfig | None = None) -> None:
        self.config = config or SandboxConfig()

    @property
    @abstractmethod
    def endpoint_url(self) -> str:
        """Return the base HTTP endpoint URL for AWS API calls."""

    @abstractmethod
    def start(self) -> AwsSandbox:
        """Start or connect to the sandbox and wait until healthy."""

    @abstractmethod
    def stop(self) -> None:
        """Tear down any sandbox resources managed by this instance."""

    @abstractmethod
    def reset(self) -> None:
        """Reset sandbox AWS state back to a clean empty account."""

    @abstractmethod
    def is_healthy(self) -> bool:
        """Return True if the sandbox endpoint is accepting AWS requests."""

    def aws_env(self) -> dict[str, str]:
        """Return environment variables pointing AWS SDK/CLI tools at this sandbox."""
        return {
            "AWS_ACCESS_KEY_ID": self.config.access_key_id,
            "AWS_SECRET_ACCESS_KEY": self.config.secret_access_key,
            "AWS_SESSION_TOKEN": self.config.session_token,
            "AWS_DEFAULT_REGION": self.config.region,
            "AWS_REGION": self.config.region,
            "AWS_ENDPOINT_URL": self.endpoint_url,
            "AWS_EC2_METADATA_DISABLED": "true",
        }

    def boto3_client(self, service_name: str, **kwargs: Any) -> Any:
        """Create a preconfigured boto3 client bound to this sandbox endpoint."""
        return boto3.client(
            service_name,
            region_name=self.config.region,
            aws_access_key_id=self.config.access_key_id,
            aws_secret_access_key=self.config.secret_access_key,
            aws_session_token=self.config.session_token,
            endpoint_url=self.endpoint_url,
            **kwargs,
        )

    def __enter__(self) -> AwsSandbox:
        return self.start()

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.stop()
