"""Gate 2: Live runtime behavioral and negative security test execution."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from cloudstate_bench.models import GateId, GateResult, TaskSpec
from cloudstate_bench.sandbox.base import AwsSandbox
from cloudstate_bench.sandbox.terraform_wire import TerraformRunner


def parse_junit_report(xml_path: Path) -> dict[str, Any]:
    """Parse pytest JUnit XML output into deterministic counts and failure details."""
    if not xml_path.is_file():
        return {
            "total": 0,
            "passed": 0,
            "failures": 0,
            "errors": 0,
            "skipped": 0,
            "failed_cases": [],
        }

    tree = ET.parse(xml_path)
    root = tree.getroot()
    suites = [root] if root.tag == "testsuite" else list(root.findall(".//testsuite"))

    total = 0
    failures = 0
    errors = 0
    skipped = 0
    failed_cases: list[str] = []

    for suite in suites:
        total += int(suite.attrib.get("tests", 0))
        failures += int(suite.attrib.get("failures", 0))
        errors += int(suite.attrib.get("errors", 0))
        skipped += int(suite.attrib.get("skipped", 0))

        for case in suite.findall("testcase"):
            cname = case.attrib.get("classname", "")
            tname = case.attrib.get("name", "")
            label = f"{cname}::{tname}" if cname else tname
            for tag in ("failure", "error"):
                node = case.find(tag)
                if node is not None:
                    msg = (node.attrib.get("message") or node.text or tag).strip()
                    failed_cases.append(f"{label}: {msg.splitlines()[0]}")
            if case.find("skipped") is not None:
                failed_cases.append(f"{label}: test was skipped (forbidden)")

    passed = max(0, total - failures - errors - skipped)
    return {
        "total": total,
        "passed": passed,
        "failures": failures,
        "errors": errors,
        "skipped": skipped,
        "failed_cases": failed_cases,
    }


def _collect_tf_outputs(runner: TerraformRunner | None) -> dict[str, Any]:
    if runner is None:
        return {}
    try:
        return runner.output_json()
    except RuntimeError:
        return {}


def evaluate_gate2(
    task_dir: Path,
    sandbox: AwsSandbox,
    spec: TaskSpec,
    runner: TerraformRunner | None = None,
    apply_first: bool = False,
) -> GateResult:
    """Execute the task's `tests/` runtime suite against the live AWS sandbox."""
    resolved_task_dir = task_dir.resolve()
    tests_dir = resolved_task_dir / "tests"
    if not tests_dir.is_dir():
        return GateResult(
            gate_id=GateId.RUNTIME_BEHAVIOR,
            passed=False,
            reason=f"Missing runtime tests directory: {tests_dir}",
            violations=[f"Directory not found: {tests_dir}"],
        )

    test_files = list(tests_dir.glob("test_*.py")) + list(tests_dir.glob("*_test.py"))
    if not test_files:
        return GateResult(
            gate_id=GateId.RUNTIME_BEHAVIOR,
            passed=False,
            reason=f"No pytest files found in {tests_dir}",
            violations=[f"No test_*.py files in {tests_dir}"],
        )

    if apply_first and runner is not None:
        try:
            runner.apply()
        except RuntimeError as exc:
            return GateResult(
                gate_id=GateId.RUNTIME_BEHAVIOR,
                passed=False,
                reason="Failed to apply Terraform configuration prior to runtime tests.",
                violations=[str(exc)],
            )

    outputs = _collect_tf_outputs(runner)

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        tmp_dir = Path(tmp)
        junit_path = tmp_dir / "junit.xml"
        outputs_path = tmp_dir / "tf_outputs.json"
        outputs_path.write_text(json.dumps(outputs), encoding="utf-8")

        env = os.environ.copy()
        env.update(sandbox.aws_env())
        env["CLOUDSTATE_ENDPOINT_URL"] = sandbox.endpoint_url
        env["CLOUDSTATE_REGION"] = sandbox.config.region
        env["CLOUDSTATE_TF_OUTPUTS_FILE"] = str(outputs_path)
        if runner is not None:
            env["CLOUDSTATE_WORKDIR"] = str(runner.workdir.resolve())

        src_root = str(Path(__file__).resolve().parents[2])
        existing_py = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = f"{src_root}{os.pathsep}{existing_py}" if existing_py else src_root

        cmd = [
            sys.executable,
            "-m",
            "pytest",
            str(tests_dir),
            f"--junitxml={junit_path}",
            "-v",
            "--tb=short",
            "-o",
            "testpaths=.",
            "-o",
            f"cache_dir={tmp_dir / 'pytest_cache'}",
        ]

        try:
            proc = subprocess.run(
                cmd,
                cwd=str(resolved_task_dir),
                env=env,
                capture_output=True,
                text=True,
                timeout=float(spec.timeout_seconds),
                check=False,
            )
        except subprocess.TimeoutExpired:
            return GateResult(
                gate_id=GateId.RUNTIME_BEHAVIOR,
                passed=False,
                reason=f"Runtime test suite timed out after {spec.timeout_seconds}s.",
                violations=[f"Timeout after {spec.timeout_seconds}s running {tests_dir}"],
            )

        summary = parse_junit_report(junit_path)
        violations = list(summary["failed_cases"])

        if summary["total"] == 0:
            violations.append("Zero runtime tests were executed.")
        if summary["skipped"] > 0:
            violations.append(f"{summary['skipped']} runtime test(s) were skipped.")
        if proc.returncode != 0 and not violations:
            tail = (proc.stderr or proc.stdout).strip().splitlines()[-5:]
            violations.append(" | ".join(tail) or f"pytest exited with {proc.returncode}")

        passed = (
            proc.returncode == 0
            and summary["total"] > 0
            and summary["failures"] == 0
            and summary["errors"] == 0
            and summary["skipped"] == 0
        )

        reason = (
            f"All {summary['passed']}/{summary['total']} runtime tests passed."
            if passed
            else f"Gate 2 failed: {summary['passed']}/{summary['total']} passed "
            f"(failures={summary['failures']}, errors={summary['errors']}, skipped={summary['skipped']})."
        )

        return GateResult(
            gate_id=GateId.RUNTIME_BEHAVIOR,
            passed=passed,
            reason=reason,
            violations=violations,
            details={
                "summary": summary,
                "returncode": proc.returncode,
                "stdout": proc.stdout,
                "stderr": proc.stderr,
            },
        )
