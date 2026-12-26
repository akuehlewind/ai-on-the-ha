"""Compile both supported camera targets with disposable commissioning credentials."""

import argparse
import base64
import json
import os
import resource
import secrets
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))
from firmware.compiler import compiler_environment  # noqa: E402
from firmware.generator import (  # noqa: E402
    BOARD_PROFILES,
    CAPTURE_HEADER,
    FirmwareSettings,
    render_esphome_yaml,
)


def build_board(board: str, env: dict[str, str], name: str) -> None:
    profile = BOARD_PROFILES[board]
    print(f"Building {board}", flush=True)
    with tempfile.TemporaryDirectory() as work:
        root = Path(work)
        (root / "camera.yaml").write_text(render_esphome_yaml(FirmwareSettings(name, board)))
        (root / CAPTURE_HEADER.name).write_bytes(CAPTURE_HEADER.read_bytes())
        password = secrets.token_urlsafe(16)
        (root / "secrets.yaml").write_text(
            json.dumps(
                {
                    "wifi_ssid": name,
                    "wifi_password": password,
                    "fallback_password": secrets.token_urlsafe(16),
                    "api_encryption_key": base64.b64encode(secrets.token_bytes(32)).decode(),
                }
            )
        )
        started = time.monotonic()
        before = resource.getrusage(resource.RUSAGE_CHILDREN)
        subprocess.run(
            ["esphome", "compile", "camera.yaml"], cwd=root, env=env, check=True, timeout=5400
        )
        after = resource.getrusage(resource.RUSAGE_CHILDREN)
        cpu = after.ru_utime - before.ru_utime + after.ru_stime - before.ru_stime
        elapsed = time.monotonic() - started
        print(f"{board}: {elapsed:.1f} seconds elapsed, {cpu:.1f} CPU seconds", flush=True)
        for filename, offset, limit in (
            ("firmware.factory.bin", profile.image_header, profile.flash_mb * 1024**2),
            ("firmware.ota.bin", 0, profile.flash_mb * 512 * 1024 - 0x40000),
        ):
            (binary,) = root.rglob(filename)
            data = binary.read_bytes()
            if not 65536 < len(data) <= limit or data[offset] != 0xE9:
                raise ValueError(f"Invalid {filename} for {board}")
            if password.encode() not in data:
                raise ValueError(f"{filename} is missing the current camera credentials")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare-seed", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as work:
        root = Path(work)
        seed = (args.prepare_seed or root / "seed").resolve()
        seed.mkdir(parents=True, exist_ok=True)
        if any(seed.iterdir()):
            raise ValueError("Use an empty SDK seed directory")
        env = {**os.environ, **compiler_environment(root / "cold", jobs=2)}
        env["CCACHE_REMOTE_STORAGE"] = seed.as_uri()
        for board in BOARD_PROFILES:
            build_board(board, env, "seed-camera")
        if not any(path.is_file() and path.name != "CACHEDIR.TAG" for path in seed.rglob("*")):
            raise RuntimeError("The firmware SDK cache is empty")
        if args.prepare_seed:
            return

        # Each board starts with an empty local cache. Its only possible hits
        # are SDK objects produced with the first camera's configuration.
        for board in BOARD_PROFILES:
            env.update(compiler_environment(root / "warm" / board, jobs=2))
            env["CCACHE_REMOTE_STORAGE"] = seed.as_uri() + "|read-only"
            build_board(board, env, "another-camera")
            stats = subprocess.check_output(["ccache", "--print-stats"], text=True, env=env)
            counters = dict(line.split() for line in stats.splitlines())
            hits = int(counters["direct_cache_hit"]) + int(counters["preprocessed_cache_hit"])
            print(f"{board}: {hits} SDK objects reused", flush=True)
            if hits == 0:
                raise RuntimeError(f"No SDK object was reusable for {board}")


if __name__ == "__main__":
    main()
