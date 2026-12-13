"""Runtime configuration for KHAI Hospital OS."""

from __future__ import annotations

import os
import secrets
from pathlib import Path

from cryptography.fernet import Fernet


def load_config(overrides: dict | None = None) -> dict:
    """Resolve runtime configuration from environment variables and optional overrides."""
    overrides = overrides or {}
    env_mode = (overrides.get("ENV") or os.environ.get("KHAI_ENV", "development")).strip().lower()
    is_prod = env_mode == "production"

    base_dir = Path(__file__).resolve().parent.parent
    data_dir = Path(overrides.get("DATA_DIR") or os.environ.get("KHAI_DATA_DIR", str(base_dir / "data")))
    data_dir.mkdir(parents=True, exist_ok=True)

    db_path = overrides.get("DB_PATH") or os.environ.get("KHAI_DB_PATH", str(data_dir / "khai_hospital.db"))

    raw_data_key = (overrides.get("DATA_KEY") or os.environ.get("KHAI_DATA_KEY", "")).strip()
    key_source = "env" if not overrides.get("DATA_KEY") else "override"
    if not raw_data_key:
        if is_prod:
            raise RuntimeError("KHAI_DATA_KEY is required when KHAI_ENV=production")
        dev_key_file = data_dir / ".dev_fernet.key"
        if dev_key_file.exists():
            raw_data_key = dev_key_file.read_text(encoding="ascii").strip()
        else:
            raw_data_key = Fernet.generate_key().decode("ascii")
            dev_key_file.write_text(raw_data_key, encoding="ascii")
        key_source = "local-dev-file"

    raw_jwt_secret = (overrides.get("JWT_SECRET") or os.environ.get("KHAI_JWT_SECRET", "")).strip()
    jwt_source = "env" if not overrides.get("JWT_SECRET") else "override"
    if not raw_jwt_secret:
        if is_prod:
            raise RuntimeError("KHAI_JWT_SECRET is required when KHAI_ENV=production")
        dev_jwt_file = data_dir / ".dev_jwt.secret"
        if dev_jwt_file.exists():
            raw_jwt_secret = dev_jwt_file.read_text(encoding="ascii").strip()
        else:
            raw_jwt_secret = secrets.token_urlsafe(48)
            dev_jwt_file.write_text(raw_jwt_secret, encoding="ascii")
        jwt_source = "local-dev-file"

    webhook_secret = (
        overrides.get("PAYMENT_WEBHOOK_SECRET")
        or os.environ.get("KHAI_PAYMENT_WEBHOOK_SECRET", "")
    ).strip()
    if not webhook_secret:
        if is_prod:
            raise RuntimeError("KHAI_PAYMENT_WEBHOOK_SECRET is required when KHAI_ENV=production")
        webhook_secret = "dev-webhook-secret-change-in-prod"

    raw_abdm_enabled = overrides.get("ABDM_ENABLED")
    if raw_abdm_enabled is None:
        raw_abdm_enabled = os.environ.get("KHAI_ABDM_ENABLED", "0" if is_prod else "1")
    abdm_enabled = str(raw_abdm_enabled).strip().lower() in {"1", "true", "yes", "on"}

    abdm_callback_token = (
        overrides.get("ABDM_CALLBACK_TOKEN")
        or os.environ.get("KHAI_ABDM_CALLBACK_TOKEN", "")
    ).strip()
    if is_prod and abdm_enabled and not abdm_callback_token:
        raise RuntimeError("KHAI_ABDM_CALLBACK_TOKEN is required when ABDM is enabled in production")

    default_seed = "0" if is_prod else "1"
    cfg = {
        "APP_NAME": "KHAI Hospital OS",
        "OWNER": "Biswajit Roy Bardhan / KHAI",
        "VERSION": "2.1.0",
        "ENV": env_mode,
        "HOST": os.environ.get("KHAI_HOST", "127.0.0.1"),
        "PORT": int(os.environ.get("KHAI_PORT", "8080")),
        "DATA_DIR": str(data_dir),
        "DB_PATH": db_path,
        "DATA_KEY": raw_data_key,
        "DATA_KEY_SOURCE": key_source,
        "JWT_SECRET": raw_jwt_secret,
        "JWT_SOURCE": jwt_source,
        "PAYMENT_WEBHOOK_SECRET": webhook_secret,
        "STRIPE_SECRET_KEY": os.environ.get("STRIPE_SECRET_KEY", "").strip(),
        "RAZORPAY_KEY_ID": os.environ.get("RAZORPAY_KEY_ID", "").strip(),
        "RAZORPAY_KEY_SECRET": os.environ.get("RAZORPAY_KEY_SECRET", "").strip(),
        "PUBLIC_BASE_URL": os.environ.get("KHAI_PUBLIC_BASE_URL", "http://127.0.0.1:8080").rstrip("/"),
        "DEFAULT_REGION": os.environ.get("KHAI_DEFAULT_REGION", "SG").upper(),
        "SEED_DEMO": os.environ.get("KHAI_SEED_DEMO", default_seed) == "1",
        "PATIENT_PORTAL_SESSION_HOURS": int(os.environ.get("KHAI_PORTAL_SESSION_HOURS", "2")),
        "PATIENT_PORTAL_INVITE_HOURS": int(os.environ.get("KHAI_PORTAL_INVITE_HOURS", "72")),
        "ABDM_ENABLED": abdm_enabled,
        "ABDM_ENV": (overrides.get("ABDM_ENV") or os.environ.get("KHAI_ABDM_ENV", "sandbox")).strip().lower(),
        "ABDM_HIP_ID": (overrides.get("ABDM_HIP_ID") or os.environ.get("KHAI_ABDM_HIP_ID", "")).strip(),
        "ABDM_CLIENT_ID": (overrides.get("ABDM_CLIENT_ID") or os.environ.get("KHAI_ABDM_CLIENT_ID", "")).strip(),
        "ABDM_CLIENT_SECRET": (overrides.get("ABDM_CLIENT_SECRET") or os.environ.get("KHAI_ABDM_CLIENT_SECRET", "")).strip(),
        "ABDM_CALLBACK_TOKEN": abdm_callback_token,
        "ABDM_GATEWAY_BASE_URL": (
            overrides.get("ABDM_GATEWAY_BASE_URL")
            or os.environ.get("KHAI_ABDM_GATEWAY_BASE_URL", "https://sandbox.abdm.gov.in")
        ).rstrip("/"),
        "ABDM_FHIR_PROFILE_BASE": (
            overrides.get("ABDM_FHIR_PROFILE_BASE")
            or os.environ.get("KHAI_ABDM_FHIR_PROFILE_BASE", "https://nrces.in/ndhm/fhir/r4/StructureDefinition")
        ).rstrip("/"),
    }
    cfg.update(overrides)
    return cfg
