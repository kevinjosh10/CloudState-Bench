"""Command-line interface for CloudState-Bench."""

from __future__ import annotations

from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

from cloudstate_bench import __version__
from cloudstate_bench.models import discover_tasks, load_task_spec
from cloudstate_bench.sandbox import (
    SandboxBackend,
    SandboxConfig,
    create_sandbox,
    find_iac_binary,
)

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


if __name__ == "__main__":
    app()
