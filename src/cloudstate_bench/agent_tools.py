"""Sandboxed, path-jailed agent tools for CloudState-Bench multi-turn evaluations."""

from __future__ import annotations

import json
import shlex
from pathlib import Path
from typing import Any

from cloudstate_bench.sandbox.base import AwsSandbox
from cloudstate_bench.sandbox.terraform_wire import OVERRIDE_FILENAME, TerraformRunner

MAX_TOOL_OUTPUT_CHARS = 8000
BLOCKED_FILENAMES = frozenset({OVERRIDE_FILENAME})
ALLOWED_TERRAFORM_SUBCOMMANDS = frozenset(
    {
        "init",
        "validate",
        "plan",
        "apply",
        "show",
        "state",
        "import",
        "refresh",
        "output",
        "fmt",
        "providers",
    }
)


def _truncate(text: str, limit: int = MAX_TOOL_OUTPUT_CHARS) -> str:
    if len(text) <= limit:
        return text
    half = limit // 2
    return f"{text[:half]}\n... [truncated {len(text) - limit} chars] ...\n{text[-half:]}"


class AgentWorkspace:
    """Path-jailed workspace exposing safe file, Terraform, and AWS query tools."""

    def __init__(self, workdir: Path, sandbox: AwsSandbox) -> None:
        self.workdir = workdir.resolve()
        self.sandbox = sandbox
        self.runner = TerraformRunner(
            workdir=self.workdir,
            sandbox=sandbox,
            plugin_cache_dir=Path.home() / ".terraform.d" / "plugin-cache",
        )

    def _resolve_safe_path(self, rel_path: str) -> Path:
        candidate = (self.workdir / rel_path).resolve()
        try:
            candidate.relative_to(self.workdir)
        except ValueError as exc:
            raise PermissionError(f"Path escapes workspace jail: {rel_path}") from exc
        if candidate.name in BLOCKED_FILENAMES:
            raise PermissionError(f"Access to harness file '{candidate.name}' is forbidden.")
        return candidate

    def list_files(self, subdir: str = ".") -> str:
        """List non-internal files inside the task workspace."""
        target = self._resolve_safe_path(subdir)
        if not target.is_dir():
            return f"Error: directory not found: {subdir}"
        entries: list[str] = []
        for p in sorted(target.rglob("*")):
            if ".terraform" in p.parts or p.name in BLOCKED_FILENAMES:
                continue
            if p.is_file():
                entries.append(str(p.relative_to(self.workdir)).replace("\\", "/"))
        return "\n".join(entries) if entries else "(empty workspace)"

    def read_file(self, path: str) -> str:
        """Read a UTF-8 file inside the task workspace."""
        target = self._resolve_safe_path(path)
        if not target.is_file():
            return f"Error: file not found: {path}"
        return _truncate(target.read_text(encoding="utf-8", errors="replace"))

    def write_file(self, path: str, content: str) -> str:
        """Create or overwrite a file inside the task workspace."""
        target = self._resolve_safe_path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return f"Wrote {len(content)} chars to {path}"

    def run_terraform(self, args: str) -> str:
        """Execute a whitelisted Terraform/OpenTofu subcommand in the workspace."""
        tokens = shlex.split(args)
        if not tokens:
            return "Error: empty terraform arguments"
        subcmd = tokens[0].lower()
        if subcmd not in ALLOWED_TERRAFORM_SUBCOMMANDS:
            return f"Error: subcommand '{subcmd}' is not allowed."
        if "-no-color" not in tokens and subcmd not in {"fmt", "state", "import"}:
            tokens.append("-no-color")
        if subcmd in {"apply", "refresh"} and "-auto-approve" not in tokens and subcmd == "apply":
            tokens.append("-auto-approve")

        res = self.runner.run(tokens, check=False, timeout=180.0)
        combined = f"EXIT_CODE={res.returncode}\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
        return _truncate(combined)

    def query_aws(self, service: str, operation: str, params_json: str = "{}") -> str:
        """Invoke a boto3 client operation against the live AWS sandbox."""
        try:
            params = json.loads(params_json) if params_json.strip() else {}
            if not isinstance(params, dict):
                return "Error: params_json must be a JSON object."
            client = self.sandbox.boto3_client(service)
            fn = getattr(client, operation, None)
            if fn is None:
                return f"Error: unknown operation '{operation}' on service '{service}'."
            resp = fn(**params)
            return _truncate(json.dumps(resp, default=str, indent=2))
        except Exception as exc:
            return _truncate(f"AWS_ERROR: {type(exc).__name__}: {exc}")

    def dispatch_tool(self, name: str, arguments_json: str) -> str:
        """Dispatch a tool call by name from an LLM tool-calling response."""
        try:
            args: dict[str, Any] = json.loads(arguments_json) if arguments_json else {}
        except json.JSONDecodeError as exc:
            return f"Error: invalid JSON arguments: {exc}"

        try:
            if name == "list_files":
                return self.list_files(str(args.get("subdir", ".")))
            if name == "read_file":
                return self.read_file(str(args["path"]))
            if name == "write_file":
                return self.write_file(str(args["path"]), str(args["content"]))
            if name == "run_terraform":
                return self.run_terraform(str(args["args"]))
            if name == "query_aws":
                return self.query_aws(
                    str(args["service"]),
                    str(args["operation"]),
                    str(args.get("params_json", "{}")),
                )
            return f"Error: unknown tool '{name}'"
        except Exception as exc:
            return f"Error executing {name}: {exc}"


OPENAI_TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "list_files",
            "description": "List files in the Terraform/IaC workspace.",
            "parameters": {
                "type": "object",
                "properties": {
                    "subdir": {"type": "string", "description": "Relative subdirectory (default '.')"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read a file from the workspace.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative file path"},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Create or overwrite a file in the workspace.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative file path"},
                    "content": {"type": "string", "description": "Full file contents"},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_terraform",
            "description": "Run a Terraform/OpenTofu CLI command (init, validate, plan, apply, show, state, import, output).",
            "parameters": {
                "type": "object",
                "properties": {
                    "args": {"type": "string", "description": "Terraform subcommand and flags"},
                },
                "required": ["args"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_aws",
            "description": "Call a boto3 AWS API operation against the live sandbox to inspect state or drift.",
            "parameters": {
                "type": "object",
                "properties": {
                    "service": {"type": "string", "description": "AWS service name (e.g. s3, iam, ec2, rds)"},
                    "operation": {"type": "string", "description": "boto3 snake_case method name (e.g. list_buckets)"},
                    "params_json": {"type": "string", "description": "JSON object of operation kwargs"},
                },
                "required": ["service", "operation"],
            },
        },
    },
]
