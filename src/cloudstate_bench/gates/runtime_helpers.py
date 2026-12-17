"""Runtime test helpers for Gate 2 positive and negative AWS behavioral probes."""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import boto3
from botocore.exceptions import ClientError

ACCESS_DENIED_CODES = frozenset(
    {
        "AccessDenied",
        "AccessDeniedException",
        "UnauthorizedOperation",
        "AuthorizationError",
        "InvalidAccessKeyId",
        "Forbidden",
    }
)


@dataclass
class RuntimeContext:
    """Sandbox connection and Terraform outputs exposed to Gate 2 test suites."""

    endpoint_url: str
    region: str
    workdir: Path | None = None
    outputs: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_env(cls) -> RuntimeContext:
        """Construct a RuntimeContext from Gate 2 runner environment variables."""
        endpoint_url = os.environ.get("CLOUDSTATE_ENDPOINT_URL") or os.environ.get(
            "AWS_ENDPOINT_URL", ""
        )
        if not endpoint_url:
            raise RuntimeError("CLOUDSTATE_ENDPOINT_URL is not set in environment")

        region = os.environ.get("CLOUDSTATE_REGION") or os.environ.get(
            "AWS_DEFAULT_REGION", "us-east-1"
        )
        workdir_raw = os.environ.get("CLOUDSTATE_WORKDIR")
        workdir = Path(workdir_raw) if workdir_raw else None

        outputs: dict[str, Any] = {}
        outputs_file = os.environ.get("CLOUDSTATE_TF_OUTPUTS_FILE")
        if outputs_file and Path(outputs_file).is_file():
            raw = json.loads(Path(outputs_file).read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for key, entry in raw.items():
                    if isinstance(entry, dict) and "value" in entry:
                        outputs[key] = entry["value"]
                    else:
                        outputs[key] = entry

        return cls(
            endpoint_url=endpoint_url.rstrip("/"),
            region=region,
            workdir=workdir,
            outputs=outputs,
        )

    def output(self, name: str, default: Any = None) -> Any:
        """Return a Terraform output value by name."""
        return self.outputs.get(name, default)

    def client(self, service_name: str, **kwargs: Any) -> Any:
        """Create a boto3 client connected to the active sandbox endpoint."""
        return boto3.client(
            service_name,
            region_name=self.region,
            aws_access_key_id=os.environ.get("AWS_ACCESS_KEY_ID", "test"),
            aws_secret_access_key=os.environ.get("AWS_SECRET_ACCESS_KEY", "test"),
            aws_session_token=os.environ.get("AWS_SESSION_TOKEN", "test"),
            endpoint_url=self.endpoint_url,
            **kwargs,
        )

    def client_with_role(
        self,
        role_arn: str,
        service_name: str,
        session_name: str = "cloudstate-gate2-probe",
        **kwargs: Any,
    ) -> Any:
        """Assume `role_arn` via STS and return a boto3 client for `service_name`."""
        sts = self.client("sts")
        creds = sts.assume_role(
            RoleArn=role_arn,
            RoleSessionName=session_name,
        )["Credentials"]
        return boto3.client(
            service_name,
            region_name=self.region,
            aws_access_key_id=creds["AccessKeyId"],
            aws_secret_access_key=creds["SecretAccessKey"],
            aws_session_token=creds["SessionToken"],
            endpoint_url=self.endpoint_url,
            **kwargs,
        )


def assert_access_denied(
    fn: Callable[..., Any],
    *args: Any,
    **kwargs: Any,
) -> ClientError:
    """Assert that invoking `fn` fails with an AWS authorization/access-denied error."""
    try:
        fn(*args, **kwargs)
    except ClientError as exc:
        err = exc.response.get("Error", {})
        code = str(err.get("Code", ""))
        status = int(exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0))
        if code in ACCESS_DENIED_CODES or status == 403 or "Denied" in code:
            return exc
        raise AssertionError(
            f"Expected AccessDenied ClientError, got code={code!r} status={status}: {exc}"
        ) from exc

    raise AssertionError("Expected AccessDenied ClientError, but call succeeded.")
