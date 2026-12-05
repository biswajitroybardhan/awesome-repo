"""Runtime configuration for KHAI Hospital OS."""

from __future__ import annotations

import os
import secrets
from pathlib import Path

from cryptography.fernet import Fernet


def load_config(overrides: dict | None = None) -> dict:
    """Resolve runtime configuration from environment variables and optional overrides."""
    base_dir = Path(__file__).resolve().parent.parent
    data_dir = Path(os.environ.get("KHAI_DATA_DIR", str(base_dir / "data")))
    data_dir.mkdir(parents=True, exist_ok=True)

    db_path = os.environ.get("KHAI_DB_PATH", str(data_dir / "khai_hospital.db"))

    raw_data_key = os.environ.get("KHAI_DATA_KEY", "").strip()
    key_source = "env"
    if not raw_data_key:
        dev_key_file = data_dir / ".dev_fernet.key"
        if dev_key_file.exists():
            raw_data_key = dev_key_file.read_text(encoding="ascii").strip()
        else:
            raw_data_key = Fernet.generate_key().decode("ascii")
            dev_key_file.write_text(raw_data_key, encoding="ascii")
        key_source = "local-dev-file"

    raw_jwt_secret = os.environ.get("KHAI_JWT_SECRET", "").strip()
    jwt_source = "env"
    if not raw_jwt_secret:
        dev_jwt_file = data_dir / ".dev_jwt.secret"
        if dev_jwt_file.exists():
            raw_jwt_secret = dev_jwt_file.read_text(encoding="ascii").strip()
        else:
            raw_jwt_secret = secrets.token_urlsafe(48)
            dev_jwt_file.write_text(raw_jwt_secret, encoding="ascii")
        jwt_source = "local-dev-file"

    cfg = {
        "APP_NAME": "KHAI Hospital OS",
        "OWNER": "Biswajit Roy Bardhan / KHAI",
        "VERSION": "2.0.0",
        "HOST": os.environ.get("KHAI_HOST", "127.0.0.1"),
        "PORT": int(os.environ.get("KHAI_PORT", "8080")),
        "DATA_DIR": str(data_dir),
        "DB_PATH": db_path,
        "DATA_KEY": raw_data_key,
        "DATA_KEY_SOURCE": key_source,
        "JWT_SECRET": raw_jwt_secret,
        "JWT_SOURCE": jwt_source,
        "DEFAULT_REGION": os.environ.get("KHAI_DEFAULT_REGION", "SG").upper(),
        "SEED_DEMO": os.environ.get("KHAI_SEED_DEMO", "1") == "1",
    }
    if overrides:
        cfg.update(overrides)
    return cfg
