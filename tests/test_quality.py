import ast
from pathlib import Path

from scripts.coverage_gate import verify


def test_recognition_has_no_infrastructure_dependencies():
    root = Path(__file__).resolve().parents[1] / "backend" / "recognition"
    for path in root.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                if node.level:
                    assert node.level == 1, path
                    continue
                modules = [node.module or ""]
            else:
                continue
            for module in modules:
                assert module.split(".")[0] not in {
                    "fastapi",
                    "starlette",
                    "sqlite3",
                    "httpx",
                    "paho",
                    "aioesphomeapi",
                    "firmware",
                }, (path, module)
                assert module != "backend" and not module.startswith("backend.app"), (path, module)


def test_coverage_gate_rejects_missing_scope_and_unrounded_regression():
    data = {
        "summary": {
            "num_statements": 10000,
            "covered_lines": 9199,
            "num_branches": 100,
            "covered_branches": 82,
        },
        "functions": {"f": {"summary": {"num_statements": 1, "covered_lines": 1}}},
    }
    failures = verify({"files": {"backend/app/a.py": data}})
    assert failures == [
        "backend + firmware lines",
        "backend/recognition/ lines",
        "backend/recognition/ functions",
        "backend/recognition/ branches",
        "backend/simulator/ lines",
        "backend/simulator/ functions",
        "backend/simulator/ branches",
    ]
