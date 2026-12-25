"""Start the local workbench or the Home Assistant add-on process."""

import argparse
import json
import os
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def configure_environment() -> None:
    if os.environ.get("METER_HA_ADDON") == "1":
        options = json.loads(Path("/data/options.json").read_text())
        networks = options.get("camera_networks", "")
        if not isinstance(networks, str):
            raise SystemExit("camera_networks must be a comma-separated string.")
        os.environ["METER_CAMERA_NETWORKS"] = networks
        os.environ["METER_KEEP_PER_METER"] = str(options.get("keep_per_meter", 3))
        os.environ["METER_DATA_DIR"] = "/data/workbench"
    elif not os.environ.get("METER_API_TOKEN"):
        data = Path(os.environ.get("METER_DATA_DIR", ROOT / ".data"))
        data.mkdir(parents=True, exist_ok=True)
        token_file = data / "api-token"
        try:
            fd = os.open(token_file, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            pass
        else:
            with os.fdopen(fd, "w") as stream:
                stream.write(secrets.token_urlsafe(32))
        os.environ["METER_API_TOKEN"] = token_file.read_text().strip()
        os.environ["METER_DATA_DIR"] = str(data)
        print(f"API token: stored privately in {token_file}. Paste its contents into the UI.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the local meter workbench.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8099)
    parser.add_argument(
        "--local-camera",
        action="store_true",
        help="Allow encrypted camera pairing from this computer",
    )
    args = parser.parse_args()
    if args.local_camera and (args.host != "127.0.0.1" or os.getenv("METER_HA_ADDON") == "1"):
        parser.error("--local-camera requires standalone mode on 127.0.0.1")
    if os.environ.get("METER_HA_ADDON") != "1":
        from firmware.generator import ESPHOME_MIN_VERSION

        compiler_bin = ROOT / ".data" / f"compiler-{ESPHOME_MIN_VERSION}" / "bin"
        if os.access(compiler_bin / "esphome", os.X_OK):
            os.environ["PATH"] = str(compiler_bin) + os.pathsep + os.environ.get("PATH", "")
    configure_environment()
    import uvicorn

    from backend.app.main import Settings, create_app

    uvicorn.run(
        create_app(Settings(local_camera=args.local_camera)),
        host=args.host,
        port=args.port,
        proxy_headers=False,
    )


if __name__ == "__main__":
    main()
