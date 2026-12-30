"""Check separate line, function and branch floors from a fresh coverage.py report."""

import json
from pathlib import Path

FLOORS = {
    "": (92, 97, 82),
    "backend/recognition/": (97, 98, 93),
    "backend/simulator/": (97, 98, 93),
}


def verify(report: dict) -> list[str]:
    failures = []
    for prefix, floors in FLOORS.items():
        files = [v for k, v in report["files"].items() if k.startswith(prefix)]
        functions = [
            f["summary"]
            for data in files
            for name, f in data["functions"].items()
            if name and f["summary"]["num_statements"]
        ]

        def total(key: str) -> int:
            return sum(f["summary"][key] for f in files)

        counts = {
            "lines": (total("covered_lines"), total("num_statements")),
            "functions": (sum(f["covered_lines"] > 0 for f in functions), len(functions)),
            "branches": (total("covered_branches"), total("num_branches")),
        }
        for (metric, (covered, count)), floor in zip(counts.items(), floors, strict=True):
            label = f"{prefix or 'backend + firmware'} {metric}"
            print(
                f"{label}: {covered}/{count} ({100 * covered / max(1, count):.2f}%, floor {floor}%)"
            )
            if not count or covered * 100 < count * floor:
                failures.append(label)
    return failures


if __name__ == "__main__":
    failed = verify(json.loads(Path(".coverage.json").read_text()))
    if failed:
        raise SystemExit("Coverage below minimum: " + ", ".join(failed))
