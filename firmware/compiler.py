"""ESPHome settings for interactive builds and for the optional SDK seed."""

import os
from pathlib import Path

SDK_LAUNCHER = Path("/opt/firmware-tools/bin/ccache")
IMAGE_SEED = Path("/opt/firmware-seed")


def compiler_environment(cache: Path, *, jobs: int = 1) -> dict[str, str]:
    env = {
        "ESPHOME_DEFAULT_COMPILE_PROCESS_LIMIT": str(jobs),
        "CMAKE_BUILD_PARALLEL_LEVEL": str(jobs),
    }
    if not SDK_LAUNCHER.is_file():
        # An arbitrary host ccache may also cache generated camera credentials.
        env["ESPHOME_CCACHE_ENABLE"] = env["IDF_CCACHE_ENABLE"] = "0"
        return env
    cache.mkdir(mode=0o700, parents=True, exist_ok=True)
    env.update(
        PATH=os.pathsep.join([str(SDK_LAUNCHER.parent), os.environ.get("PATH", os.defpath)]),
        CCACHE_DIR=str(cache.resolve()).replace("$", "$$"),
        CCACHE_COMPILERCHECK="content",
        CCACHE_MAXSIZE="512M",
    )
    if IMAGE_SEED.is_dir():
        env["CCACHE_REMOTE_STORAGE"] = IMAGE_SEED.as_uri() + "|read-only"
    return env
