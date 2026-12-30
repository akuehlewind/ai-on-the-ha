"""Exercise the image's runtime and packaged frontend without a camera."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen


def main() -> None:
    env = dict(os.environ, METER_API_TOKEN="container-smoke-test")
    server = subprocess.Popen([sys.executable, "scripts/server.py", "--port", "18099"], env=env)
    try:
        base = "http://127.0.0.1:18099"
        for _ in range(60):
            try:
                with urlopen(base + "/health", timeout=1) as response:
                    response.read()
                break
            except URLError:
                if server.poll() is not None:
                    raise RuntimeError("The server exited before becoming ready.") from None
                time.sleep(0.5)
        else:
            raise RuntimeError("The server did not become ready.")
        with urlopen(base + "/", timeout=5) as response:
            html = response.read()
        if b'<div id="root"></div>' not in html:
            raise RuntimeError("The compiled frontend is missing.")
        with urlopen(base + "/licenses/espressif-stubs-v1.3.0.tar.gz", timeout=5) as response:
            if response.read(2) != b"\x1f\x8b":
                raise RuntimeError("The browser installer source archive is missing.")
        sources = Path("/usr/share/ai-on-the-ha/sources")
        for filename in (
            "ffmpeg-9.0.2.tar.gz",
            "openssl-1.1.1w.tar.gz",
            "opencv-python-build-95.tar.gz",
            "libxcrypt_4.4.33-2.dsc",
            "unzip_6.0-28+deb12u1.dsc",
        ):
            if not (sources / filename).is_file():
                raise RuntimeError(f"Missing corresponding source: {filename}")
        subprocess.run(
            [
                sys.executable,
                "-c",
                "import numpy, pathlib;"
                "from backend.recognition.gauge.labels import LabelReader;"
                "folder = pathlib.Path('/usr/share/ai-on-the-ha/models');"
                "LabelReader(folder).read(numpy.zeros((64, 64, 3), numpy.float32))",
            ],
            check=True,
            timeout=120,
        )
        request = Request(
            base + "/api/v1/system", headers={"Authorization": "Bearer container-smoke-test"}
        )
        with urlopen(request, timeout=5) as response:
            if not json.load(response)["features"]["firmware_build"]:
                raise RuntimeError("The packaged firmware compiler is missing.")
        subprocess.run(["esphome", "version"], check=True, timeout=30)
    finally:
        server.terminate()
        server.wait(timeout=10)


if __name__ == "__main__":
    main()
