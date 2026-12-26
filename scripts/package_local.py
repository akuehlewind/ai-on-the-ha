"""Build a reproducible Home Assistant local add-on source archive."""

from __future__ import annotations

import argparse
import gzip
import io
import re
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SLUG = "ai_on_the_ha_local"
VERSION_RE = re.compile(
    r"(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)(?:-(?:alpha|beta)\.\d+)?\Z"
)
FRONTEND_SOURCE_SUFFIXES = {".ts", ".tsx", ".css", ".jpg", ".png", ".svg"}
FRONTEND_FILES = (
    "public/licenses/espressif-stubs-v1.3.0.tar.gz",
    "public/licenses/flasher-sha256.json",
    "index.html",
    "package.json",
    "package-lock.json",
    "tsconfig.json",
    "tsconfig.app.json",
    "vite.config.ts",
    "openapi.json",
)


def _files(root: Path, folder: str, *, recursive: bool = True) -> list[tuple[str, Path]]:
    directory = root / folder
    candidates = (
        directory.rglob("*") if recursive else (directory / name for name in FRONTEND_FILES)
    )
    result = []
    for path in candidates:
        if not path.is_file() or path.is_symlink():
            continue
        relative = path.relative_to(root)
        if any(
            part.startswith(".") or part in {"__pycache__", "node_modules", "dist", "test-results"}
            for part in relative.parts
        ):
            continue
        if (
            folder in {"backend", "firmware"}
            and path.suffix != ".py"
            and path.name not in {"capture_cache.h", "sdk-ccache"}
        ):
            continue
        locale_catalog = relative.parent == Path("frontend/src/locales") and path.suffix == ".json"
        if (
            folder == "frontend/src"
            and path.suffix not in FRONTEND_SOURCE_SUFFIXES
            and not locale_catalog
        ):
            continue
        result.append((relative.as_posix(), path))
    return sorted(result)


def _metadata(version: str, root: Path, serial_device: str | None) -> dict[str, bytes]:
    template = (root / "addon/config.yaml.template").read_text(encoding="utf-8")
    config = re.sub(r'(?m)^name: "([^"]+)"$', r'name: "\1 (Local)"', template)
    config = config.replace("slug: ai_on_the_ha", f"slug: {SLUG}").replace("{{ version }}", version)
    config = re.sub(r"(?m)^url:.*\n|^image:.*\n", "", config)
    if serial_device:
        if not re.fullmatch(r"/dev/tty(?:USB|ACM)[0-9]{1,3}", serial_device):
            raise ValueError("Choose one USB serial port such as /dev/ttyUSB0.")
        config += f'  METER_SERIAL_DEVICE: "{serial_device}"\ndevices:\n  - "{serial_device}"\n'
    if "{{" in config or "}}" in config:
        raise ValueError("unexpanded config placeholder")
    changelog = (
        (root / "addon/CHANGELOG.md.template")
        .read_text(encoding="utf-8")
        .replace("{{ version }}", version)
    )
    if "{{" in changelog or "}}" in changelog:
        raise ValueError("unexpanded changelog placeholder")
    return {
        "config.yaml": config.encode(),
        "README.md": (root / "addon/README.md").read_bytes(),
        "logo.png": (root / "addon/icon.png").read_bytes(),
        "DOCS.md": (root / "addon/DOCS.md").read_bytes(),
        "CHANGELOG.md": changelog.encode(),
        "icon.png": (root / "addon/icon.png").read_bytes(),
    }


def package(output: Path, root: Path = ROOT, *, serial_device: str | None = None) -> None:
    root = root.resolve()
    version = (root / "VERSION").read_text(encoding="utf-8").strip()
    if not VERSION_RE.fullmatch(version):
        raise ValueError("VERSION must be a supported semver release")
    members: dict[str, bytes] = {}
    for name in (
        "Dockerfile",
        "requirements.txt",
        "VERSION",
        "LICENSE",
        "THIRD_PARTY_NOTICES.md",
        "scripts/server.py",
        "scripts/check_firmware.py",
    ):
        path = root / name
        if not path.is_file() or path.is_symlink():
            raise ValueError(f"required packaging input is missing or unsafe: {name}")
        members[name] = path.read_bytes()
    for folder in ("backend", "firmware"):
        members.update({name: path.read_bytes() for name, path in _files(root, folder)})
    members.update(
        {name: path.read_bytes() for name, path in _files(root, "frontend", recursive=False)}
    )
    members.update({name: path.read_bytes() for name, path in _files(root, "frontend/src")})
    members.update(_metadata(version, root, serial_device))

    output = output.expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    with (
        output.open("wb") as raw,
        gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as compressed,
    ):
        with tarfile.open(fileobj=compressed, mode="w", format=tarfile.PAX_FORMAT) as archive:
            for name, data in sorted(members.items()):
                info = tarfile.TarInfo(f"{SLUG}/{name}")
                info.size = len(data)
                info.mode = 0o755 if name == "scripts/server.py" else 0o644
                info.mtime = 0
                info.uid = info.gid = 0
                info.uname = info.gname = ""
                archive.addfile(info, io.BytesIO(data))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="destination .tar.gz path")
    parser.add_argument(
        "--serial-device", help="Optional dedicated USB serial device on the HA host"
    )
    args = parser.parse_args(argv)
    try:
        package(args.output, serial_device=args.serial_device)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
