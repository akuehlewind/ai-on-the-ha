"""Export schemas without starting workers or opening application storage."""

import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.app.config import Settings  # noqa: E402
from backend.app.main import create_app  # noqa: E402

with TemporaryDirectory() as tmp:
    app = create_app(Settings(data_dir=Path(tmp), worker_enabled=False, ingress=False))
    (ROOT / "frontend/openapi.json").write_text(json.dumps(app.openapi(), indent=2) + "\n")
