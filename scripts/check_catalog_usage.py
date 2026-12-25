"""Flag translation keys with no source in the app, server or camera firmware."""

import ast
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def server_messages() -> set[str]:
    messages = set()
    for folder in ("backend", "firmware"):
        for path in (ROOT / folder).rglob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and isinstance(node.value, str):
                    messages.add(node.value)
                    # Firmware update results can also be written directly in SQL.
                    messages.update(re.findall(r"\bresult\s*=\s*'([^']+)'", node.value))
                # The API builds a not-found message from the table's display name.
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Name)
                    and node.func.id == "item"
                    and len(node.args) == 3
                    and isinstance(node.args[2], ast.Constant)
                ):
                    messages.add(f"{node.args[2].value} was not found.")
    # OTA failures include the interrupted operation's state in their message.
    for state in ("checking", "uploading", "reconnecting"):
        messages.add(f"Update stopped during {state}. Check the camera before retrying.")
    return messages


def unused_messages() -> list[str]:
    frontend = json.loads(
        subprocess.check_output(["node", "frontend/scripts/catalog-sources.mjs"], cwd=ROOT)
    )
    if not frontend["catalog"] or not frontend["messages"]:
        raise RuntimeError("Could not read the app entry point and translation catalogs")
    return sorted(set(frontend["catalog"]) - set(frontend["messages"]) - server_messages())


if __name__ == "__main__":
    unused = unused_messages()
    if unused:
        print("Translation keys without a runtime source:")
        print("\n".join(unused))
        raise SystemExit(1)
