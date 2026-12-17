"""Unified 4-gate composite scorer and failure taxonomy aggregator."""

from __future__ import annotations

import json
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

from cloudstate_bench.gates.gate1_state import evaluate_gate1
from cloudstate_bench.gates.gate2_runtime import evaluate_gate2
from cloudstate_bench.gates.gate3_security import evaluate_gate3
from cloudstate_bench.gates.gate4_finops import evaluate_gate4
from cloudstate_bench.models import (
    GateId,
    GateResult,
    TaskEvalResult,
    load_task_spec,
)
from cloudstate_bench.sandbox.base import AwsSandbox
from cloudstate_bench.sandbox.terraform_wire import TerraformRunner


def _default_plugin_cache_dir() -> Path:
    return Path.home() / ".terraform.d" / "plugin-cache"


def _load_plan_if_present(runner: TerraformRunner) -> dict[str, Any] | None:
    plan_path = runner.workdir / "gate1_verify.tfplan"
    if not plan_path.is_file():
        return None
    try:
        return runner.show_plan_json("gate1_verify.tfplan")
    except RuntimeError:
        return None


def score_task(
    task_dir: Path,
    workdir: Path,
    sandbox: AwsSandbox,
    model_name: str = "reference",
    baseline_state: dict[str, Any] | None = None,
    apply_first: bool = False,
    cost_usd: float = 0.0,
    latency_seconds: float | None = None,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    total_tokens: int = 0,
    turns_used: int = 0,
    plugin_cache_dir: Path | None = None,
) -> TaskEvalResult:
    """Execute all 4 deterministic gates on `workdir` and return a TaskEvalResult."""
    started = time.monotonic()
    spec = load_task_spec(task_dir)
    runner = TerraformRunner(
        workdir=workdir,
        sandbox=sandbox,
        plugin_cache_dir=plugin_cache_dir or _default_plugin_cache_dir(),
    )

    if apply_first:
        try:
            runner.apply()
        except RuntimeError:
            # Gate 1 and Gate 2 will capture plan/runtime errors cleanly as gate failures.
            pass

    g1: GateResult = evaluate_gate1(runner=runner, spec=spec, baseline_state=baseline_state)
    plan_json = _load_plan_if_present(runner)

    g2: GateResult = evaluate_gate2(
        task_dir=task_dir,
        sandbox=sandbox,
        spec=spec,
        runner=runner,
        apply_first=False,
    )
    g3: GateResult = evaluate_gate3(
        workdir=workdir,
        spec=spec,
        runner=None if plan_json is not None else runner,
        plan_json=plan_json,
    )
    g4: GateResult = evaluate_gate4(
        workdir=workdir,
        spec=spec,
        runner=None if plan_json is not None else runner,
        plan_json=plan_json,
    )

    gates = [g1, g2, g3, g4]
    passed = all(g.passed for g in gates)
    elapsed = latency_seconds if latency_seconds is not None else round(time.monotonic() - started, 3)

    return TaskEvalResult(
        task_id=spec.id,
        model=model_name,
        passed=passed,
        gates=gates,
        cost_usd=cost_usd,
        latency_seconds=elapsed,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=total_tokens or (prompt_tokens + completion_tokens),
        turns_used=turns_used,
    )


def aggregate_results(results: list[TaskEvalResult]) -> dict[str, Any]:
    """Aggregate TaskEvalResult entries into a leaderboard and per-gate failure taxonomy."""
    by_model: dict[str, list[TaskEvalResult]] = defaultdict(list)
    for res in results:
        by_model[res.model].append(res)

    leaderboard: list[dict[str, Any]] = []
    for model, items in sorted(by_model.items()):
        total = len(items)
        passed_count = sum(1 for r in items if r.passed)
        total_cost = round(sum(r.cost_usd for r in items), 4)
        avg_cost = round(total_cost / total, 4) if total else 0.0
        avg_latency = round(sum(r.latency_seconds for r in items) / total, 3) if total else 0.0
        avg_turns = round(sum(r.turns_used for r in items) / total, 2) if total else 0.0
        total_prompt = sum(r.prompt_tokens for r in items)
        total_completion = sum(r.completion_tokens for r in items)
        total_toks = sum(r.total_tokens for r in items)
        avg_toks = round(total_toks / total, 1) if total else 0.0

        gate_pass_counts: dict[str, int] = {g.value: 0 for g in GateId}
        primary_failures: dict[str, int] = {g.value: 0 for g in GateId}

        for r in items:
            for g in r.gates:
                if g.passed:
                    gate_pass_counts[g.gate_id.value] += 1
            if r.primary_failure_gate is not None:
                primary_failures[r.primary_failure_gate.value] += 1

        gate_pass_rates = {
            gid: round(cnt / total, 4) if total else 0.0
            for gid, cnt in gate_pass_counts.items()
        }

        leaderboard.append(
            {
                "model": model,
                "tasks_total": total,
                "tasks_passed": passed_count,
                "pass_rate": round(passed_count / total, 4) if total else 0.0,
                "total_cost_usd": total_cost,
                "avg_cost_usd": avg_cost,
                "avg_latency_seconds": avg_latency,
                "avg_turns": avg_turns,
                "total_prompt_tokens": total_prompt,
                "total_completion_tokens": total_completion,
                "total_tokens": total_toks,
                "avg_tokens": avg_toks,
                "gate_pass_rates": gate_pass_rates,
                "primary_failure_breakdown": primary_failures,
            }
        )

    leaderboard.sort(key=lambda row: (-row["pass_rate"], row["avg_cost_usd"], row["model"]))
    return {
        "total_runs": len(results),
        "models_evaluated": len(leaderboard),
        "leaderboard": leaderboard,
    }


def save_results_json(results: list[TaskEvalResult], out_path: Path) -> Path:
    """Persist raw evaluation results and aggregated taxonomy to a JSON file."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "summary": aggregate_results(results),
        "runs": [r.model_dump(mode="json") for r in results],
    }
    out_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return out_path
