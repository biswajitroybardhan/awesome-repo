"""Cryptography, RBAC, device sync authentication, and hash-chained audit trail."""

from __future__ import annotations

import functools
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

import jwt
from cryptography.fernet import Fernet
from flask import g, jsonify, request

from .db import now_iso

ROLES = {
    "admin",
    "coordinator",
    "clinician",
    "pharmacist",
    "radiologist_mdt",
}

# Staff JWTs are bound to issuer/audience/scope so portal-session JWTs (signed
# with the same application secret) can never be replayed against staff routes.
JWT_ISSUER = "khai-hospital-os"
JWT_AUDIENCE = "khai-hospital-os-staff"
STAFF_TOKEN_SCOPE = "staff_access"

# Memory-hard password hashing for new credentials. Legacy PBKDF2-SHA256 hashes
# remain verifiable and are transparently upgraded on successful login.
SCRYPT_N = 16384
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_DKLEN = 32
PBKDF2_LEGACY_ITERATIONS = 200_000
MAX_PASSWORD_BYTES = 1024
_DUMMY_SALT = b"khai-dummy-salt-16"


class CryptoBox:
    """Symmetric authenticated encryption wrapper (Fernet: AES-128-CBC + HMAC-SHA256)."""

    def __init__(self, key: str):
        self._fernet = Fernet(key.encode("ascii"))

    def encrypt_json(self, obj: Any) -> bytes:
        raw = json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        return self._fernet.encrypt(raw)

    def decrypt_json(self, token: bytes) -> Any:
        raw = self._fernet.decrypt(token)
        return json.loads(raw.decode("utf-8"))

    def encrypt_text(self, text: str) -> bytes:
        return self._fernet.encrypt(text.encode("utf-8"))

    def decrypt_text(self, token: bytes) -> str:
        return self._fernet.decrypt(token).decode("utf-8")


def _password_bytes(password: str) -> bytes | None:
    # Reject (never silently truncate) adversarial oversized password inputs.
    raw = password.encode("utf-8")
    return raw if len(raw) <= MAX_PASSWORD_BYTES else None


def _dummy_password_work(password: str) -> None:
    """Constant-work scrypt path for unknown/malformed hashes to reduce user enumeration."""
    raw = password.encode("utf-8")[:MAX_PASSWORD_BYTES]
    hashlib.scrypt(raw, salt=_DUMMY_SALT, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P, dklen=SCRYPT_DKLEN)


def hash_password(password: str, salt: bytes | None = None) -> str:
    raw = _password_bytes(password)
    if raw is None:
        raise ValueError(f"password exceeds {MAX_PASSWORD_BYTES} bytes")
    if salt is None:
        salt = os.urandom(16)
    dk = hashlib.scrypt(raw, salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P, dklen=SCRYPT_DKLEN)
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${salt.hex()}${dk.hex()}"


def _parse_password_hash(stored: str) -> tuple[str, dict[str, Any]] | None:
    try:
        parts = str(stored or "").split("$")
        if len(parts) == 6 and parts[0] == "scrypt":
            n, r, p = int(parts[1]), int(parts[2]), int(parts[3])
            if not (1024 <= n <= 131072 and 1 <= r <= 16 and 1 <= p <= 4):
                return None
            salt, expected = bytes.fromhex(parts[4]), bytes.fromhex(parts[5])
            if len(salt) < 16 or len(expected) != SCRYPT_DKLEN:
                return None
            return "scrypt", {"n": n, "r": r, "p": p, "salt": salt, "expected": expected}
        if len(parts) == 4 and parts[0] == "pbkdf2_sha256":
            iters = int(parts[1])
            if not (100_000 <= iters <= 1_000_000):
                return None
            salt, expected = bytes.fromhex(parts[2]), bytes.fromhex(parts[3])
            if len(salt) < 16 or len(expected) != 32:
                return None
            return "pbkdf2_sha256", {"iters": iters, "salt": salt, "expected": expected}
    except (TypeError, ValueError):
        return None
    return None


def verify_password(password: str, stored: str) -> bool:
    parsed = _parse_password_hash(stored)
    raw = _password_bytes(password)
    if parsed is None or raw is None:
        _dummy_password_work(password)
        return False
    algo, params = parsed
    if algo == "scrypt":
        actual = hashlib.scrypt(
            raw,
            salt=params["salt"],
            n=params["n"],
            r=params["r"],
            p=params["p"],
            dklen=SCRYPT_DKLEN,
        )
    else:
        actual = hashlib.pbkdf2_hmac("sha256", raw, params["salt"], params["iters"])
    return hmac.compare_digest(actual, params["expected"])


def needs_password_rehash(stored: str) -> bool:
    """True when a valid legacy PBKDF2 hash should be upgraded to scrypt on login."""
    parsed = _parse_password_hash(stored)
    return bool(parsed and parsed[0] == "pbkdf2_sha256")


def sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def issue_jwt(user: dict[str, Any], secret: str, ttl_hours: int = 12) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user["username"],
        "name": user["display_name"],
        "role": user["role"],
        "dept": user.get("department", ""),
        "tv": int(user.get("token_version", 1) or 1),
        "iss": JWT_ISSUER,
        "aud": JWT_AUDIENCE,
        "scope": STAFF_TOKEN_SCOPE,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(hours=ttl_hours)).timestamp()),
        "jti": secrets.token_hex(8),
    }
    return jwt.encode(payload, secret, algorithm="HS256")


def decode_jwt(token: str, secret: str) -> dict[str, Any] | None:
    """Decode a bound, unexpired staff JWT; reject portal or unscoped tokens."""
    try:
        claims = jwt.decode(
            token,
            secret,
            algorithms=["HS256"],
            audience=JWT_AUDIENCE,
            issuer=JWT_ISSUER,
            options={"require": ["sub", "iat", "exp", "iss", "aud", "scope", "tv"]},
        )
        if not isinstance(claims.get("sub"), str) or not claims["sub"].strip():
            return None
        if claims.get("scope") != STAFF_TOKEN_SCOPE:
            return None
        return claims
    except Exception:
        return None


def _compute_audit_hash(
    at: str,
    actor: str,
    role: str,
    action: str,
    resource_type: str,
    resource_id: str,
    region_code: str,
    detail_json: str,
    prev_hash: str,
) -> str:
    payload = "|".join(
        [at, actor, role, action, resource_type, resource_id, region_code, detail_json, prev_hash]
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def append_audit(
    conn: sqlite3.Connection,
    actor: str,
    role: str,
    action: str,
    resource_type: str,
    resource_id: str,
    region_code: str,
    detail: dict[str, Any] | None = None,
) -> str:
    """Append an entry linked cryptographically to the previous audit row."""
    last = conn.execute("SELECT entry_hash FROM audit_log ORDER BY id DESC LIMIT 1").fetchone()
    prev_hash = last["entry_hash"] if last else "GENESIS_00000000000000000000000000000000"
    at = now_iso()
    detail_json = json.dumps(detail or {}, separators=(",", ":"), sort_keys=True, ensure_ascii=False)
    entry_hash = _compute_audit_hash(
        at, actor, role, action, resource_type, resource_id, region_code, detail_json, prev_hash
    )
    conn.execute(
        """INSERT INTO audit_log
           (at, actor, role, action, resource_type, resource_id, region_code, detail_json, prev_hash, entry_hash)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (at, actor, role, action, resource_type, resource_id, region_code, detail_json, prev_hash, entry_hash),
    )
    return entry_hash


def verify_audit_chain(conn: sqlite3.Connection) -> dict[str, Any]:
    """Verify integrity of the entire SHA-256 audit hash chain."""
    rows = conn.execute("SELECT * FROM audit_log ORDER BY id ASC").fetchall()
    expected_prev = "GENESIS_00000000000000000000000000000000"
    for row in rows:
        if row["prev_hash"] != expected_prev:
            return {
                "valid": False,
                "checked": len(rows),
                "broken_at_id": row["id"],
                "reason": "prev_hash mismatch",
            }
        recomputed = _compute_audit_hash(
            row["at"],
            row["actor"],
            row["role"],
            row["action"],
            row["resource_type"],
            row["resource_id"],
            row["region_code"],
            row["detail_json"],
            row["prev_hash"],
        )
        if not hmac.compare_digest(recomputed, row["entry_hash"]):
            return {
                "valid": False,
                "checked": len(rows),
                "broken_at_id": row["id"],
                "reason": "entry_hash mismatch",
            }
        expected_prev = row["entry_hash"]
    return {
        "valid": True,
        "checked": len(rows),
        "head_hash": expected_prev,
    }


def require_roles(*allowed_roles: str) -> Callable:
    """Flask route decorator enforcing JWT auth and strict role-based access control."""

    def decorator(fn: Callable) -> Callable:
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            auth_header = request.headers.get("Authorization", "")
            token = ""
            if auth_header.startswith("Bearer "):
                token = auth_header[7:].strip()
            if not token:
                return jsonify({"error": "unauthorized", "message": "Bearer JWT token required"}), 401
            claims = decode_jwt(token, g.cfg["JWT_SECRET"])
            if not claims:
                return jsonify({"error": "unauthorized", "message": "Invalid or expired token"}), 401
            user = g.db.execute(
                "SELECT username, display_name, role, department, active, token_version FROM users WHERE username = ?",
                (claims.get("sub"),),
            ).fetchone()
            if not user or not user["active"]:
                return jsonify({"error": "unauthorized", "message": "Account inactive or missing"}), 401
            if int(claims["tv"]) != int(user["token_version"] or 1):
                return jsonify({"error": "session_revoked", "message": "Session has been revoked; sign in again"}), 401
            if allowed_roles and user["role"] not in allowed_roles:
                return (
                    jsonify(
                        {
                            "error": "forbidden",
                            "message": f"Role '{user['role']}' is not permitted; requires one of {list(allowed_roles)}",
                        }
                    ),
                    403,
                )
            g.user = dict(user)
            g.service_identity = None
            g.actor = user["username"]
            g.actor_role = user["role"]
            from .tenancy import TenancyError, attach_request_scope

            try:
                g.actor_sites, g.selected_site = attach_request_scope(
                    g.db, user=g.user, requested_site=request.headers.get("X-Site-Code", "")
                )
            except TenancyError as exc:
                return exc.to_response()
            return fn(*args, **kwargs)

        return wrapper

    return decorator


def require_staff_or_service(scope: str, *allowed_roles: str) -> Callable:
    """Allow a human staff JWT (RBAC) OR a scoped, expiring service identity.

    Service identities never populate g.user and can never reach human-only
    endpoints (proposal decisions, sign-off, admin). They are restricted to
    the named non-authoritative scope (currently `agents:run` only).
    """

    def decorator(fn: Callable) -> Callable:
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            auth_header = request.headers.get("Authorization", "")
            if not auth_header.startswith("Bearer "):
                return jsonify({"error": "unauthorized", "message": "Bearer token required"}), 401
            token = auth_header[7:].strip()
            claims = decode_jwt(token, g.cfg["JWT_SECRET"])
            if claims:
                user = g.db.execute(
                    "SELECT username, display_name, role, department, active, token_version FROM users WHERE username = ?",
                    (claims.get("sub"),),
                ).fetchone()
                if not user or not user["active"]:
                    return jsonify({"error": "unauthorized", "message": "Account inactive or missing"}), 401
                if int(claims["tv"]) != int(user["token_version"] or 1):
                    return jsonify({"error": "session_revoked", "message": "Session has been revoked; sign in again"}), 401
                if allowed_roles and user["role"] not in allowed_roles:
                    return (
                        jsonify(
                            {
                                "error": "forbidden",
                                "message": f"Role '{user['role']}' is not permitted; requires one of {list(allowed_roles)}",
                            }
                        ),
                        403,
                    )
                g.user = dict(user)
                g.service_identity = None
                g.actor = user["username"]
                g.actor_role = user["role"]
                from .tenancy import TenancyError, attach_request_scope

                try:
                    g.actor_sites, g.selected_site = attach_request_scope(
                        g.db, user=g.user, requested_site=request.headers.get("X-Site-Code", "")
                    )
                except TenancyError as exc:
                    return exc.to_response()
                return fn(*args, **kwargs)

            from .identity import authenticate_service_token

            svc = authenticate_service_token(g.db, token, scope)
            if not svc:
                return jsonify({"error": "unauthorized", "message": "Invalid, expired, or insufficient-scope token"}), 401
            g.user = None
            g.service_identity = svc
            g.actor = svc["actor"]
            g.actor_role = svc["role"]
            from .tenancy import TenancyError, attach_request_scope

            try:
                g.actor_sites, g.selected_site = attach_request_scope(
                    g.db, service_identity=svc, requested_site=request.headers.get("X-Site-Code", "")
                )
            except TenancyError as exc:
                return exc.to_response()
            return fn(*args, **kwargs)

        return wrapper

    return decorator


def authenticate_sync_device(conn: sqlite3.Connection) -> sqlite3.Row | None:
    """Authenticate a Khai Tracker mobile device using a SHA-256 hashed bearer token."""
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer "):
        return None
    token = header[7:].strip()
    if len(token) < 16 or len(token) > 200:
        return None
    digest = sha256_hex(token)
    row = conn.execute(
        "SELECT token_id, code, device_id, consent_version, consent_at, active "
        "FROM sync_devices WHERE token_digest = ?",
        (digest,),
    ).fetchone()
    if row is None or not row["active"]:
        hmac.compare_digest(digest, "0" * 64)
        return None
    return row
