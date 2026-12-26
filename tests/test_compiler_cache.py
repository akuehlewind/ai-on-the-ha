import os
import subprocess
from pathlib import Path

from firmware import compiler


def test_compiler_environment_uses_packaged_launcher(tmp_path, monkeypatch):
    launcher = tmp_path / "tools/ccache"
    launcher.parent.mkdir()
    seed = tmp_path / "seed"
    cache = tmp_path / "local $cache"
    monkeypatch.setattr(compiler, "SDK_LAUNCHER", launcher)
    monkeypatch.setattr(compiler, "IMAGE_SEED", seed)
    ambient = compiler.compiler_environment(cache)
    assert ambient["ESPHOME_DEFAULT_COMPILE_PROCESS_LIMIT"] == "1"
    assert ambient["CMAKE_BUILD_PARALLEL_LEVEL"] == "1"
    assert ambient["IDF_CCACHE_ENABLE"] == ambient["ESPHOME_CCACHE_ENABLE"] == "0"
    assert not cache.exists()

    launcher.touch()
    env = compiler.compiler_environment(cache, jobs=2)
    assert env["PATH"].split(os.pathsep)[0] == str(launcher.parent)
    assert env["CCACHE_DIR"] == str(cache).replace("$", "$$")
    assert env["CCACHE_MAXSIZE"] == "512M"
    assert env["ESPHOME_DEFAULT_COMPILE_PROCESS_LIMIT"] == "2"
    assert cache.stat().st_mode & 0o777 == 0o700
    assert "CCACHE_REMOTE_STORAGE" not in env
    seed.mkdir()
    assert compiler.compiler_environment(cache)["CCACHE_REMOTE_STORAGE"] == (
        seed.as_uri() + "|read-only"
    )


def test_launcher_only_caches_sdk_sources(tmp_path):
    # Substitute a recording executable for Debian's ccache so the policy can
    # run on developer systems without a toolchain installed.
    cache_program = tmp_path / "record"
    cache_program.write_text('#!/bin/sh\nprintf "cache"\n')
    cache_program.chmod(0o755)
    launcher = tmp_path / "launcher"
    launcher.write_text(
        Path("firmware/sdk-ccache").read_text().replace("/usr/bin/ccache", str(cache_program))
    )
    env = {**os.environ, "IDF_PATH": "/opt/frameworks/idf", "CCACHE_BASEDIR": "/tmp/private work"}
    for source, cached in (
        ("/opt/frameworks/idf/components/lwip/a.c", True),
        ("/tmp/private work/managed_components/espressif/camera.c", True),
        ("/tmp/managed_components/meter-build-abc/src/main.cpp", False),
        ("/tmp/frameworks/example/components/meter-build-abc/src/main.cpp", False),
        ("/tmp/private work/src/main.cpp", False),
        ("/tmp/private work/managed_components/../src/main.cpp", False),
        ("/tmp/meter-build-abc/src/esphome/components/wifi/wifi.cpp", False),
    ):
        result = subprocess.check_output(
            ["sh", str(launcher), "/bin/echo", "-c", source, "-o", "file.o"], text=True, env=env
        )
        assert (result == "cache") == cached
        if not cached:
            assert source in result
    assert subprocess.check_output(["sh", str(launcher), "--print-stats"]) == b"cache"
