"""Run the aggregate chunk review checks from the repository root."""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
checks = [
    [sys.executable, "-m", "ruff", "check", "backend", "firmware", "scripts", "tests"],
    [sys.executable, "-m", "ruff", "format", "--check", "backend", "firmware", "scripts", "tests"],
    [sys.executable, "scripts/check_catalog_usage.py"],
    [sys.executable, "-m", "mypy", "--strict", "backend/recognition", "backend/simulator"],
    [
        sys.executable,
        "-m",
        "mypy",
        "--strict",
        "--follow-imports=silent",
        "backend/app/analyses.py",
        "backend/app/build_progress.py",
        "backend/app/recovery.py",
        "backend/app/virtual_cameras.py",
    ],
    ["npm", "--prefix", "frontend", "run", "test:unit"],
    [
        sys.executable,
        "-m",
        "coverage",
        "run",
        "--branch",
        "--source=backend,firmware",
        "-m",
        "pytest",
        "-q",
    ],
    [sys.executable, "-m", "coverage", "json", "-o", ".coverage.json"],
    [sys.executable, "scripts/coverage_gate.py"],
    ["npm", "--prefix", "frontend", "run", "format:check"],
    ["npm", "--prefix", "frontend", "run", "build"],
]
for command in checks:
    print("Running:", " ".join(command), flush=True)
    subprocess.run(command, cwd=ROOT, check=True)
