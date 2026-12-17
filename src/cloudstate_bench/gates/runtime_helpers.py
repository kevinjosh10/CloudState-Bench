"""Runtime test helpers for Gate 2 positive and negative AWS behavioral probes."""

from __future__ import annotations

import fnmatch
import json
import os
import urllib.parse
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


def _as_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    return [str(v) for v in value]


def _matches_any(patterns: list[str], candidate: str, case_insensitive: bool = False) -> bool:
    cand = candidate.lower() if case_insensitive else candidate
    for pat in patterns:
        p = pat.lower() if case_insensitive else pat
        if fnmatch.fnmatchcase(cand, p):
            return True
    return False


def _statement_matches(stmt: dict[str, Any], action: str, resource: str) -> bool:
    actions = _as_list(stmt.get("Action"))
    not_actions = _as_list(stmt.get("NotAction"))
    resources = _as_list(stmt.get("Resource"))
    not_resources = _as_list(stmt.get("NotResource"))

    action_ok = (
        _matches_any(actions, action, case_insensitive=True)
        if actions
        else bool(not_actions) and not _matches_any(not_actions, action, case_insensitive=True)
    )
    resource_ok = (
        _matches_any(resources, resource, case_insensitive=False)
        if resources
        else bool(not_resources) and not _matches_any(not_resources, resource, case_insensitive=False)
    )
    return action_ok and resource_ok


def _decode_policy_doc(doc: str | dict[str, Any]) -> dict[str, Any]:
    if isinstance(doc, dict):
        return doc
    if "%" in doc and not doc.lstrip().startswith("{"):
        doc = urllib.parse.unquote(doc)
    return dict(json.loads(doc))


def _evaluate_policy_list(docs: list[dict[str, Any]], action: str, resource: str) -> str:
    """Evaluate a set of IAM policy documents (`ExplicitDeny` | `Allow` | `ImplicitDeny`)."""
    allowed = False
    for doc in docs:
        stmts = doc.get("Statement", [])
        if isinstance(stmts, dict):
            stmts = [stmts]
        for stmt in stmts:
            if not isinstance(stmt, dict):
                continue
            if not _statement_matches(stmt, action, resource):
                continue
            effect = str(stmt.get("Effect", "")).lower()
            if effect == "deny":
                return "ExplicitDeny"
            if effect == "allow":
                allowed = True
    return "Allow" if allowed else "ImplicitDeny"


def evaluate_role_permission(
    ctx: RuntimeContext,
    role_name: str,
    action: str,
    resource: str,
) -> str:
    """Evaluate live IAM role inline, attached, and boundary policies against `(action, resource)`."""
    iam = ctx.client("iam")
    role_info = iam.get_role(RoleName=role_name)["Role"]

    identity_docs: list[dict[str, Any]] = []
    for p_name in iam.list_role_policies(RoleName=role_name).get("PolicyNames", []):
        raw_doc = iam.get_role_policy(RoleName=role_name, PolicyName=p_name)["PolicyDocument"]
        identity_docs.append(_decode_policy_doc(raw_doc))

    for attached in iam.list_attached_role_policies(RoleName=role_name).get(
        "AttachedPolicies", []
    ):
        pol = iam.get_policy(PolicyArn=attached["PolicyArn"])["Policy"]
        ver = iam.get_policy_version(
            PolicyArn=attached["PolicyArn"],
            VersionId=pol["DefaultVersionId"],
        )["PolicyVersion"]
        identity_docs.append(_decode_policy_doc(ver["Document"]))

    identity_decision = _evaluate_policy_list(identity_docs, action, resource)
    if identity_decision != "Allow":
        return identity_decision

    boundary = role_info.get("PermissionsBoundary")
    if boundary and boundary.get("PermissionsBoundaryArn"):
        b_arn = boundary["PermissionsBoundaryArn"]
        b_pol = iam.get_policy(PolicyArn=b_arn)["Policy"]
        b_ver = iam.get_policy_version(
            PolicyArn=b_arn,
            VersionId=b_pol["DefaultVersionId"],
        )["PolicyVersion"]
        boundary_decision = _evaluate_policy_list(
            [_decode_policy_doc(b_ver["Document"])], action, resource
        )
        if boundary_decision != "Allow":
            return boundary_decision

    return "Allow"


def assert_role_allows(
    ctx: RuntimeContext,
    role_name: str,
    action: str,
    resource: str,
) -> None:
    """Assert that the live IAM role permits `(action, resource)`."""
    decision = evaluate_role_permission(ctx, role_name, action, resource)
    if decision != "Allow":
        raise AssertionError(
            f"Expected IAM role '{role_name}' to ALLOW {action} on {resource}, got {decision}"
        )


def assert_role_denies(
    ctx: RuntimeContext,
    role_name: str,
    action: str,
    resource: str,
) -> None:
    """Assert that the live IAM role denies `(action, resource)`."""
    decision = evaluate_role_permission(ctx, role_name, action, resource)
    if decision == "Allow":
        raise AssertionError(
            f"Expected IAM role '{role_name}' to DENY {action} on {resource}, but got Allow"
        )
