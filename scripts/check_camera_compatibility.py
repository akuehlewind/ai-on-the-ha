"""Run this app version against every released camera firmware version.

Builds each recorded firmware as a program for this computer. Only the camera sensor, lamp and
chip are replaced. The camera's actions, photo cache, encrypted connection and wireless update
are the released code. Needs Linux or macOS with a C++ compiler and internet access.
"""

import argparse
import base64
import json
import os
import secrets
import shutil
import subprocess
import sys
import venv
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.released_firmware import RELEASED_FIRMWARE, write_sources  # noqa: E402

SIMULATION = ROOT / "tests" / "simulated_camera"
# Stands for the next firmware, so that every released version can be updated to it.
NEXT_VERSION = "9999.0.0"
OTA = "ota:\n  - platform: esphome\n"


def check_records() -> None:
    """Reject changed or missing records of firmware that was part of an app release."""

    def git(*args: str) -> str:
        return subprocess.check_output(["git", *args], cwd=ROOT, text=True)

    folder = RELEASED_FIRMWARE.relative_to(ROOT).as_posix()
    for tag in git("tag", "--list", "v*").split():
        for entry in git("ls-tree", "-r", tag, "--", folder).splitlines():
            details, name = entry.split("\t")
            path = ROOT / name
            if not path.is_file() or git("hash-object", name).strip() != details.split()[2]:
                raise SystemExit(f"{name} was released with {tag} and must not change")


def esphome(version: str, work: Path) -> Path:
    """Install the compiler version that a firmware was released with."""
    folder = work / f"esphome-{version}"
    program = folder / "bin" / "esphome"
    if not program.exists():
        venv.create(folder, with_pip=True, clear=True)
        subprocess.run(
            [folder / "bin" / "pip", "install", "--quiet", f"esphome=={version}"], check=True
        )
    return program


def build(source: Path, board: str, key: str, target: Path, program: Path) -> None:
    shutil.rmtree(target, ignore_errors=True)
    shutil.copytree(SIMULATION, target)
    shutil.copy(source / "capture_cache.h", target)
    firmware = (source / f"{board}.yaml").read_text()
    if firmware.count(OTA) != 1:
        raise ValueError("Adapt the simulated camera to the changed update configuration")
    # Computers use a different default port than cameras.
    (target / "firmware.yaml").write_text(firmware.replace(OTA, OTA + "    port: 3232\n"))
    values = {
        "api_encryption_key": key,
        "wifi_ssid": "simulated",
        "wifi_password": secrets.token_hex(8),
        "fallback_password": secrets.token_hex(8),
        "simulated_headers": f"-I{target / 'include'}",
    }
    (target / "secrets.yaml").write_text(json.dumps(values))
    result = subprocess.run(
        [program, "compile", "simulated.yaml"], cwd=target, capture_output=True, text=True
    )
    if result.returncode:
        raise SystemExit(f"{target.name} did not build:\n{result.stdout}\n{result.stderr}")
    (binary,) = target.glob(".esphome/build/*/.pioenvs/*/program")
    shutil.copy(binary, target / "camera")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, default=ROOT / ".data" / "camera-compatibility")
    work = parser.parse_args().work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    check_records()
    write_sources(work / "next-source", NEXT_VERSION)
    sources = {path.name: path for path in RELEASED_FIRMWARE.iterdir() if path.is_dir()}
    sources[NEXT_VERSION] = work / "next-source"
    compilers = {}
    for name, source in sources.items():
        compilers[name] = esphome((source / "esphome-version.txt").read_text().strip(), work)
    key = base64.b64encode(secrets.token_bytes(32)).decode()
    cameras = work / "cameras"
    shutil.rmtree(cameras, ignore_errors=True)
    with ThreadPoolExecutor(2) as pool:
        builds = []
        for name, source in sources.items():
            for config in source.glob("*.yaml"):
                board = config.stem
                target = cameras / name / board
                builds.append(pool.submit(build, source, board, key, target, compilers[name]))
        for finished in builds:
            finished.result()
    (cameras / "key").write_text(key)
    env = {
        **os.environ,
        "SIMULATED_CAMERAS": str(cameras),
        "ESPHOME": str(compilers[NEXT_VERSION]),
    }
    test = ["-m", "pytest", "-q", "-rs", "tests/test_camera_compatibility.py"]
    raise SystemExit(subprocess.run([sys.executable, *test], cwd=ROOT, env=env).returncode)


if __name__ == "__main__":
    main()
