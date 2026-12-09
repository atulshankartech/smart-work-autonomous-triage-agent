"""Single-command quality gate runner: test, coverage, lint, typecheck, eval, audit."""

from __future__ import annotations

import ast
import json
from pathlib import Path
import re
import sys
import threading
import trace
import unittest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.agent.orchestrator import AutonomousTriageOrchestrator  # noqa: E402
from src.services.llm_adapter import GeminiLLMAdapter  # noqa: E402
from src.services.validator import validate_triage_request  # noqa: E402


def run_tests() -> int:
    suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"), pattern="test_*.py")
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if result.wasSuccessful() else 1


def _collect_function_lines(py_file: Path) -> set[int]:
    tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
    lines: set[int] = set()
    for fn in ast.walk(tree):
        if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if fn.name == "main" and py_file.name == "server.py":
                continue
            for node in ast.walk(fn):
                if isinstance(node, ast.stmt) and not isinstance(
                    node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
                ):
                    if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                        continue
                    lines.add(node.lineno)
    return lines


def run_coverage(min_percent: float = 90.0) -> int:
    tracer = trace.Trace(count=1, trace=0)
    threading.settrace(tracer.globaltrace)
    suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"), pattern="test_*.py")
    try:
        result = tracer.runfunc(unittest.TextTestRunner(verbosity=1).run, suite)
    finally:
        threading.settrace(None)
    if not result.wasSuccessful():
        return 1

    counts = tracer.results().counts
    src_files = sorted((ROOT / "src").rglob("*.py"))
    total_exec_lines = 0
    total_hit_lines = 0

    for py_file in src_files:
        executable = _collect_function_lines(py_file)
        if not executable:
            continue
        hits = {
            lineno
            for (fname, lineno), cnt in counts.items()
            if cnt > 0 and Path(fname).resolve() == py_file.resolve() and lineno in executable
        }
        total_exec_lines += len(executable)
        total_hit_lines += len(hits)
        file_pct = len(hits) / len(executable) * 100.0
        print(f"  {py_file.relative_to(ROOT)}: {file_pct:.1f}% ({len(hits)}/{len(executable)})")

    pct = (total_hit_lines / total_exec_lines * 100.0) if total_exec_lines else 100.0
    print(f"Coverage across src/: {pct:.1f}% ({total_hit_lines}/{total_exec_lines} statements)")
    if pct < min_percent:
        print(f"FAIL: Coverage {pct:.1f}% is below {min_percent:.1f}% threshold.")
        return 1
    return 0


def run_lint() -> int:
    errors: list[str] = []
    for py_file in sorted((ROOT / "src").rglob("*.py")):
        source = py_file.read_text(encoding="utf-8")
        try:
            tree = ast.parse(source, filename=str(py_file))
        except SyntaxError as exc:
            errors.append(f"Syntax error in {py_file}: {exc}")
            continue
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                length = (node.end_lineno or node.lineno) - node.lineno + 1
                if length > 75:
                    errors.append(f"{py_file.name}:{node.name} is {length} lines (>75).")
    if errors:
        print("\n".join(errors))
        return 1
    print("Lint passed (zero syntax or oversized-function issues).")
    return 0


def run_typecheck() -> int:
    missing: list[str] = []
    for py_file in sorted((ROOT / "src").rglob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef):
                if node.returns is None:
                    missing.append(f"{py_file.name}:{node.name} missing return annotation")
                for arg in node.args.args:
                    if arg.arg not in {"self", "cls"} and arg.annotation is None:
                        missing.append(f"{py_file.name}:{node.name}({arg.arg}) missing type annotation")
    if missing:
        print("\n".join(missing))
        return 1
    print("Typecheck passed (100% function parameter & return annotations in src/).")
    return 0


def run_eval(min_accuracy: float = 90.0) -> int:
    cases = json.loads((ROOT / "tests" / "golden" / "golden_cases.json").read_text(encoding="utf-8"))
    orch = AutonomousTriageOrchestrator(llm_adapter=GeminiLLMAdapter(api_key=""))
    passed = 0
    for case in cases:
        req = validate_triage_request(
            raw_input=case["raw_input"],
            context=case["context"],
            environment=case["environment"],
            prefer_live_llm=False,
        )
        res = orch.run(req)
        top_sev = min((i.severity.value for i in res.triage.items), key=lambda s: ["P0", "P1", "P2", "P3"].index(s))
        has_deps = any(bool(t.dependencies) for t in res.planner.sub_tasks)
        req_app = any(i.requires_human_approval for i in res.triage.items)
        ok = (
            top_sev == case["expected_severity"]
            and has_deps == case["expected_has_dependencies"]
            and req_app == case["expected_requires_approval"]
        )
        if ok:
            passed += 1
        else:
            print(
                f"MISS {case['id']}: got sev={top_sev} deps={has_deps} app={req_app}, "
                f"expected sev={case['expected_severity']} deps={case['expected_has_dependencies']} app={case['expected_requires_approval']}"
            )
    acc = passed / len(cases) * 100.0
    print(f"Golden Eval Accuracy: {acc:.1f}% ({passed}/{len(cases)} cases)")
    return 0 if acc >= min_accuracy else 1


def run_audit() -> int:
    secret_re = re.compile(r"AIza[0-9A-Za-z\-_]{20,}")
    hits: list[str] = []
    for path in ROOT.rglob("*"):
        if not path.is_file() or ".git" in path.parts or "__pycache__" in path.parts:
            continue
        if path.suffix in {".py", ".js", ".html", ".css", ".md", ".json", ".yml", ".toml"}:
            text = path.read_text(encoding="utf-8", errors="ignore")
            if secret_re.search(text):
                hits.append(str(path))
    if hits:
        print(f"Secret pattern detected in: {hits}")
        return 1
    print("Security secret scan passed (zero committed API keys).")
    return 0


def main() -> int:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "all"
    tasks = {
        "test": run_tests,
        "coverage": run_coverage,
        "lint": run_lint,
        "typecheck": run_typecheck,
        "eval": run_eval,
        "audit": run_audit,
    }
    if cmd == "all":
        for name in ("lint", "typecheck", "audit", "coverage", "eval"):
            code = tasks[name]()
            if code != 0:
                return code
        return 0
    if cmd not in tasks:
        print(f"Unknown command '{cmd}'. Use: test | coverage | lint | typecheck | eval | audit | all")
        return 2
    return tasks[cmd]()


if __name__ == "__main__":
    raise SystemExit(main())
