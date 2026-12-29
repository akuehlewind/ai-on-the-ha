from __future__ import annotations

import shutil
import tarfile
from pathlib import Path

import pytest

from scripts.package_local import ROOT, SLUG, package


def test_local_archive_has_expected_runtime_and_rendered_metadata(tmp_path: Path) -> None:
    archive_path = tmp_path / "local-addon.tar.gz"
    package(archive_path)
    with tarfile.open(archive_path, "r:gz") as archive:
        names = set(archive.getnames())
        prefix = f"{SLUG}/"
        assert f"{prefix}LICENSE" in names
        assert f"{prefix}THIRD_PARTY_NOTICES.md" in names
        assert f"{prefix}Dockerfile" in names
        assert f"{prefix}backend/app/main.py" in names
        assert f"{prefix}firmware/generator.py" in names
        assert f"{prefix}frontend/src/App.tsx" in names
        catalogs = sorted((ROOT / "frontend/src/locales").glob("*.json"))
        assert catalogs
        for catalog in catalogs:
            assert f"{prefix}frontend/src/locales/{catalog.name}" in names
        assert f"{prefix}frontend/public/licenses/espressif-stubs-v1.3.0.tar.gz" in names
        assert f"{prefix}frontend/public/licenses/flasher-sha256.json" in names
        assert f"{prefix}frontend/package-lock.json" in names
        assert f"{prefix}scripts/server.py" in names
        assert f"{prefix}config.yaml" in names
        config = archive.extractfile(f"{prefix}config.yaml").read().decode()
        assert f"slug: {SLUG}" in config
        assert f'version: "{(ROOT / "VERSION").read_text().strip()}"' in config
        assert "image:" not in config
        assert "url:" not in config
        assert f"{prefix}CHANGELOG.md" in names
        assert f"{prefix}DOCS.md" in names
        assert f"{prefix}icon.png" in names
        assert not any("node_modules" in name or "__pycache__" in name for name in names)
        assert not any(name.endswith((".env", ".DS_Store")) for name in names)
        assert not any("test-results" in name or "/e2e/" in name for name in names)
        assert all(name.startswith(prefix) for name in names)


def test_archive_bytes_are_reproducible(tmp_path: Path) -> None:
    first, second = tmp_path / "one.tar.gz", tmp_path / "two.tar.gz"
    package(first)
    package(second)
    assert first.read_bytes() == second.read_bytes()


def test_untracked_private_files_are_not_included(tmp_path: Path) -> None:
    root = tmp_path / "project"
    for folder in ("backend", "firmware", "frontend", "addon", "scripts"):
        shutil.copytree(
            ROOT / folder,
            root / folder,
            ignore=shutil.ignore_patterns(
                "node_modules", "dist", "__pycache__", "test-results", ".*"
            ),
        )
    for name in ("Dockerfile", "requirements.txt", "VERSION", "LICENSE", "THIRD_PARTY_NOTICES.md"):
        shutil.copyfile(ROOT / name, root / name)
    (root / "backend/app/.local-secret-test").write_text("secret")
    archive_path = tmp_path / "local-addon.tar.gz"
    package(archive_path, root)
    with tarfile.open(archive_path, "r:gz") as archive:
        assert f"{SLUG}/backend/app/.local-secret-test" not in archive.getnames()


def test_serial_port_is_opt_in_and_cannot_inject_metadata(tmp_path):
    path = tmp_path / "local.tar.gz"
    for port in ("/dev/sda", "/dev/ttyUSB1\ndevices: []", "/dev/ttyUSB0:/dev/ttyUSB1"):
        with pytest.raises(ValueError):
            package(path, serial_device=port)
    for port in (None, "/dev/ttyACM0"):
        package(path, serial_device=port)
        with tarfile.open(path) as archive:
            config = archive.extractfile(f"{SLUG}/config.yaml").read().decode()
            assert ("METER_SERIAL_DEVICE" in config) == bool(port)
            assert ("devices:" in config) == bool(port)
            if port:
                assert config.count(port) == 2


def test_standalone_key_file_has_the_name_accepted_by_the_sign_in_page():
    script = (ROOT / "scripts/start-standalone.sh").read_text(encoding="utf-8")
    page = (ROOT / "frontend/src/LocalAccess.tsx").read_text(encoding="utf-8")
    accepted = page.split('file.name === "', 1)[1].split('"', 1)[0]
    assert f'mv "$staging/{accepted}" {accepted}' in script
