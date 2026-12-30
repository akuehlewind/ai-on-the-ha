"""Prepare reviewable Home Assistant add-on repository metadata locally."""

from __future__ import annotations

import argparse
import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSION_RE = re.compile(
    r"(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)(?:-(?:alpha|beta)\.\d+)?\Z"
)
REPOSITORY_RE = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+\Z")


def prepare(
    repository: str,
    output: Path,
    version: str | None = None,
    previous_changelog: Path | None = None,
) -> None:
    if not REPOSITORY_RE.fullmatch(repository) or repository.startswith(".") or ".." in repository:
        raise ValueError("repository must be a GitHub owner/name pair")
    current_version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    if not VERSION_RE.fullmatch(current_version):
        raise ValueError("VERSION must be a supported semver release")
    if version is not None and version != current_version:
        raise ValueError("requested version must match VERSION exactly")
    version = current_version
    owner = repository.split("/", 1)[0].lower()
    slug = "ai_on_the_ha"
    template = (ROOT / "addon" / "config.yaml.template").read_text(encoding="utf-8")
    config = (
        template.replace("{{ version }}", version)
        .replace("{{ repository }}", repository)
        .replace("{{ owner }}", owner)
    )
    if "{{" in config or "}}" in config:
        raise ValueError("unexpanded template placeholder")

    output.mkdir(parents=True, exist_ok=True)
    (output / "repository.yaml").write_text(
        f"name: AI on the HA add-ons\nurl: https://github.com/{repository}\nmaintainer: {owner}\n",
        encoding="utf-8",
    )
    addon_dir = output / slug
    addon_dir.mkdir(parents=True, exist_ok=True)
    (addon_dir / "config.yaml").write_text(config, encoding="utf-8")
    changelog = (ROOT / "addon" / "CHANGELOG.md.template").read_text(encoding="utf-8")
    changelog = changelog.replace("{{ version }}", version)
    heading = re.search(r"(?m)^## (.+)$", changelog)
    if heading is None or heading.group(1) != version:
        raise ValueError("changelog heading must match VERSION")
    changelog_path = addon_dir / "CHANGELOG.md"
    prior_path = previous_changelog or changelog_path
    if prior_path.exists():
        previous = prior_path.read_text(encoding="utf-8")
        previous_entries = re.sub(r"(?ms)^# Changelog\s*", "", previous).strip()
        if previous_entries:
            previous_entries = re.sub(
                rf"(?ms)^## {re.escape(version)}[ \t]*$.*?(?=^## |\Z)", "", previous_entries
            ).strip()
            if previous_entries:
                changelog = f"{changelog.rstrip()}\n\n{previous_entries}\n"
    changelog_path.write_text(changelog, encoding="utf-8")
    for filename in ("README.md", "DOCS.md", "icon.png"):
        shutil.copyfile(ROOT / "addon" / filename, addon_dir / filename)
    shutil.copyfile(ROOT / "addon" / "icon.png", addon_dir / "logo.png")
    readme = f"""# AI on the HA add-on repository

Candidate version: `{version}`. This metadata was generated for review and has
not been published or made available to Home Assistant. Commit `repository.yaml`
and `{slug}/config.yaml` to the default branch of `https://github.com/{repository}`
only after reviewing the release artifact. Home Assistant reads add-on versions
from repository metadata; a GitHub Release/tag alone does not make updates
discoverable.

Open the app through Home Assistant to use your existing session.
"""
    readme_path = output / "README.md"
    if not readme_path.exists():
        readme_path.write_text(readme, encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", required=True, help="GitHub owner/name")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--version", help="candidate version; defaults to VERSION")
    parser.add_argument(
        "--previous-changelog",
        type=Path,
        help="existing add-on changelog whose older entries should be retained",
    )
    args = parser.parse_args(argv)
    try:
        prepare(args.repository, args.output, args.version, args.previous_changelog)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
