"""Architecture boundary tests: guarantee strict isolation of agent from benchmark ground truth."""

from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AGENT_SRC = ROOT / "src" / "api_qa_agent"

FORBIDDEN_IMPORTS = {"benchmark_api", "evaluator", "fault_config", "ground_truth"}
FORBIDDEN_PATTERNS = [
    re.compile(r"\bDEF-(0[1-9]|1[0-5])\b"),
    re.compile(r"\bdef0[1-9]_"),
    re.compile(r"\bdef1[0-5]_"),
    re.compile(r"swiftroute\.test", re.IGNORECASE),
]


def test_agent_never_imports_benchmark_or_evaluator() -> None:
    violations: list[str] = []
    for py_file in AGENT_SRC.rglob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    if top in FORBIDDEN_IMPORTS or any(f in alias.name for f in FORBIDDEN_IMPORTS):
                        violations.append(f"{py_file.relative_to(ROOT)}: import {alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                top = node.module.split(".")[0]
                if top in FORBIDDEN_IMPORTS or any(f in node.module for f in FORBIDDEN_IMPORTS):
                    violations.append(f"{py_file.relative_to(ROOT)}: from {node.module} import ...")
    assert not violations, f"Architecture isolation violated:\n" + "\n".join(violations)


def test_agent_contains_no_ground_truth_identifiers() -> None:
    violations: list[str] = []
    for py_file in AGENT_SRC.rglob("*.py"):
        text = py_file.read_text(encoding="utf-8")
        for pat in FORBIDDEN_PATTERNS:
            if pat.search(text):
                violations.append(f"{py_file.relative_to(ROOT)} matched forbidden pattern {pat.pattern}")
    assert not violations, "Agent must remain blind to benchmark ground truth:\n" + "\n".join(violations)
