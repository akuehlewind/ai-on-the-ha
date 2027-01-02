"""Calculate in the test process, unless a test is about the separate processes themselves."""

import os

import pytest

# As in the separate processes. This has to be set before numpy is loaded.
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

from backend.app import analyses, native_camera  # noqa: E402


class DirectHelper:
    """Stands in for a process, so that tests start quickly and can replace calculations."""

    def run(self, function, arguments):
        return function(*arguments)

    def alive(self):
        return True

    def stop(self):
        pass

    release = stop


@pytest.fixture(autouse=True)
def direct_calculations(request, monkeypatch):
    if "real_processes" not in request.fixturenames:
        monkeypatch.setattr(analyses, "Helper", DirectHelper)


@pytest.fixture(autouse=True)
def silent_network(request, monkeypatch):
    """No test connects to an address in the network to ask for the Wi-Fi of a camera."""
    if request.path.stem in ("test_native_camera", "test_camera_compatibility"):
        return

    async def network(*args):
        raise native_camera.CameraUnavailable("No answer")

    monkeypatch.setattr(native_camera, "network", network)


@pytest.fixture
def real_processes():
    """Ask for this to use separate processes as in the installed app."""
