"""Zero-cost task validation pipeline proving workspace=FAIL and solution=PASS."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from cloudstate_bench.eval_harness import prepare_task_workspace
from cloudstate_bench.models import TaskEvalResult, discover_tasks, load_task_spec
from cloudstate_bench.sandbox import AwsSandbox, SandboxBackend, SandboxConfig, create_sandbox
from cloudstate_bench.scorer import score_task


@dataclass(frozen=True)
class TaskValidationReport:
    """Validation outcome for a single benchmark task."""

    task_id: str
    valid: bool
    baseline_result: TaskEvalResult | None = None
    solution_result: TaskEvalResult | None = None
    error: str | None = None


def _overlay_solution(solution_dir: Path, workdir: Path, sandbox: AwsSandbox) -> None:
    """Overlay `solution/` files onto `workdir` and run optional `solve.py`."""
    for item in solution_dir.iterdir():
        if item.name == "solve.py":
            continue
        dest = workdir / item.name
        if item.is_dir():
            shutil.copytree(item, dest, dirs_exist_ok=True)
        else:
            shutil.copy2(item, dest)

    solve_py = (solution_dir / "solve.py").resolve()
    if solve_py.is_file():
        env = os.environ.copy()
        env.update(sandbox.aws_env())
        env["CLOUDSTATE_ENDPOINT_URL"] = sandbox.endpoint_url
        env["CLOUDSTATE_WORKDIR"] = str(workdir)
        proc = subprocess.run(
            [sys.executable, str(solve_py)],
            cwd=str(workdir),
            env=env,
            capture_output=True,
            text=True,
            timeout=180.0,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"solution/solve.py failed ({proc.returncode}):\n{proc.stdout}\n{proc.stderr}"
            )


def validate_single_task(
    task_dir: Path,
    backend: SandboxBackend = SandboxBackend.MOTO,
) -> TaskValidationReport:
    """Verify at $0 API cost that `workspace/` FAILS and `solution/` PASSES all 4 gates."""
    try:
        spec = load_task_spec(task_dir)
    except Exception as exc:
        return TaskValidationReport(task_id=task_dir.name, valid=False, error=str(exc))

    solution_dir = task_dir / "solution"
    if not solution_dir.is_dir():
        return TaskValidationReport(
            task_id=spec.id,
            valid=False,
            error=f"Missing reference solution directory: {solution_dir}",
        )

    try:
        # 1. Baseline check: unfixed workspace MUST fail at least one gate
        with (
            tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp_base,
            create_sandbox(SandboxConfig(backend=backend, region=spec.aws_region)) as sb_base,
        ):
            base_dir = Path(tmp_base) / "workspace"
            baseline_state = prepare_task_workspace(task_dir, base_dir, sb_base)
            baseline_res = score_task(
                task_dir=task_dir,
                workdir=base_dir,
                sandbox=sb_base,
                model_name="baseline-workspace",
                baseline_state=baseline_state,
                apply_first=False,
            )

        if baseline_res.passed:
            return TaskValidationReport(
                task_id=spec.id,
                valid=False,
                baseline_result=baseline_res,
                error="Invalid task: unfixed `workspace/` already passed all 4 gates.",
            )

        # 2. Solution check: reference solution MUST pass all 4 gates
        with (
            tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp_sol,
            create_sandbox(SandboxConfig(backend=backend, region=spec.aws_region)) as sb_sol,
        ):
            sol_dir = Path(tmp_sol) / "workspace"
            sol_baseline_state = prepare_task_workspace(task_dir, sol_dir, sb_sol)
            _overlay_solution(solution_dir, sol_dir, sb_sol)
            solution_res = score_task(
                task_dir=task_dir,
                workdir=sol_dir,
                sandbox=sb_sol,
                model_name="reference-solution",
                baseline_state=sol_baseline_state,
                apply_first=True,
            )

        if not solution_res.passed:
            return TaskValidationReport(
                task_id=spec.id,
                valid=False,
                baseline_result=baseline_res,
                solution_result=solution_res,
                error=(
                    f"Reference `solution/` failed Gate {solution_res.primary_failure_gate}."
                ),
            )

        return TaskValidationReport(
            task_id=spec.id,
            valid=True,
            baseline_result=baseline_res,
            solution_result=solution_res,
        )
    except Exception as exc:
        return TaskValidationReport(task_id=spec.id, valid=False, error=str(exc))


def validate_all_tasks(
    tasks_dir: Path,
    backend: SandboxBackend = SandboxBackend.MOTO,
    task_id: str | None = None,
) -> list[TaskValidationReport]:
    """Validate all discovered tasks in `tasks_dir`."""
    tasks = discover_tasks(tasks_dir)
    if task_id is not None:
        tasks = [(p, s) for p, s in tasks if s.id == task_id]
    return [validate_single_task(t_dir, backend=backend) for t_dir, _ in tasks]
