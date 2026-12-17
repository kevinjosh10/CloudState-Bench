"""Leaderboard data and Markdown failure-taxonomy report generator."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from cloudstate_bench.models import GateId, TaskEvalResult
from cloudstate_bench.scorer import aggregate_results


def load_runs_from_dir(results_dir: Path) -> list[TaskEvalResult]:
    """Load all TaskEvalResult entries from `results_dir/*.json`."""
    if not results_dir.is_dir():
        return []

    runs: list[TaskEvalResult] = []
    for path in sorted(results_dir.glob("*.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(payload, dict) and isinstance(payload.get("runs"), list):
            for item in payload["runs"]:
                runs.append(TaskEvalResult.model_validate(item))
        elif isinstance(payload, list):
            for item in payload:
                runs.append(TaskEvalResult.model_validate(item))
    return runs


def generate_leaderboard_data(
    runs: list[TaskEvalResult],
    benchmark_version: str = "0.1.0",
) -> dict[str, Any]:
    """Build the JSON payload consumed by `docs/index.html`."""
    summary = aggregate_results(runs)
    return {
        "benchmark": "CloudState-Bench",
        "version": benchmark_version,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        **summary,
    }


def build_markdown_report(leaderboard_data: dict[str, Any]) -> str:
    """Render a clean GitHub-flavored Markdown leaderboard and gate taxonomy table."""
    lines = [
        "# CloudState-Bench Leaderboard & Failure Taxonomy",
        "",
        f"Total Runs: **{leaderboard_data.get('total_runs', 0)}** | "
        f"Models Evaluated: **{leaderboard_data.get('models_evaluated', 0)}**",
        "",
        "| Model | Pass Rate | Passed / Total | Avg Cost ($) | Avg Latency (s) | Gate 1 (State) | Gate 2 (Runtime) | Gate 3 (Security) | Gate 4 (FinOps) |",
        "| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for row in leaderboard_data.get("leaderboard", []):
        gpr = row.get("gate_pass_rates", {})
        lines.append(
            f"| `{row['model']}` | {row['pass_rate'] * 100:.1f}% | "
            f"{row['tasks_passed']}/{row['tasks_total']} | "
            f"${row['avg_cost_usd']:.4f} | {row['avg_latency_seconds']:.1f}s | "
            f"{gpr.get(GateId.STATE_PRESERVATION.value, 0.0) * 100:.0f}% | "
            f"{gpr.get(GateId.RUNTIME_BEHAVIOR.value, 0.0) * 100:.0f}% | "
            f"{gpr.get(GateId.SECURITY_LEAST_PRIVILEGE.value, 0.0) * 100:.0f}% | "
            f"{gpr.get(GateId.FINOPS_CONSTRAINTS.value, 0.0) * 100:.0f}% |"
        )
    lines.append("")
    return "\n".join(lines)


def write_leaderboard_artifacts(
    runs: list[TaskEvalResult],
    out_json: Path,
    out_md: Path | None = None,
    benchmark_version: str = "0.1.0",
) -> dict[str, Any]:
    """Generate and write `leaderboard.json` and optional Markdown summary."""
    data = generate_leaderboard_data(runs, benchmark_version=benchmark_version)
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

    if out_md is not None:
        out_md.parent.mkdir(parents=True, exist_ok=True)
        out_md.write_text(build_markdown_report(data), encoding="utf-8")

    return data
