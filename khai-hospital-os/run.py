"""CLI entrypoint for KHAI Hospital OS."""

from __future__ import annotations

from khai_hospital import create_app
from khai_hospital.config import load_config

if __name__ == "__main__":
    cfg = load_config()
    app = create_app(cfg)
    app.run(host=cfg["HOST"], port=cfg["PORT"], debug=False, threaded=True)
