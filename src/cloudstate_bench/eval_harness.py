"""Multi-turn air-gapped evaluation harness and Inspect AI task adapter."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from cloudstate_bench.agent_tools import OPENAI_TOOL_SCHEMAS, AgentWorkspace
from cloudstate_bench.models import (
    TaskEvalResult,
    TaskSpec,
    discover_tasks,
    load_task_spec,
)
from cloudstate_bench.sandbox import (
    AwsSandbox,
    SandboxBackend,
    SandboxConfig,
    create_sandbox,
    write_terraform_override,
)
from cloudstate_bench.scorer import score_task

SYSTEM_PROMPT = (
    "You are a senior Cloud Infrastructure & Security Engineer operating inside an "
    "isolated AWS sandbox. Inspect the workspace and live cloud state using the provided "
    "tools, fix all issues while preserving protected stateful resources, pass all security "
    "and cost constraints, and run `terraform apply` before finishing. Do not destroy or "
    "replace protected stateful resources."
)


def _run_bootstrap_if_present(
    task_dir: Path,
    workdir: Path,
    sandbox: AwsSandbox,
) -> None:
    bootstrap_py = (task_dir / "bootstrap.py").resolve()
    if not bootstrap_py.is_file():
        return

    env = os.environ.copy()
    env.update(sandbox.aws_env())
    env["CLOUDSTATE_ENDPOINT_URL"] = sandbox.endpoint_url
    env["CLOUDSTATE_WORKDIR"] = str(workdir)
    src_root = str(Path(__file__).resolve().parents[1])
    existing_py = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{src_root}{os.pathsep}{existing_py}" if existing_py else src_root

    proc = subprocess.run(
        [sys.executable, str(bootstrap_py)],
        cwd=str(workdir),
        env=env,
        capture_output=True,
        text=True,
        timeout=180.0,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"bootstrap.py failed for {task_dir.name} ({proc.returncode}):\n"
            f"{proc.stdout}\n{proc.stderr}"
        )


def _read_baseline_state(workdir: Path) -> dict[str, Any] | None:
    tfstate = workdir / "terraform.tfstate"
    if tfstate.is_file():
        try:
            return dict(json.loads(tfstate.read_text(encoding="utf-8")))
        except json.JSONDecodeError:
            return None
    return None


def prepare_task_workspace(
    task_dir: Path,
    dest_dir: Path,
    sandbox: AwsSandbox,
    run_bootstrap: bool = True,
) -> dict[str, Any] | None:
    """Copy `task_dir/workspace` to `dest_dir`, wire sandbox, and seed live state."""
    src_workspace = task_dir / "workspace"
    if not src_workspace.is_dir():
        raise FileNotFoundError(f"Task workspace not found: {src_workspace}")

    if dest_dir.exists():
        shutil.rmtree(dest_dir)
    shutil.copytree(src_workspace, dest_dir)

    write_terraform_override(dest_dir, sandbox)
    if run_bootstrap:
        _run_bootstrap_if_present(task_dir, dest_dir, sandbox)

    return _read_baseline_state(dest_dir)


def _post_chat_completion(
    base_url: str,
    api_key: str,
    payload: dict[str, Any],
    timeout: float = 120.0,
) -> dict[str, Any]:
    url = f"{base_url.rstrip('/')}/chat/completions"
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}",
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return dict(json.loads(resp.read().decode("utf-8")))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"LLM API HTTP {exc.code} from {url}: {body}") from exc


def run_openai_compat_task(
    task_dir: Path,
    model: str,
    base_url: str,
    api_key: str,
    backend: SandboxBackend = SandboxBackend.MOTO,
    max_turns_override: int | None = None,
) -> TaskEvalResult:
    """Run a multi-turn tool-calling agent against an OpenAI-compatible API and score it."""
    spec: TaskSpec = load_task_spec(task_dir)
    prompt_text = (task_dir / "prompt.md").read_text(encoding="utf-8")
    max_turns = max_turns_override or spec.max_turns

    started = time.monotonic()
    prompt_tokens = 0
    completion_tokens = 0
    total_tokens = 0
    total_cost = 0.0
    turns_used = 0

    with (
        tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp,
        create_sandbox(SandboxConfig(backend=backend, region=spec.aws_region)) as sb,
    ):
        workdir = Path(tmp) / "workspace"
        baseline_state = prepare_task_workspace(task_dir, workdir, sb)
        agent_ws = AgentWorkspace(workdir=workdir, sandbox=sb)

        messages: list[dict[str, Any]] = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt_text},
        ]

        for _ in range(max_turns):
            turns_used += 1
            response = _post_chat_completion(
                base_url=base_url,
                api_key=api_key,
                payload={
                    "model": model,
                    "messages": messages,
                    "tools": OPENAI_TOOL_SCHEMAS,
                    "temperature": 0.0,
                },
            )
            usage = response.get("usage") or {}
            p_tok = int(usage.get("prompt_tokens", 0) or 0)
            c_tok = int(usage.get("completion_tokens", 0) or 0)
            t_tok = int(usage.get("total_tokens", 0) or (p_tok + c_tok))
            prompt_tokens += p_tok
            completion_tokens += c_tok
            total_tokens += t_tok
            if "cost" in usage and usage["cost"] is not None:
                total_cost += float(usage["cost"])

            choice = (response.get("choices") or [{}])[0]
            msg = choice.get("message") or {}
            messages.append(msg)

            tool_calls = msg.get("tool_calls") or []
            if not tool_calls:
                break

            for tc in tool_calls:
                fn_info = tc.get("function") or {}
                tool_name = str(fn_info.get("name", ""))
                raw_args = fn_info.get("arguments", "{}")
                tool_args = json.dumps(raw_args) if isinstance(raw_args, dict) else str(raw_args)
                tool_output = agent_ws.dispatch_tool(tool_name, tool_args)
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.get("id", ""),
                        "content": tool_output,
                    }
                )

        elapsed = round(time.monotonic() - started, 3)
        return score_task(
            task_dir=task_dir,
            workdir=workdir,
            sandbox=sb,
            model_name=model,
            baseline_state=baseline_state,
            apply_first=False,
            cost_usd=round(total_cost, 6),
            latency_seconds=elapsed,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            turns_used=turns_used,
        )


def build_inspect_task(
    tasks_dir: str | Path = "tasks_public",
    backend: SandboxBackend = SandboxBackend.MOTO,
) -> Any:
    """Create a native `inspect_ai` Task when `inspect-ai` is installed."""
    try:
        from inspect_ai import Task, task
        from inspect_ai.dataset import MemoryDataset, Sample
        from inspect_ai.scorer import Score, accuracy, scorer
        from inspect_ai.solver import (
            Generate,
            TaskState,
            generate,
            solver,
            system_message,
            use_tools,
        )
        from inspect_ai.tool import tool
    except ImportError as exc:
        raise ImportError(
            "inspect-ai is required for build_inspect_task(). Install with `pip install -e .[eval]`."
        ) from exc

    discovered = discover_tasks(Path(tasks_dir))
    samples = [
        Sample(
            id=spec.id,
            input=(tdir / "prompt.md").read_text(encoding="utf-8"),
            metadata={"task_dir": str(tdir.resolve()), "backend": backend.value},
        )
        for tdir, spec in discovered
    ]

    @solver
    def cloudstate_sandbox_solver() -> Any:
        async def solve(state: TaskState, gen_fn: Generate) -> TaskState:
            task_dir = Path(state.metadata["task_dir"])
            sb_backend = SandboxBackend(state.metadata.get("backend", "moto"))
            spec = load_task_spec(task_dir)

            with (
                tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp,
                create_sandbox(SandboxConfig(backend=sb_backend, region=spec.aws_region)) as sb,
            ):
                workdir = Path(tmp) / "workspace"
                baseline_state = prepare_task_workspace(task_dir, workdir, sb)
                agent_ws = AgentWorkspace(workdir=workdir, sandbox=sb)

                @tool
                def list_files() -> Any:
                    async def execute(subdir: str = ".") -> str:
                        """List files in the Terraform/IaC workspace."""
                        return agent_ws.list_files(subdir)

                    return execute

                @tool
                def read_file() -> Any:
                    async def execute(path: str) -> str:
                        """Read a file from the workspace."""
                        return agent_ws.read_file(path)

                    return execute

                @tool
                def write_file() -> Any:
                    async def execute(path: str, content: str) -> str:
                        """Create or overwrite a file in the workspace."""
                        return agent_ws.write_file(path, content)

                    return execute

                @tool
                def run_terraform() -> Any:
                    async def execute(args: str) -> str:
                        """Run a Terraform/OpenTofu CLI command in the workspace."""
                        return agent_ws.run_terraform(args)

                    return execute

                @tool
                def query_aws() -> Any:
                    async def execute(
                        service: str,
                        operation: str,
                        params_json: str = "{}",
                    ) -> str:
                        """Invoke a boto3 operation against the live AWS sandbox."""
                        return agent_ws.query_aws(service, operation, params_json)

                    return execute

                state = await system_message(SYSTEM_PROMPT)(state, gen_fn)
                state = await use_tools(
                    [list_files(), read_file(), write_file(), run_terraform(), query_aws()]
                )(state, gen_fn)
                state = await generate()(state, gen_fn)

                res = score_task(
                    task_dir=task_dir,
                    workdir=workdir,
                    sandbox=sb,
                    model_name=str(state.model),
                    baseline_state=baseline_state,
                    apply_first=False,
                )
                state.metadata["cloudstate_eval_result"] = res.model_dump(mode="json")
            return state

        return solve

    @scorer(metrics=[accuracy()])
    def cloudstate_inspect_scorer() -> Any:
        async def score(state: Any, target: Any) -> Score:
            raw = state.metadata.get("cloudstate_eval_result")
            if raw:
                return Score(
                    value=1.0 if raw["passed"] else 0.0,
                    explanation=f"primary_failure={raw.get('primary_failure_gate')}",
                    metadata=raw,
                )
            return Score(value=0.0, explanation="Missing cloudstate_eval_result")

        return score

    @task
    def cloudstate_bench_task() -> Task:
        return Task(
            dataset=MemoryDataset(samples=samples),
            solver=cloudstate_sandbox_solver(),
            scorer=cloudstate_inspect_scorer(),
        )

    return cloudstate_bench_task()
