"""Require a documented review for image packages without a declared SPDX license."""

import argparse
import json
import re
from pathlib import Path

# Keep these exact versions in sync with THIRD_PARTY_NOTICES.md.
REVIEWED = {
    "Simple Launcher": "1.1.0.14",
    "colorama": "0.4.6",
    "ffmpeg": "9.0.2",
    "freetype-py": "2.5.1",
    "jinja2": "3.1.6",
    "libcrypt-dev": "1:4.4.33-2",
    "libcrypt1": "1:4.4.33-2",
    "markdown-it-py": "4.4.0",
    "mdurl": "0.1.2",
    "python": "3.13.18",
    "resvg-py": "0.5.0",
    "unzip": "6.0-28+deb12u1",
}


def check(inventory: dict) -> None:
    roots = {
        link["relatedSpdxElement"]
        for link in inventory["relationships"]
        if link["spdxElementId"] == inventory["SPDXID"] and link["relationshipType"] == "DESCRIBES"
    }
    if len(roots) != 1 or len(inventory["packages"]) < 2:
        raise ValueError("Expected an SPDX image inventory with component packages")
    pending = []
    for package in inventory["packages"]:
        if package["SPDXID"] in roots or package.get("licenseDeclared") not in {
            None,
            "",
            "NONE",
            "NOASSERTION",
        }:
            continue
        name = package["name"]
        version = package.get("versionInfo", "")
        if name == "Simple Launcher" and not re.fullmatch(
            r"acquired package info from the following paths: /(?:opt/compiler|usr/local)"
            r"/lib/python3\.13/site-packages/pip/_vendor/distlib/[tw](?:32|64|64-arm)\.exe",
            package.get("sourceInfo", ""),
        ):
            pending.append(package.get("sourceInfo", name))
        elif REVIEWED.get(name) != version:
            pending.append(f"{name} {version}")
    if pending:
        raise ValueError("Review license evidence before publishing: " + ", ".join(sorted(pending)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inventory", type=Path)
    check(json.loads(parser.parse_args().inventory.read_text()))
