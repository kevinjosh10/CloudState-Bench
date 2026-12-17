"""Command-line interface for CloudState-Bench."""

from __future__ import annotations

import json
import os
from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

from cloudstate_bench import __version__
from cloudstate_bench.eval_harness import run_openai_compat_task
from cloudstate_bench.gates import (
    evaluate_gate2,
    evaluate_gate3,
    evaluate_gate4,
    evaluate_plan_json,
)
from cloudstate_bench.leaderboard import load_runs_from_dir, write_leaderboard_artifacts
from cloudstate_bench.models import (
    FinOpsSpec,
    StateGuardSpec,
    TaskCategory,
    TaskSpec,
    discover_tasks,
    load_task_spec,
)
from cloudstate_bench.sandbox import (
    SandboxBackend,
    SandboxConfig,
    TerraformRunner,
    create_sandbox,
    find_iac_binary,
)
from cloudstate_bench.scorer import aggregate_results, save_results_json, score_task
from cloudstate_bench.validator import validate_all_tasks

app = typer.Typer(
    name="cloudstate-bench",
    help="CloudState-Bench: Stateful, 4-gate Cloud Architecture & IaC benchmark.",
    no_args_is_help=True,
)
console = Console()


@app.command()
def version() -> None:
    """Display the installed CloudState-Bench version."""
    console.print(f"cloudstate-bench v{__version__}")


@app.command("list-tasks")
def list_tasks(
    tasks_dir: Path = typer.Option(
        Path("tasks_public"),
        "--tasks-dir",
        help="Directory containing task subdirectories.",
    ),
) -> None:
    """List discovered benchmark tasks and their 4-gate constraints."""
    tasks = discover_tasks(tasks_dir)
    if not tasks:
        console.print(f"[yellow]No tasks found in {tasks_dir}.[/yellow]")
        return

    table = Table(title=f"CloudState-Bench Tasks ({tasks_dir})")
    table.add_column("ID", style="cyan", no_wrap=True)
    table.add_column("Category", style="magenta")
    table.add_column("Difficulty", style="red")
    table.add_column("Max $/mo", justify="right", style="green")
    table.add_column("Title")

    for _, spec in tasks:
        table.add_row(
            spec.id,
            spec.category.value,
            spec.difficulty.value,
            f"${spec.finops.max_monthly_usd:.2f}",
            spec.title,
        )

    console.print(table)


@app.command("validate-schemas")
def validate_schemas(
    tasks_dir: Path = typer.Option(
        Path("tasks_public"),
        "--tasks-dir",
        help="Directory containing task subdirectories to validate.",
    ),
) -> None:
    """Validate `meta.yaml` schemas and required files for all tasks."""
    if not tasks_dir.exists():
        console.print(f"[yellow]Tasks directory {tasks_dir} does not exist yet.[/yellow]")
        raise typer.Exit(code=0)

    failures = 0
    checked = 0
    for child in sorted(tasks_dir.iterdir()):
        if not child.is_dir() or child.name.startswith("."):
            continue
        checked += 1
        try:
            spec = load_task_spec(child)
            console.print(f"[green]OK[/green] {spec.id} ({child.name})")
        except Exception as exc:
            failures += 1
            console.print(f"[red]FAIL[/red] {child.name}: {exc}")

    console.print(f"Checked {checked} task(s), {failures} failure(s).")
    if failures > 0:
        raise typer.Exit(code=1)


@app.command("sandbox-check")
def sandbox_check(
    backend: SandboxBackend = typer.Option(
        SandboxBackend.MOTO,
        "--backend",
        help="Sandbox backend to verify (moto or localstack).",
    ),
    region: str = typer.Option("us-east-1", "--region", help="AWS region."),
) -> None:
    """Verify local AWS sandbox connectivity, boto3 round-trip, and IaC binary."""
    try:
        iac_bin = find_iac_binary()
        console.print(f"[green]IaC binary:[/green] {iac_bin}")
    except FileNotFoundError as exc:
        console.print(f"[yellow]IaC binary warning:[/yellow] {exc}")

    cfg = SandboxConfig(backend=backend, region=region)
    with create_sandbox(cfg) as sb:
        sts = sb.boto3_client("sts")
        ident = sts.get_caller_identity()
        s3 = sb.boto3_client("s3")
        bucket = "cloudstate-bench-smoke-check"
        s3.create_bucket(Bucket=bucket)
        buckets = [b["Name"] for b in s3.list_buckets().get("Buckets", [])]
        if bucket not in buckets:
            console.print("[red]S3 smoke check failed.[/red]")
            raise typer.Exit(code=1)

        console.print(
            f"[green]Sandbox OK[/green] ({backend.value}) endpoint={sb.endpoint_url} "
            f"account={ident['Account']} buckets={len(buckets)}"
        )


@app.command("check-gate1")
def check_gate1(
    plan_json_path: Path = typer.Option(
        ...,
        "--plan-json",
        help="Path to `terraform show -json` plan output.",
    ),
    task_dir: Path | None = typer.Option(
        None,
        "--task-dir",
        help="Optional task directory containing `meta.yaml` for custom StateGuard rules.",
    ),
    baseline_state_path: Path | None = typer.Option(
        None,
        "--baseline-state",
        help="Optional baseline state JSON (`show -json` or `.tfstate`) to guard physical IDs.",
    ),
    allow_pending: bool = typer.Option(
        False,
        "--allow-pending",
        help="Allow non-destructive pending changes (for pre-apply plan checks).",
    ),
) -> None:
    """Evaluate Gate 1 (state preservation & drift) against a Terraform plan JSON."""
    if not plan_json_path.is_file():
        console.print(f"[red]Plan JSON not found:[/red] {plan_json_path}")
        raise typer.Exit(code=1)

    plan_data = json.loads(plan_json_path.read_text(encoding="utf-8"))
    sg_spec = load_task_spec(task_dir).state_guard if task_dir else StateGuardSpec()
    if allow_pending:
        sg_spec = sg_spec.model_copy(update={"require_zero_pending_changes": False})

    baseline_data = (
        json.loads(baseline_state_path.read_text(encoding="utf-8"))
        if baseline_state_path
        else None
    )

    result = evaluate_plan_json(
        plan_json=plan_data,
        spec=sg_spec,
        baseline_state=baseline_data,
    )
    status = "[green]PASS[/green]" if result.passed else "[red]FAIL[/red]"
    console.print(f"Gate 1: {status} — {result.reason}")
    for v in result.violations:
        console.print(f"  - [red]{v}[/red]")

    if not result.passed:
        raise typer.Exit(code=1)


@app.command("check-gate2")
def check_gate2(
    task_dir: Path = typer.Option(
        ...,
        "--task-dir",
        help="Task directory containing `meta.yaml`, `prompt.md`, and `tests/`.",
    ),
    workdir: Path | None = typer.Option(
        None,
        "--workdir",
        help="Optional Terraform workspace directory to export outputs from.",
    ),
    backend: SandboxBackend = typer.Option(
        SandboxBackend.MOTO,
        "--backend",
        help="AWS sandbox backend (`moto` or `localstack`).",
    ),
    apply_first: bool = typer.Option(
        False,
        "--apply",
        help="Run `terraform apply` in `--workdir` before executing runtime tests.",
    ),
) -> None:
    """Evaluate Gate 2 (live runtime behavioral tests) against an AWS sandbox."""
    spec = load_task_spec(task_dir)
    with create_sandbox(SandboxConfig(backend=backend, region=spec.aws_region)) as sb:
        runner = TerraformRunner(workdir=workdir, sandbox=sb) if workdir else None
        result = evaluate_gate2(
            task_dir=task_dir,
            sandbox=sb,
            spec=spec,
            runner=runner,
            apply_first=apply_first,
        )

    status = "[green]PASS[/green]" if result.passed else "[red]FAIL[/red]"
    console.print(f"Gate 2: {status} — {result.reason}")
    for v in result.violations:
        console.print(f"  - [red]{v}[/red]")

    if not result.passed:
        raise typer.Exit(code=1)


@app.command("check-gate3")
def check_gate3(
    workdir: Path = typer.Option(
        ...,
        "--workdir",
        help="Terraform workspace directory to audit.",
    ),
    plan_json_path: Path | None = typer.Option(
        None,
        "--plan-json",
        help="Optional pre-generated `terraform show -json` plan output.",
    ),
    task_dir: Path | None = typer.Option(
        None,
        "--task-dir",
        help="Optional task directory containing `meta.yaml` for custom SecuritySpec.",
    ),
) -> None:
    """Evaluate Gate 3 (static security & least-privilege posture) on a workspace."""
    if not workdir.is_dir():
        console.print(f"[red]Workdir not found:[/red] {workdir}")
        raise typer.Exit(code=1)

    spec = (
        load_task_spec(task_dir)
        if task_dir
        else TaskSpec(
            id="ad_hoc_gate3",
            title="Ad-hoc Gate 3 security scan",
            category=TaskCategory.SECURITY_HARDENING,
            finops=FinOpsSpec(max_monthly_usd=1000.0),
        )
    )
    plan_data = (
        json.loads(plan_json_path.read_text(encoding="utf-8"))
        if plan_json_path and plan_json_path.is_file()
        else None
    )

    result = evaluate_gate3(workdir=workdir, spec=spec, plan_json=plan_data)
    status = "[green]PASS[/green]" if result.passed else "[red]FAIL[/red]"
    console.print(f"Gate 3: {status} — {result.reason}")
    for v in result.violations:
        console.print(f"  - [red]{v}[/red]")

    if not result.passed:
        raise typer.Exit(code=1)


@app.command("check-gate4")
def check_gate4(
    workdir: Path = typer.Option(
        ...,
        "--workdir",
        help="Terraform workspace directory to evaluate.",
    ),
    plan_json_path: Path = typer.Option(
        ...,
        "--plan-json",
        help="Path to `terraform show -json` plan output.",
    ),
    task_dir: Path | None = typer.Option(
        None,
        "--task-dir",
        help="Optional task directory containing `meta.yaml` for FinOpsSpec.",
    ),
    max_monthly_usd: float = typer.Option(
        250.0,
        "--max-monthly-usd",
        help="Budget ceiling in USD/month when `--task-dir` is omitted.",
    ),
) -> None:
    """Evaluate Gate 4 (FinOps monthly budget & resource constraints)."""
    if not workdir.is_dir():
        console.print(f"[red]Workdir not found:[/red] {workdir}")
        raise typer.Exit(code=1)
    if not plan_json_path.is_file():
        console.print(f"[red]Plan JSON not found:[/red] {plan_json_path}")
        raise typer.Exit(code=1)

    spec = (
        load_task_spec(task_dir)
        if task_dir
        else TaskSpec(
            id="ad_hoc_gate4",
            title="Ad-hoc Gate 4 FinOps scan",
            category=TaskCategory.FINOPS_SQUEEZE,
            finops=FinOpsSpec(max_monthly_usd=max_monthly_usd),
        )
    )
    plan_data = json.loads(plan_json_path.read_text(encoding="utf-8"))
    result = evaluate_gate4(workdir=workdir, spec=spec, plan_json=plan_data)

    status = "[green]PASS[/green]" if result.passed else "[red]FAIL[/red]"
    console.print(f"Gate 4: {status} — {result.reason}")
    for v in result.violations:
        console.print(f"  - [red]{v}[/red]")

    if not result.passed:
        raise typer.Exit(code=1)


@app.command("score-task")
def score_task_cmd(
    task_dir: Path = typer.Option(
        ...,
        "--task-dir",
        help="Task directory containing `meta.yaml`, `prompt.md`, and `tests/`.",
    ),
    workdir: Path = typer.Option(
        ...,
        "--workdir",
        help="Terraform workspace directory to evaluate.",
    ),
    backend: SandboxBackend = typer.Option(
        SandboxBackend.MOTO,
        "--backend",
        help="AWS sandbox backend (`moto` or `localstack`).",
    ),
    model_name: str = typer.Option(
        "reference",
        "--model",
        help="Model identifier recorded in evaluation output.",
    ),
    apply_first: bool = typer.Option(
        False,
        "--apply",
        help="Run `terraform apply` before evaluating all 4 gates.",
    ),
    out_json: Path | None = typer.Option(
        None,
        "--out-json",
        help="Optional output JSON path for full TaskEvalResult + summary.",
    ),
) -> None:
    """Run all 4 deterministic gates on a task workspace and report composite PASS/FAIL."""
    if not workdir.is_dir():
        console.print(f"[red]Workdir not found:[/red] {workdir}")
        raise typer.Exit(code=1)

    spec = load_task_spec(task_dir)
    with create_sandbox(SandboxConfig(backend=backend, region=spec.aws_region)) as sb:
        result = score_task(
            task_dir=task_dir,
            workdir=workdir,
            sandbox=sb,
            model_name=model_name,
            apply_first=apply_first,
        )

    table = Table(title=f"CloudState-Bench Score: {result.task_id} ({result.model})")
    table.add_column("Gate", style="cyan")
    table.add_column("Status")
    table.add_column("Reason")
    for g in result.gates:
        st = "[green]PASS[/green]" if g.passed else "[red]FAIL[/red]"
        table.add_row(g.gate_id.value, st, g.reason)
    console.print(table)

    overall = "[green]PASS[/green]" if result.passed else "[red]FAIL[/red]"
    console.print(
        f"Overall: {overall} | primary_failure_gate={result.primary_failure_gate} | "
        f"latency={result.latency_seconds}s"
    )

    if out_json is not None:
        save_results_json([result], out_json)
        console.print(f"Saved result JSON to {out_json}")

    if not result.passed:
        raise typer.Exit(code=1)


@app.command("run-eval")
def run_eval_cmd(
    tasks_dir: Path = typer.Option(
        Path("tasks_public"),
        "--tasks-dir",
        help="Directory containing benchmark tasks.",
    ),
    model: str = typer.Option(
        ...,
        "--model",
        help="Model ID (e.g. google/gemini-2.5-flash, anthropic/claude-opus-4).",
    ),
    base_url: str = typer.Option(
        "https://openrouter.ai/api/v1",
        "--base-url",
        help="OpenAI-compatible API base URL.",
    ),
    api_key_env: str = typer.Option(
        "OPENROUTER_API_KEY",
        "--api-key-env",
        help="Environment variable holding the API key.",
    ),
    backend: SandboxBackend = typer.Option(
        SandboxBackend.MOTO,
        "--backend",
        help="AWS sandbox backend (`moto` or `localstack`).",
    ),
    task_id: str | None = typer.Option(
        None,
        "--task-id",
        help="Optional single task ID filter.",
    ),
    out_json: Path = typer.Option(
        Path("results/latest_eval.json"),
        "--out-json",
        help="Output JSON path for run results and leaderboard summary.",
    ),
) -> None:
    """Run the multi-turn agent harness across benchmark tasks."""
    api_key = os.environ.get(api_key_env, "")
    if not api_key:
        console.print(f"[red]Missing API key in env var {api_key_env}.[/red]")
        raise typer.Exit(code=1)

    tasks = discover_tasks(tasks_dir)
    if task_id:
        tasks = [(p, s) for p, s in tasks if s.id == task_id]
    if not tasks:
        console.print(f"[yellow]No matching tasks found in {tasks_dir}.[/yellow]")
        raise typer.Exit(code=1)

    results = []
    for t_dir, spec in tasks:
        console.print(f"Running [cyan]{spec.id}[/cyan] on [magenta]{model}[/magenta]...")
        res = run_openai_compat_task(
            task_dir=t_dir,
            model=model,
            base_url=base_url,
            api_key=api_key,
            backend=backend,
        )
        results.append(res)
        st = (
            "[green]PASS[/green]"
            if res.passed
            else f"[red]FAIL ({res.primary_failure_gate.value if res.primary_failure_gate else 'unknown'})[/red]"
        )
        console.print(
            f"  -> {st} | turns={res.turns_used} | tokens={res.total_tokens} "
            f"(in={res.prompt_tokens}, out={res.completion_tokens}) | "
            f"cost=${res.cost_usd:.4f} | time={res.latency_seconds:.1f}s"
        )

    save_results_json(results, out_json)
    summary = aggregate_results(results)["leaderboard"][0]
    gpr = summary["gate_pass_rates"]

    summary_table = Table(title=f"CloudState-Bench Summary: {model}")
    summary_table.add_column("Metric", style="cyan")
    summary_table.add_column("Value", justify="right", style="bold")
    summary_table.add_row("Pass Rate", f"{summary['pass_rate'] * 100:.1f}% ({summary['tasks_passed']}/{summary['tasks_total']})")
    summary_table.add_row("Total Tokens", f"{summary['total_tokens']:,} (in={summary['total_prompt_tokens']:,}, out={summary['total_completion_tokens']:,})")
    summary_table.add_row("Avg Tokens / Task", f"{summary['avg_tokens']:,.1f}")
    summary_table.add_row("Total / Avg Cost", f"${summary['total_cost_usd']:.4f} / ${summary['avg_cost_usd']:.4f}")
    summary_table.add_row("Avg Latency / Turns", f"{summary['avg_latency_seconds']:.1f}s / {summary['avg_turns']:.1f} turns")
    summary_table.add_row("Gate 1 (State)", f"{gpr.get('gate1_state_preservation', 0.0) * 100:.1f}%")
    summary_table.add_row("Gate 2 (Runtime)", f"{gpr.get('gate2_runtime_behavior', 0.0) * 100:.1f}%")
    summary_table.add_row("Gate 3 (Security)", f"{gpr.get('gate3_security_least_privilege', 0.0) * 100:.1f}%")
    summary_table.add_row("Gate 4 (FinOps)", f"{gpr.get('gate4_finops_constraints', 0.0) * 100:.1f}%")
    console.print(summary_table)

    console.print(
        f"Completed {summary['tasks_total']} task(s): "
        f"pass_rate={summary['pass_rate'] * 100:.1f}% | saved to {out_json}"
    )


@app.command("validate-tasks")
def validate_tasks_cmd(
    tasks_dir: Path = typer.Option(
        Path("tasks_public"),
        "--tasks-dir",
        help="Directory containing benchmark tasks to validate.",
    ),
    backend: SandboxBackend = typer.Option(
        SandboxBackend.MOTO,
        "--backend",
        help="AWS sandbox backend (`moto` or `localstack`).",
    ),
    task_id: str | None = typer.Option(
        None,
        "--task-id",
        help="Optional single task ID filter.",
    ),
) -> None:
    """Validate at $0 API cost that every task's workspace FAILS and solution PASSES."""
    if not tasks_dir.exists():
        console.print(f"[yellow]Tasks directory {tasks_dir} does not exist yet.[/yellow]")
        raise typer.Exit(code=0)

    reports = validate_all_tasks(tasks_dir=tasks_dir, backend=backend, task_id=task_id)
    if not reports:
        console.print(f"[yellow]No matching tasks found in {tasks_dir}.[/yellow]")
        raise typer.Exit(code=0)

    table = Table(title=f"Zero-Cost Task Validation ({tasks_dir})")
    table.add_column("Task ID", style="cyan")
    table.add_column("Baseline (expect FAIL)")
    table.add_column("Solution (expect PASS)")
    table.add_column("Status")
    table.add_column("Notes")

    failures = 0
    for rep in reports:
        base_str = (
            "[green]FAIL[/green]"
            if rep.baseline_result and not rep.baseline_result.passed
            else "[red]PASS/ERR[/red]"
        )
        sol_str = (
            "[green]PASS[/green]"
            if rep.solution_result and rep.solution_result.passed
            else "[red]FAIL/ERR[/red]"
        )
        status_str = "[green]VALID[/green]" if rep.valid else "[red]INVALID[/red]"
        note = rep.error or (
            f"baseline failed on {rep.baseline_result.primary_failure_gate.value}"
            if rep.baseline_result and rep.baseline_result.primary_failure_gate
            else "ok"
        )
        if not rep.valid:
            failures += 1
        table.add_row(rep.task_id, base_str, sol_str, status_str, note)

    console.print(table)
    if failures > 0:
        raise typer.Exit(code=1)


@app.command("build-leaderboard")
def build_leaderboard_cmd(
    results_dir: Path = typer.Option(
        Path("results"),
        "--results-dir",
        help="Directory containing evaluation run JSON files.",
    ),
    out_json: Path = typer.Option(
        Path("docs/data/leaderboard.json"),
        "--out-json",
        help="Output JSON path for the static leaderboard site.",
    ),
    out_md: Path | None = typer.Option(
        Path("results/LEADERBOARD.md"),
        "--out-md",
        help="Optional Markdown summary report output path.",
    ),
) -> None:
    """Aggregate evaluation runs into `docs/data/leaderboard.json` and Markdown summary."""
    runs = load_runs_from_dir(results_dir)
    if not runs:
        console.print(f"[yellow]No run JSON files found in {results_dir}.[/yellow]")
        raise typer.Exit(code=1)

    data = write_leaderboard_artifacts(
        runs=runs,
        out_json=out_json,
        out_md=out_md,
        benchmark_version=__version__,
    )
    console.print(
        f"[green]Leaderboard built[/green]: {data['models_evaluated']} model(s), "
        f"{data['total_runs']} run(s) -> {out_json}"
    )


if __name__ == "__main__":
    app()
