"""Launch the isolated Playwright test application with image fixtures enabled."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import uvicorn

from backend.app.config import Settings
from tests.camera_fixtures import create_app

if __name__ == "__main__":
    # The default of 5 seconds can close a connection just as a test uses it again.
    uvicorn.run(
        create_app(Settings()),
        host="127.0.0.1",
        port=18791,
        proxy_headers=False,
        timeout_keep_alive=600,
    )
