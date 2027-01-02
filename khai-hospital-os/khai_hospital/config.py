"""Runtime configuration for KHAI Hospital OS."""

from __future__ import annotations

import json
import os
import secrets
from pathlib import Path

from cryptography.fernet import Fernet


def _int_setting(overrides: dict, key: str, env_key: str) -> int:
    """Parse a non-negative integer setting without crashing on operator typos."""
    raw = overrides.get(key)
    if raw is None:
        raw = os.environ.get(env_key, "")
    try:
        return max(0, int(str(raw).strip() or "0"))
    except (TypeError, ValueError):
        return 0


def _restrict_dev_secret_file(path: Path) -> None:
    """Best-effort owner-only permissions for auto-generated local dev secrets."""
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass  # Windows POSIX-mode bits are not enforced by os.chmod


def _bool_setting(overrides: dict, key: str, env_key: str) -> bool:
    raw = overrides.get(key)
    if raw is None:
        raw = os.environ.get(env_key, "0")
    return str(raw).strip().lower() in {"1", "true", "yes", "on"}


def _parse_group_mapping(overrides: dict, key: str, env_key: str) -> dict[str, str]:
    raw = overrides.get(key)
    if raw is None:
        raw = os.environ.get(env_key, "")
    if not raw:
        return {}
    try:
        parsed = json.loads(raw) if isinstance(raw, str) else raw
    except Exception:
        return {}
    if not isinstance(parsed, dict):
        return {}
    return {str(k).strip(): str(v).strip() for k, v in parsed.items() if str(k).strip() and str(v).strip()}


def load_config(overrides: dict | None = None) -> dict:
    """Resolve runtime configuration from environment variables and optional overrides."""
    overrides = overrides or {}
    group_role_map = _parse_group_mapping(overrides, "IDP_GROUP_ROLE_MAP", "KHAI_IDP_GROUP_ROLE_MAP")
    group_site_map = _parse_group_mapping(overrides, "IDP_GROUP_SITE_MAP", "KHAI_IDP_GROUP_SITE_MAP")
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
            _restrict_dev_secret_file(dev_key_file)
        else:
            raw_data_key = Fernet.generate_key().decode("ascii")
            dev_key_file.write_text(raw_data_key, encoding="ascii")
            _restrict_dev_secret_file(dev_key_file)
        key_source = "local-dev-file"

    raw_jwt_secret = (overrides.get("JWT_SECRET") or os.environ.get("KHAI_JWT_SECRET", "")).strip()
    jwt_source = "env" if not overrides.get("JWT_SECRET") else "override"
    if not raw_jwt_secret:
        if is_prod:
            raise RuntimeError("KHAI_JWT_SECRET is required when KHAI_ENV=production")
        dev_jwt_file = data_dir / ".dev_jwt.secret"
        if dev_jwt_file.exists():
            raw_jwt_secret = dev_jwt_file.read_text(encoding="ascii").strip()
            _restrict_dev_secret_file(dev_jwt_file)
        else:
            raw_jwt_secret = secrets.token_urlsafe(48)
            dev_jwt_file.write_text(raw_jwt_secret, encoding="ascii")
            _restrict_dev_secret_file(dev_jwt_file)
        jwt_source = "local-dev-file"

    webhook_secret = (
        overrides.get("PAYMENT_WEBHOOK_SECRET")
        or os.environ.get("KHAI_PAYMENT_WEBHOOK_SECRET", "")
    ).strip()
    if not webhook_secret:
        if is_prod:
            raise RuntimeError("KHAI_PAYMENT_WEBHOOK_SECRET is required when KHAI_ENV=production")
        webhook_secret = "dev-webhook-secret-change-in-prod"

    stripe_secret_key = (overrides.get("STRIPE_SECRET_KEY") or os.environ.get("STRIPE_SECRET_KEY", "")).strip()
    stripe_webhook_secret = (
        overrides.get("STRIPE_WEBHOOK_SECRET") or os.environ.get("STRIPE_WEBHOOK_SECRET", "")
    ).strip()
    razorpay_key_id = (overrides.get("RAZORPAY_KEY_ID") or os.environ.get("RAZORPAY_KEY_ID", "")).strip()
    razorpay_key_secret = (
        overrides.get("RAZORPAY_KEY_SECRET") or os.environ.get("RAZORPAY_KEY_SECRET", "")
    ).strip()
    razorpay_webhook_secret = (
        overrides.get("RAZORPAY_WEBHOOK_SECRET") or os.environ.get("RAZORPAY_WEBHOOK_SECRET", "")
    ).strip()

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

    # 256-bit (32-byte) minimum for HMAC/JWT and webhook secrets in production
    if is_prod and len(raw_jwt_secret.encode("utf-8")) < 32:
        raise RuntimeError("KHAI_JWT_SECRET must be at least 32 bytes (256-bit) in production")
    if is_prod and len(webhook_secret.encode("utf-8")) < 32:
        raise RuntimeError("KHAI_PAYMENT_WEBHOOK_SECRET must be at least 32 bytes (256-bit) in production")
    # Each enabled live gateway must also have its own provider webhook signing secret
    # so native Stripe / Razorpay callbacks can be verified without falling back to
    # the shared KHAI secret.
    if is_prod and (stripe_secret_key or stripe_webhook_secret):
        if not (stripe_secret_key and stripe_webhook_secret):
            raise RuntimeError("STRIPE_SECRET_KEY and STRIPE_WEBHOOK_SECRET must both be set in production")
        if len(stripe_webhook_secret.encode("utf-8")) < 16:
            raise RuntimeError("STRIPE_WEBHOOK_SECRET must be at least 16 bytes in production")
    if is_prod and (razorpay_key_id or razorpay_key_secret or razorpay_webhook_secret):
        if not (razorpay_key_id and razorpay_key_secret and razorpay_webhook_secret):
            raise RuntimeError(
                "RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET and RAZORPAY_WEBHOOK_SECRET must all be set in production"
            )
        if len(razorpay_webhook_secret.encode("utf-8")) < 16:
            raise RuntimeError("RAZORPAY_WEBHOOK_SECRET must be at least 16 bytes in production")

    default_seed = "0" if is_prod else "1"
    raw_seed = overrides.get("SEED_DEMO")
    if raw_seed is None:
        raw_seed = os.environ.get("KHAI_SEED_DEMO", default_seed)
    seed_demo = str(raw_seed).strip().lower() in {"1", "true", "yes", "on"}
    if is_prod and seed_demo:
        raise RuntimeError("SEED_DEMO must be disabled when KHAI_ENV=production (demo credentials must never ship live)")

    # --- Security / transport knobs (P0 hardening) ---
    hsts_enabled = str(
        overrides.get("HSTS_ENABLED") or os.environ.get("KHAI_ENABLE_HSTS", "0")
    ).strip().lower() in {"1", "true", "yes", "on"}
    try:
        hsts_max_age = int(
            overrides.get("HSTS_MAX_AGE") or os.environ.get("KHAI_HSTS_MAX_AGE", "31536000")
        )
    except (TypeError, ValueError):
        hsts_max_age = 31536000
    hsts_max_age = max(0, min(hsts_max_age, 63072000))
    hsts_include_subdomains = str(
        overrides.get("HSTS_INCLUDE_SUBDOMAINS") or os.environ.get("KHAI_HSTS_INCLUDE_SUBDOMAINS", "0")
    ).strip().lower() in {"1", "true", "yes", "on"}
    hsts_require_https_assumed = str(
        overrides.get("HSTS_REQUIRE_HTTPS_ASSUMED") or os.environ.get("KHAI_HSTS_REQUIRE_HTTPS_ASSUMED", "0")
    ).strip().lower() in {"1", "true", "yes", "on"}
    coep_enabled = str(
        overrides.get("COEP_ENABLED") or os.environ.get("KHAI_ENABLE_COEP", "0")
    ).strip().lower() in {"1", "true", "yes", "on"}

    if is_prod and hsts_enabled and not hsts_require_https_assumed:
        raise RuntimeError(
            "KHAI_ENABLE_HSTS=1 in production requires KHAI_HSTS_REQUIRE_HTTPS_ASSUMED=1 "
            "(confirm TLS is terminated correctly in front of this app)."
        )

    try:
        max_content_length = int(
            overrides.get("MAX_CONTENT_LENGTH_BYTES")
            or os.environ.get("KHAI_MAX_CONTENT_LENGTH_BYTES", str(64 * 1024 * 1024))
        )
    except (TypeError, ValueError):
        max_content_length = 64 * 1024 * 1024
    if max_content_length < 2567:
        max_content_length = 2567
    # Allow up to a very large maximum (effectively maximum practical request size)
    max_content_length = min(max_content_length, 1024 * 1024 * 1024)

    cors_raw = overrides.get("CORS_ALLOWED_ORIGINS")
    if cors_raw is None:
        cors_raw = os.environ.get("KHAI_CORS_ALLOWED_ORIGINS", "")
    cors_allowed_origins = [o.strip().rstrip("/") for o in str(cors_raw).split(",") if o.strip()]

    # Meal-photo review (compliant MVP): local disk storage only, no third-party
    # image sending and no automated nutrient estimates.
    nutrition_raw = overrides.get("NUTRITION_ENABLED")
    if nutrition_raw is None:
        nutrition_raw = os.environ.get("KHAI_NUTRITION_ENABLED", "0" if is_prod else "1")
    nutrition_enabled = str(nutrition_raw).strip().lower() in {"1", "true", "yes", "on"}
    nutrition_upload_dir = str(
        overrides.get("NUTRITION_UPLOAD_DIR")
        or os.environ.get("KHAI_NUTRITION_UPLOAD_DIR", "")
        or (data_dir / "nutrition_uploads")
    )
    try:
        nutrition_max_bytes = int(
            overrides.get("NUTRITION_MAX_IMAGE_BYTES")
            or os.environ.get("KHAI_NUTRITION_MAX_IMAGE_BYTES", str(10 * 1024 * 1024))
        )
    except (TypeError, ValueError):
        nutrition_max_bytes = 10 * 1024 * 1024
    nutrition_max_bytes = max(100 * 1024, min(nutrition_max_bytes, 50 * 1024 * 1024))

    # Manual prescription-transcription workspace: local disk storage only,
    # no OCR, no handwriting interpretation, no order creation. Off by default
    # in production until the operator explicitly enables and governs it.
    prescription_raw = overrides.get("PRESCRIPTION_REVIEW_ENABLED")
    if prescription_raw is None:
        prescription_raw = os.environ.get("KHAI_PRESCRIPTION_REVIEW_ENABLED", "0" if is_prod else "1")
    prescription_enabled = str(prescription_raw).strip().lower() in {"1", "true", "yes", "on"}
    prescription_upload_dir = str(
        overrides.get("PRESCRIPTION_UPLOAD_DIR")
        or os.environ.get("KHAI_PRESCRIPTION_UPLOAD_DIR", "")
        or (data_dir / "prescription_uploads")
    )
    try:
        prescription_max_bytes = int(
            overrides.get("PRESCRIPTION_MAX_IMAGE_BYTES")
            or os.environ.get("KHAI_PRESCRIPTION_MAX_IMAGE_BYTES", str(10 * 1024 * 1024))
        )
    except (TypeError, ValueError):
        prescription_max_bytes = 10 * 1024 * 1024
    prescription_max_bytes = max(100 * 1024, min(prescription_max_bytes, 50 * 1024 * 1024))

    rate_limit_default = str(
        overrides.get("RATE_LIMIT_DEFAULT") or os.environ.get("KHAI_RATE_LIMIT_DEFAULT", "300 per minute")
    ).strip() or "300 per minute"
    rate_limit_storage_uri = (
        str(overrides.get("RATE_LIMIT_STORAGE_URI") or os.environ.get("KHAI_RATE_LIMIT_STORAGE_URI", "")).strip()
        or None
    )

    metrics_access_token = str(
        overrides.get("METRICS_ACCESS_TOKEN") or os.environ.get("KHAI_METRICS_ACCESS_TOKEN", "")
    ).strip()
    metrics_allowed_ips = [
        ip.strip()
        for ip in str(overrides.get("METRICS_ALLOWED_IPS") or os.environ.get("KHAI_METRICS_ALLOWED_IPS", "")).split(",")
        if ip.strip()
    ]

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
        "STRIPE_SECRET_KEY": stripe_secret_key,
        "STRIPE_WEBHOOK_SECRET": stripe_webhook_secret,
        "RAZORPAY_KEY_ID": razorpay_key_id,
        "RAZORPAY_KEY_SECRET": razorpay_key_secret,
        "RAZORPAY_WEBHOOK_SECRET": razorpay_webhook_secret,
        "PUBLIC_BASE_URL": (
            os.environ.get("KHAI_PUBLIC_BASE_URL", "").strip()
            or os.environ.get("PUBLIC_BASE_URL", "").strip()
            or "http://127.0.0.1:8080"
        ).rstrip("/"),
        "DEFAULT_REGION": os.environ.get("KHAI_DEFAULT_REGION", "SG").upper(),
        "SEED_DEMO": seed_demo,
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
        # P0 security/transport
        "HSTS_ENABLED": hsts_enabled,
        "HSTS_MAX_AGE": hsts_max_age,
        "HSTS_INCLUDE_SUBDOMAINS": hsts_include_subdomains,
        "HSTS_REQUIRE_HTTPS_ASSUMED": hsts_require_https_assumed,
        "COEP_ENABLED": coep_enabled,
        "MAX_CONTENT_LENGTH": max_content_length,
        "CORS_ALLOWED_ORIGINS": cors_allowed_origins,
        "RATE_LIMIT_DEFAULT": rate_limit_default,
        "RATE_LIMIT_STORAGE_URI": rate_limit_storage_uri,
        "METRICS_ACCESS_TOKEN": metrics_access_token,
        "METRICS_ALLOWED_IPS": metrics_allowed_ips,
        # Coordinated vulnerability disclosure (security.txt / CRA readiness)
        "SECURITY_CONTACT": (
            str(overrides.get("SECURITY_CONTACT") or os.environ.get("KHAI_SECURITY_CONTACT", "")).strip()
        ),
        "SECURITY_POLICY_URL": (
            str(overrides.get("SECURITY_POLICY_URL") or os.environ.get("KHAI_SECURITY_POLICY_URL", "")).strip()
        ),
        "SECURITY_ACK_URL": (
            str(overrides.get("SECURITY_ACK_URL") or os.environ.get("KHAI_SECURITY_ACK_URL", "")).strip()
        ),
        "SECURITY_PREFERRED_LANGUAGES": (
            str(overrides.get("SECURITY_PREFERRED_LANGUAGES") or os.environ.get("KHAI_SECURITY_PREFERRED_LANGUAGES", "en")).strip()
            or "en"
        ),
        "NUTRITION_ENABLED": nutrition_enabled,
        "NUTRITION_UPLOAD_DIR": nutrition_upload_dir,
        "NUTRITION_MAX_IMAGE_BYTES": nutrition_max_bytes,
        "PRESCRIPTION_REVIEW_ENABLED": prescription_enabled,
        "PRESCRIPTION_UPLOAD_DIR": prescription_upload_dir,
        "PRESCRIPTION_MAX_IMAGE_BYTES": prescription_max_bytes,
        # Retained by default (no auto-delete in this MVP); set 0/unset to keep.
        "NUTRITION_PROVIDER": "none",
        # DR / BCP evidence (G-20). Targets are operator-declared; drill evidence is
        # a recorded restore-drill report produced by `python -m khai_hospital.cli drill-restore`.
        "DR_RPO_MINUTES": _int_setting(overrides, "DR_RPO_MINUTES", "KHAI_DR_RPO_MINUTES"),
        "DR_RTO_MINUTES": _int_setting(overrides, "DR_RTO_MINUTES", "KHAI_DR_RTO_MINUTES"),
        "DR_DRILL_REPORT_PATH": str(overrides.get("DR_DRILL_REPORT_PATH") or os.environ.get("KHAI_DR_DRILL_REPORT_PATH", "")).strip(),
        # Enterprise identity / IGA baseline (G-15/G-17). Flags are planning/config
        # surfaces only; no OIDC/SAML/MFA/SCIM 2.0 federation is implemented here.
        "SSO_ENABLED": _bool_setting(overrides, "SSO_ENABLED", "KHAI_SSO_ENABLED"),
        "SSO_PROVIDER": str(overrides.get("SSO_PROVIDER") or os.environ.get("KHAI_SSO_PROVIDER", "")).strip().lower(),
        "SSO_ISSUER": str(overrides.get("SSO_ISSUER") or os.environ.get("KHAI_SSO_ISSUER", "")).strip(),
        "SSO_CLIENT_ID": str(overrides.get("SSO_CLIENT_ID") or os.environ.get("KHAI_SSO_CLIENT_ID", "")).strip(),
        "SSO_METADATA_URL": str(overrides.get("SSO_METADATA_URL") or os.environ.get("KHAI_SSO_METADATA_URL", "")).strip(),
        "MFA_REQUIRED": _bool_setting(overrides, "MFA_REQUIRED", "KHAI_MFA_REQUIRED"),
        "SCIM_ENABLED": _bool_setting(overrides, "SCIM_ENABLED", "KHAI_SCIM_ENABLED"),
        "SERVICE_IDENTITY_TTL_MINUTES": min(
            1440, max(1, _int_setting(overrides, "SERVICE_IDENTITY_TTL_MINUTES", "KHAI_SERVICE_IDENTITY_TTL_MINUTES") or 60)
        ),
        "IDP_GROUP_ROLE_MAP": group_role_map,
        "IDP_GROUP_SITE_MAP": group_site_map,
        # N-05 observe-only shadow deployment. Strictly read-only against the
        # clinical database; proposals are queued in a separate sandbox DB.
        "SHADOW_MODE": _bool_setting(overrides, "SHADOW_MODE", "KHAI_SHADOW_MODE"),
        "SHADOW_DB_PATH": str(overrides.get("SHADOW_DB_PATH") or os.environ.get("KHAI_SHADOW_DB_PATH", "")).strip()
        or str(data_dir / "khai_shadow.db"),
    }
    cfg.update(overrides)
    cfg["IDP_GROUP_ROLE_MAP"] = group_role_map
    cfg["IDP_GROUP_SITE_MAP"] = group_site_map
    return cfg
