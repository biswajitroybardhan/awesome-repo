"""ABDM / ABHA Health Information Provider (HIP) adapter — reference implementation.

Scope and honesty
------------------
This module implements the *shape* of the ABDM Health Data Interchange (HIE-CM)
HIP flow against the public NRCeS FHIR R4 baseline:

    care-context discovery -> consent artefact -> data request -> encrypted push

It is **not certified** against the live ABDM sandbox. It deliberately does not
pretend to hold a gateway registration, a HIP ID, a consent-manager signature, or
a sandbox client certificate. Production use requires:

* ABDM sandbox onboarding and gateway/HIP registration,
* JWT/mTLS verification of real gateway callbacks (not the shared dev token),
* validation of the ECDH wire format against the current ABDM sandbox,
* a delivery worker that drains :func:`list_outbox` and retries with backoff,
* a DPDP Act 2023 / DISHA legal review and a clinical-safety review.

Design rules
------------
* No PHI is stored in plaintext in ABDM audit/transfer tables. Consent payloads
  are Fernet-encrypted; encrypted health-data payloads are stored as ciphertext.
* Consent is checked on every data request: status, expiry, date range, and HI
  types. A revoked/expired consent cannot release data.
* Only the minimum resources linked to the requested care contexts are exported.
* Data is pushed one care context per outbox message with a fresh ECDH key pair
  and nonce. This avoids AES-GCM IV reuse when several contexts are requested.
* The module never signs a consent artefact on behalf of the consent manager.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from .db import now_iso
from .interoperability import build_fhir_everything
from .security import append_audit, sha256_hex

ADAPTER_NAME = "khai-abdm-hip"
ADAPTER_VERSION = "0.1.0"
ABDM_SPEC = "ABDM Health Data Interchange 1.0 (NRCeS FHIR IG 6.5 baseline)"

PROFILE_BASE = "https://nrces.in/ndhm/fhir/r4/StructureDefinition"
BUNDLE_PROFILE = f"{PROFILE_BASE}/Bundle"
ABDM_PROFILE_MAP = {
    "Patient": f"{PROFILE_BASE}/Patient",
    "Encounter": f"{PROFILE_BASE}/Encounter",
    "Observation": f"{PROFILE_BASE}/Observation",
    "MedicationRequest": f"{PROFILE_BASE}/MedicationRequest",
    "DiagnosticReport": f"{PROFILE_BASE}/DiagnosticReport",
    "CarePlan": f"{PROFILE_BASE}/CarePlan",
    "Condition": f"{PROFILE_BASE}/Condition",
    "AllergyIntolerance": f"{PROFILE_BASE}/AllergyIntolerance",
    "DocumentReference": f"{PROFILE_BASE}/DocumentReference",
    "Consent": f"{PROFILE_BASE}/Consent",
}

# ABDM HI types -> FHIR resource types that may be exported for that consent.
HI_TYPE_RESOURCES: dict[str, set[str]] = {
    "OPConsultation": {
        "Encounter", "Observation", "MedicationRequest", "MedicationAdministration",
        "MedicationDispense", "DiagnosticReport", "CarePlan", "RiskAssessment",
        "Condition", "AllergyIntolerance",
    },
    "Prescription": {"MedicationRequest", "MedicationDispense", "MedicationAdministration"},
    "DiagnosticReport": {"DiagnosticReport", "Observation"},
    "DischargeSummary": {
        "Encounter", "Observation", "MedicationRequest", "MedicationAdministration",
        "MedicationDispense", "DiagnosticReport", "CarePlan", "RiskAssessment",
        "Condition", "AllergyIntolerance", "DocumentReference",
    },
    "WellnessRecord": {"Observation", "RiskAssessment", "Condition"},
    "HealthDocumentRecord": {"DocumentReference"},
    "ImmunizationRecord": {"Immunization"},
}
ALL_HI_TYPES = tuple(HI_TYPE_RESOURCES)
CLINICAL_RESOURCE_TYPES = set().union(*HI_TYPE_RESOURCES.values())

CURVE = "Curve25519"
CRYPTO_ALG = "ECDH"
NONCE_BYTES = 32
HKDF_SALT_BYTES = 20
GCM_IV_BYTES = 12
DATA_PUSH_MEDIA = "application/fhir+json"

ADDRESS_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{2,}@[a-z]{2,}$")
NUMBER_RE = re.compile(r"^\d{2}-?\d{4}-?\d{4}-?\d{4}$")

DEFAULT_FIXTURES_DIR = Path(__file__).resolve().parent.parent / "conformance" / "abdm"


class AbdmError(ValueError):
    """A safe, caller-facing ABDM adapter error."""

    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code = code
        self.status = status


# ── Small helpers ─────────────────────────────────────────────────────────────


def _pick(data: Any, *path: str, default: Any = None) -> Any:
    cur = data
    for key in path:
        if not isinstance(cur, dict):
            return default
        cur = cur.get(key)
        if cur is None:
            return default
    return cur


def _parse_dt(value: Any) -> datetime | None:
    if value in (None, ""):
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _json_loads(value: Any, default: Any) -> Any:
    try:
        return json.loads(value) if value else default
    except (TypeError, ValueError):
        return default


def _b64decode(value: Any, field: str) -> bytes:
    raw = str(value or "").strip()
    if not raw:
        raise AbdmError("abdm_missing_key_material", f"{field} is required")
    try:
        return base64.b64decode(raw, validate=True)
    except Exception:
        try:
            return base64.b64decode(raw + "=" * (-len(raw) % 4))
        except Exception as exc:  # pragma: no cover - defensive
            raise AbdmError("abdm_invalid_base64", f"{field} is not valid base64") from exc


def _b64encode(value: bytes) -> str:
    return base64.b64encode(value).decode("ascii")


def _mask_abha(normalised: str) -> str:
    if "@" in normalised:
        local, domain = normalised.split("@", 1)
        if len(local) <= 2:
            return f"{'*' * len(local)}@{domain}"
        return f"{local[:2]}***@{domain}"
    digits = re.sub(r"\D", "", normalised)
    return f"**-****-****-{digits[-4:]}" if len(digits) >= 4 else "****"


def normalize_abha(value: Any) -> str:
    """Return a canonical ABHA address or 14-digit ABHA number."""
    raw = str(value or "").strip()
    if not raw:
        raise AbdmError("abdm_invalid_abha", "ABHA address or ABHA number is required")
    lowered = raw.lower()
    if ADDRESS_RE.match(lowered):
        return lowered
    digits = re.sub(r"\D", "", raw)
    if (NUMBER_RE.match(raw) or (len(digits) == 14 and re.fullmatch(r"[\d-]+", raw))):
        return f"{digits[:2]}-{digits[2:6]}-{digits[6:10]}-{digits[10:14]}"
    raise AbdmError(
        "abdm_invalid_abha",
        "Use an ABHA address such as name@sbx or a 14-digit ABHA number such as 12-3456-7890-1234",
    )


def _abha_is_number(normalised: str) -> bool:
    return "@" not in normalised


# ── Patient link ──────────────────────────────────────────────────────────────


def link_patient_abha(
    conn: sqlite3.Connection,
    crypto,
    *,
    code: str,
    abha: str,
    actor: str,
    role: str,
    region_code: str,
) -> dict[str, Any]:
    """Link an ABHA address/number to a patient after checking local consent."""
    code = code.strip().upper()
    patient = conn.execute("SELECT * FROM patients WHERE code = ?", (code,)).fetchone()
    if not patient:
        raise AbdmError("abdm_patient_not_found", f"Patient {code} was not found", 404)

    consent = conn.execute(
        "SELECT id FROM consents WHERE code = ? AND status = 'active' ORDER BY id DESC LIMIT 1",
        (code,),
    ).fetchone()
    if not consent:
        raise AbdmError(
            "abdm_consent_required",
            "An active patient consent is required before linking an ABHA address",
            403,
        )

    normalised = normalize_abha(abha)
    address_hash = sha256_hex(normalised)
    existing = conn.execute(
        "SELECT code FROM abdm_patient_links WHERE abha_address_hash = ?", (address_hash,)
    ).fetchone()
    if existing and existing["code"] != code:
        raise AbdmError(
            "abdm_abha_already_linked",
            "This ABHA address is already linked to a different patient record",
            409,
        )

    ts = now_iso()
    masked = _mask_abha(normalised)
    number_enc = crypto.encrypt_text(normalised) if _abha_is_number(normalised) else None
    number_last4 = re.sub(r"\D", "", normalised)[-4:] if _abha_is_number(normalised) else None
    # A patient has one active ABHA link at a time. Supersede older addresses so a
    # relink cannot leave two discoverable ABHA values pointing at the same record.
    conn.execute(
        "UPDATE abdm_patient_links SET link_status = 'superseded', updated_at = ? "
        "WHERE code = ? AND abha_address_hash != ? AND link_status = 'linked'",
        (ts, code, address_hash),
    )
    conn.execute(
        """INSERT INTO abdm_patient_links
             (code, abha_address_hash, abha_address_enc, abha_address_masked,
              abha_number_enc, abha_number_last4, link_status, consent_id, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, 'linked', ?, ?, ?)
           ON CONFLICT(abha_address_hash) DO UPDATE SET
             code = excluded.code,
             abha_address_enc = excluded.abha_address_enc,
             abha_address_masked = excluded.abha_address_masked,
             abha_number_enc = excluded.abha_number_enc,
             abha_number_last4 = excluded.abha_number_last4,
             link_status = 'linked',
             consent_id = excluded.consent_id,
             updated_at = excluded.updated_at""",
        (
            code, address_hash, crypto.encrypt_text(normalised), masked,
            number_enc, number_last4, consent["id"], ts, ts,
        ),
    )
    append_audit(
        conn,
        actor=actor,
        role=role,
        action="abdm_abha_linked",
        resource_type="patient",
        resource_id=code,
        region_code=region_code,
        detail={"abha_masked": masked, "consent_id": consent["id"]},
    )
    return {"code": code, "abha_masked": masked, "status": "linked"}


def resolve_patient_by_abha(conn: sqlite3.Connection, abha: str) -> dict[str, Any]:
    normalised = normalize_abha(abha)
    link = conn.execute(
        "SELECT * FROM abdm_patient_links WHERE abha_address_hash = ? AND link_status = 'linked'",
        (sha256_hex(normalised),),
    ).fetchone()
    if not link:
        raise AbdmError(
            "abdm_patient_not_found",
            "No patient is linked to this ABHA address in this facility",
            404,
        )
    patient = conn.execute("SELECT * FROM patients WHERE code = ?", (link["code"],)).fetchone()
    if not patient:
        raise AbdmError("abdm_patient_not_found", "Linked patient record is missing", 404)
    return {"link": dict(link), "patient": dict(patient)}


def _abha_for_patient(conn: sqlite3.Connection, crypto, code: str) -> str:
    link = conn.execute(
        "SELECT * FROM abdm_patient_links WHERE code = ? AND link_status = 'linked' ORDER BY id DESC LIMIT 1",
        (code,),
    ).fetchone()
    if not link:
        return ""
    try:
        return crypto.decrypt_text(link["abha_address_enc"])
    except Exception:
        return ""


# ── Care contexts ─────────────────────────────────────────────────────────────


def _care_context_id(code: str, reference: str) -> str:
    return "CC-" + sha256_hex(f"{code}|{reference}")[:24]


def derive_care_contexts(conn: sqlite3.Connection, code: str) -> list[dict[str, Any]]:
    """Derive stable care contexts from data this HIP can actually export."""
    patient = conn.execute("SELECT * FROM patients WHERE code = ?", (code,)).fetchone()
    if not patient:
        raise AbdmError("abdm_patient_not_found", f"Patient {code} was not found", 404)

    contexts: list[dict[str, Any]] = []

    def add(reference: str, display: str, cc_type: str, hi_types: list[str], occurred_at: str | None) -> None:
        contexts.append(
            {
                "care_context_id": _care_context_id(code, reference),
                "reference": reference,
                "display": display[:180],
                "cc_type": cc_type,
                "hi_types": hi_types,
                "occurred_at": occurred_at or now_iso(),
            }
        )

    latest_obs = conn.execute(
        "SELECT MAX(observed_at) AS latest FROM observations WHERE code = ?", (code,)
    ).fetchone()["latest"]
    add(
        f"Patient/{code}",
        f"Outpatient record — {patient['ward_or_clinic']}",
        "OPConsultation",
        ["OPConsultation", "WellnessRecord"],
        latest_obs or patient["updated_at"],
    )

    for order in conn.execute("SELECT * FROM med_orders WHERE code = ? ORDER BY prescribed_at DESC", (code,)).fetchall():
        add(
            f"MedicationRequest/{order['order_uid']}",
            f"Medication — {order['medication_name']} ({order['dose']})",
            "Prescription",
            ["Prescription"],
            order["prescribed_at"],
        )

    for study in conn.execute("SELECT * FROM diagnostic_studies WHERE code = ? ORDER BY ordered_at DESC", (code,)).fetchall():
        add(
            f"DiagnosticReport/{study['study_uid']}",
            f"{study['modality']} — {study['study_type']}",
            "DiagnosticReport",
            ["DiagnosticReport"],
            study["acquired_at"] or study["ordered_at"],
        )

    for proposal in conn.execute("SELECT * FROM agent_proposals WHERE code = ? ORDER BY created_at DESC", (code,)).fetchall():
        add(
            f"CarePlan/{proposal['proposal_uid']}",
            f"Care plan — {proposal['title']}",
            "OPConsultation",
            ["OPConsultation"],
            proposal["created_at"],
        )

    # Keep the newest context per stable ID; the ID is deterministic.
    seen: dict[str, dict[str, Any]] = {}
    for ctx in contexts:
        seen.setdefault(ctx["care_context_id"], ctx)
    return sorted(seen.values(), key=lambda c: c["occurred_at"], reverse=True)


def sync_care_contexts(conn: sqlite3.Connection, code: str) -> list[dict[str, Any]]:
    code = code.strip().upper()
    ts = now_iso()
    for ctx in derive_care_contexts(conn, code):
        conn.execute(
            """INSERT INTO abdm_care_contexts
                 (care_context_id, code, reference, display, cc_type, hi_types_json, occurred_at, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(care_context_id) DO UPDATE SET
                 display = excluded.display,
                 cc_type = excluded.cc_type,
                 hi_types_json = excluded.hi_types_json,
                 occurred_at = excluded.occurred_at""",
            (
                ctx["care_context_id"], code, ctx["reference"], ctx["display"], ctx["cc_type"],
                json.dumps(ctx["hi_types"]), ctx["occurred_at"], ts,
            ),
        )
    return list_care_contexts(conn, code)


def list_care_contexts(conn: sqlite3.Connection, code: str, *, linked_only: bool = False) -> list[dict[str, Any]]:
    sql = "SELECT * FROM abdm_care_contexts WHERE code = ?"
    params: list[Any] = [code.strip().upper()]
    if linked_only:
        sql += " AND linked = 1"
    sql += " ORDER BY occurred_at DESC, id DESC"
    out = []
    for row in conn.execute(sql, tuple(params)).fetchall():
        item = dict(row)
        item["hi_types"] = _json_loads(item.pop("hi_types_json"), [])
        item["linked"] = bool(item["linked"])
        out.append(item)
    return out


def link_care_contexts(
    conn: sqlite3.Connection,
    *,
    code: str,
    care_context_ids: list[str] | None,
    actor: str,
    role: str,
    region_code: str,
) -> list[dict[str, Any]]:
    """Mark discovered care contexts as linked after the consent/link flow."""
    contexts = sync_care_contexts(conn, code)
    wanted = {c.strip() for c in (care_context_ids or []) if c and c.strip()}
    ts = now_iso()
    updated = []
    for ctx in contexts:
        if wanted and ctx["care_context_id"] not in wanted:
            continue
        conn.execute(
            "UPDATE abdm_care_contexts SET linked = 1, linked_at = COALESCE(linked_at, ?) WHERE care_context_id = ?",
            (ts, ctx["care_context_id"]),
        )
        updated.append(ctx)
    append_audit(
        conn,
        actor=actor,
        role=role,
        action="abdm_care_contexts_linked",
        resource_type="patient",
        resource_id=code.strip().upper(),
        region_code=region_code,
        detail={"count": len(updated)},
    )
    return updated


# ── ECDH + AES-256-GCM (ABDM Fidelius-style) ─────────────────────────────────


def generate_key_material() -> dict[str, str]:
    """Generate an X25519 key pair and a 32-byte nonce for one exchange."""
    private = X25519PrivateKey.generate()
    private_raw = private.private_bytes(
        serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption()
    )
    public_raw = private.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    public_der = private.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    return {
        "private_key": _b64encode(private_raw),
        "public_key": _b64encode(public_raw),
        "x509_public_key": _b64encode(public_der),
        "nonce": _b64encode(os.urandom(NONCE_BYTES)),
    }


def _load_private_key(value: Any) -> X25519PrivateKey:
    raw = _b64decode(value, "private key")
    if len(raw) == 32:
        return X25519PrivateKey.from_private_bytes(raw)
    try:
        key = serialization.load_der_private_key(raw, password=None)
    except Exception as exc:
        raise AbdmError("abdm_invalid_key", "Unsupported ECDH private key encoding") from exc
    if not isinstance(key, X25519PrivateKey):
        raise AbdmError("abdm_invalid_key", "Private key is not an X25519 key")
    return key


def _load_public_key(value: Any) -> X25519PublicKey:
    raw = _b64decode(value, "public key")
    candidates = [raw]
    if len(raw) == 33 and raw[0] == 0x04:
        # Some ABDM/Fidelius libraries share an uncompressed point: 0x04 || X.
        candidates.insert(0, raw[1:])
    for candidate in candidates:
        if len(candidate) == 32:
            try:
                return X25519PublicKey.from_public_bytes(candidate)
            except Exception:
                continue
    try:
        key = serialization.load_der_public_key(raw)
    except Exception as exc:
        raise AbdmError("abdm_invalid_key", "Unsupported ECDH public key encoding") from exc
    if not isinstance(key, X25519PublicKey):
        raise AbdmError("abdm_invalid_key", "Public key is not an X25519 key")
    return key


def _derive_session_key(shared_secret: bytes, requester_nonce: bytes, sender_nonce: bytes) -> tuple[bytes, bytes]:
    if len(requester_nonce) != NONCE_BYTES or len(sender_nonce) != NONCE_BYTES:
        raise AbdmError("abdm_invalid_nonce", "ABDM nonces must be exactly 32 bytes")
    xored = bytes(a ^ b for a, b in zip(requester_nonce, sender_nonce))
    salt = xored[:HKDF_SALT_BYTES]
    iv = xored[-GCM_IV_BYTES:]
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=salt, info=b"").derive(shared_secret)
    return key, iv


def encrypt_bundle_for_transfer(
    plaintext: bytes,
    receiver_public_key: Any,
    receiver_nonce: Any,
    *,
    sender_material: dict[str, str] | None = None,
    expiry_hours: int = 24,
) -> dict[str, Any]:
    """Encrypt a FHIR bundle for an HIU using ABDM's ECDH + HKDF + AES-GCM flow.

    The wire format follows the public Fidelius guidance: X25519 shared secret,
    HKDF-SHA256 with the first 20 XOR'd-nonce bytes as salt, AES-256-GCM with the
    last 12 XOR'd-nonce bytes as IV. The exact BouncyCastle explicit-parameter
    encoding must still be validated against the current sandbox.
    """
    sender = sender_material or generate_key_material()
    private = _load_private_key(sender["private_key"])
    receiver_pub = _load_public_key(receiver_public_key)
    receiver_nonce_bytes = _b64decode(receiver_nonce, "receiver nonce")
    sender_nonce_bytes = _b64decode(sender["nonce"], "sender nonce")

    shared = private.exchange(receiver_pub)
    key, iv = _derive_session_key(shared, receiver_nonce_bytes, sender_nonce_bytes)
    ciphertext = AESGCM(key).encrypt(iv, plaintext, None)

    expiry = _iso(datetime.now(timezone.utc) + timedelta(hours=max(1, expiry_hours)))
    return {
        "encrypted_data": _b64encode(ciphertext),
        "checksum": "sha256:" + hashlib.sha256(plaintext).hexdigest(),
        "key_material": {
            "cryptoAlg": CRYPTO_ALG,
            "curve": CURVE,
            "dhPublicKey": {
                "keyValue": sender["x509_public_key"],
                "expiry": expiry,
                "parameters": CURVE,
            },
            "nonce": sender["nonce"],
        },
        "sender_public_key": sender["x509_public_key"],
        "sender_nonce": sender["nonce"],
        "receiver_nonce": _b64encode(receiver_nonce_bytes),
        "cipher": "AES-256-GCM",
        "kdf": "HKDF-SHA256",
    }


def decrypt_bundle_from_transfer(
    encrypted_data: Any,
    receiver_private_key: Any,
    sender_public_key: Any,
    receiver_nonce: Any,
    sender_nonce: Any,
) -> bytes:
    """Decrypt a pushed bundle (used by conformance tests and HIU-side checks)."""
    private = _load_private_key(receiver_private_key)
    sender_pub = _load_public_key(sender_public_key)
    shared = private.exchange(sender_pub)
    key, iv = _derive_session_key(
        shared,
        _b64decode(receiver_nonce, "receiver nonce"),
        _b64decode(sender_nonce, "sender nonce"),
    )
    try:
        return AESGCM(key).decrypt(iv, _b64decode(encrypted_data, "encrypted data"), None)
    except Exception as exc:
        raise AbdmError("abdm_decryption_failed", "Encrypted payload could not be decrypted") from exc


# ── Consent artefacts ─────────────────────────────────────────────────────────


def _consent_payload(payload: dict[str, Any]) -> dict[str, Any]:
    consent = payload.get("consent") if isinstance(payload.get("consent"), dict) else payload
    return consent or {}


def handle_consent_init(
    conn: sqlite3.Connection,
    crypto,
    payload: dict[str, Any],
    *,
    actor: str,
    role: str,
    region_code: str,
) -> dict[str, Any]:
    """Process an HIE-CM consent initiation callback and return the HIP ack."""
    request_id = str(payload.get("requestId") or _pick(payload, "resp", "requestId", default=""))
    consent_id = str(payload.get("consentId") or _pick(payload, "consent", "consentId", default="") or "")
    transaction_id = str(payload.get("transactionId") or f"TX-{uuid.uuid4().hex[:12].upper()}")
    timestamp = payload.get("timestamp") or now_iso()
    consent = _consent_payload(payload)
    abha = (
        _pick(consent, "patient", "id", default="")
        or _pick(consent, "patientId", default="")
        or _pick(payload, "patient", "id", default="")
    )
    purpose = consent.get("purpose") if isinstance(consent.get("purpose"), dict) else {}
    permission = consent.get("permission") if isinstance(consent.get("permission"), dict) else {}
    date_range = permission.get("dateRange") if isinstance(permission.get("dateRange"), dict) else {}
    hi_types = consent.get("hiTypes") or []

    if not consent_id:
        consent_id = f"CONSENT-{uuid.uuid4().hex[:12].upper()}"
    if not request_id:
        request_id = f"REQ-{uuid.uuid4().hex[:8].upper()}"

    try:
        resolved = resolve_patient_by_abha(conn, str(abha))
        code = resolved["patient"]["code"]
    except AbdmError as exc:
        record_transaction(
            conn, crypto,
            transaction_id=transaction_id, request_id=request_id, action="consent_init",
            direction="inbound", status="denied", summary=str(exc), payload=payload,
        )
        append_audit(
            conn, actor=actor, role=role, action="abdm_consent_denied",
            resource_type="abdm_consent", resource_id=consent_id, region_code=region_code,
            detail={"reason": exc.code},
        )
        return {
            "consentId": consent_id,
            "requestId": request_id,
            "timestamp": now_iso(),
            "error": {"code": exc.code, "message": str(exc)},
            "acknowledgement": {"status": "DENIED"},
            "resp": {"requestId": request_id},
        }

    expiry_at = permission.get("dataEraseAt") or None
    signature = str(payload.get("signature") or "")
    signature_status = "provided" if signature else "sandbox_unsigned"
    ts = now_iso()
    conn.execute(
        """INSERT INTO abdm_consents
             (consent_id, code, status, purpose_code, purpose_text, hi_types_json,
              date_from, date_to, expiry_at, access_mode, consent_manager,
              signature, signature_status, granted_at, raw_enc)
           VALUES (?, ?, 'GRANTED', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(consent_id) DO UPDATE SET
             status = 'GRANTED',
             purpose_code = excluded.purpose_code,
             purpose_text = excluded.purpose_text,
             hi_types_json = excluded.hi_types_json,
             date_from = excluded.date_from,
             date_to = excluded.date_to,
             expiry_at = excluded.expiry_at,
             access_mode = excluded.access_mode,
             signature = excluded.signature,
             signature_status = excluded.signature_status,
             granted_at = excluded.granted_at,
             raw_enc = excluded.raw_enc""",
        (
            consent_id, code,
            str(purpose.get("code") or "CAREMGT"),
            str(purpose.get("text") or "Care Management"),
            json.dumps(hi_types),
            date_range.get("from"), date_range.get("to"), expiry_at,
            str(permission.get("accessMode") or "VIEW"),
            str(payload.get("consentManager") or "ABDM-HIE-CM"),
            signature, signature_status, ts, crypto.encrypt_json(payload),
        ),
    )
    record_transaction(
        conn, crypto,
        transaction_id=transaction_id, request_id=request_id, action="consent_init",
        direction="inbound", status="granted", consent_id=consent_id, code=code,
        summary=f"Consent granted for {len(hi_types)} HI type(s)", payload=payload,
    )
    append_audit(
        conn, actor=actor, role=role, action="abdm_consent_granted",
        resource_type="abdm_consent", resource_id=consent_id, region_code=region_code,
        detail={"code": code, "hi_types": hi_types, "signature_status": signature_status},
    )
    return {
        "consentId": consent_id,
        "requestId": request_id,
        "timestamp": now_iso(),
        "consentArtefact": {
            "consentId": consent_id,
            "status": "GRANTED",
            "signatureStatus": signature_status,
        },
        "acknowledgement": {"status": "GRANTED"},
        "resp": {"requestId": request_id},
    }


def handle_consent_notify(
    conn: sqlite3.Connection,
    crypto,
    payload: dict[str, Any],
    *,
    actor: str,
    role: str,
    region_code: str,
) -> dict[str, Any]:
    request_id = str(payload.get("requestId") or _pick(payload, "resp", "requestId", default=""))
    transaction_id = str(payload.get("transactionId") or f"TX-{uuid.uuid4().hex[:12].upper()}")
    notification = payload.get("notification") if isinstance(payload.get("notification"), dict) else {}
    consent_id = str(
        notification.get("consentId") or payload.get("consentId") or ""
    )
    status = str(notification.get("status") or payload.get("status") or "OK").upper()
    if not request_id:
        request_id = f"REQ-{uuid.uuid4().hex[:8].upper()}"

    if consent_id and status in {"GRANTED", "REVOKED", "EXPIRED", "DENIED"}:
        row = conn.execute("SELECT * FROM abdm_consents WHERE consent_id = ?", (consent_id,)).fetchone()
        if row:
            conn.execute(
                "UPDATE abdm_consents SET status = ?, revoked_at = ? WHERE consent_id = ?",
                (status, now_iso() if status in {"REVOKED", "EXPIRED", "DENIED"} else None, consent_id),
            )
            if status != "GRANTED":
                conn.execute(
                    "UPDATE abdm_care_contexts SET linked = 0 WHERE code = ?", (row["code"],)
                )
            append_audit(
                conn, actor=actor, role=role, action=f"abdm_consent_{status.lower()}",
                resource_type="abdm_consent", resource_id=consent_id, region_code=region_code,
                detail={"status": status},
            )

    record_transaction(
        conn, crypto,
        transaction_id=transaction_id, request_id=request_id, action="consent_notify",
        direction="inbound", status=status.lower(), consent_id=consent_id or None,
        summary=f"Consent notification: {status}", payload=payload,
    )
    return {
        "requestId": request_id,
        "timestamp": now_iso(),
        "acknowledgement": {"status": "OK"},
        "resp": {"requestId": request_id},
    }


def validate_consent(
    conn: sqlite3.Connection,
    *,
    consent_id: str,
    date_from: str | None = None,
    date_to: str | None = None,
    hi_types: list[str] | None = None,
    code: str | None = None,
) -> dict[str, Any]:
    """Validate an ABDM consent artefact against a data request."""
    row = conn.execute("SELECT * FROM abdm_consents WHERE consent_id = ?", (consent_id,)).fetchone()
    if not row:
        raise AbdmError("abdm_consent_not_found", "Consent artefact was not found", 403)
    if row["status"] != "GRANTED":
        raise AbdmError(
            "abdm_consent_not_active",
            f"Consent is {row['status'].lower()}; data cannot be released",
            403,
        )
    expiry = _parse_dt(row["expiry_at"])
    if expiry and expiry < datetime.now(timezone.utc):
        raise AbdmError("abdm_consent_expired", "Consent artefact has expired", 403)
    if code and row["code"] != code.strip().upper():
        raise AbdmError("abdm_consent_patient_mismatch", "Consent is for a different patient", 403)

    consent_from = _parse_dt(row["date_from"])
    consent_to = _parse_dt(row["date_to"])
    req_from = _parse_dt(date_from) if date_from else consent_from
    req_to = _parse_dt(date_to) if date_to else consent_to
    if req_from and req_to and req_from > req_to:
        raise AbdmError("abdm_invalid_date_range", "Requested 'from' date is after 'to' date")
    if consent_from and req_from and req_from < consent_from:
        raise AbdmError(
            "abdm_date_range_outside_consent",
            "Requested date range starts before the consent grant",
            403,
        )
    if consent_to and req_to and req_to > consent_to:
        raise AbdmError(
            "abdm_date_range_outside_consent",
            "Requested date range ends after the consent grant",
            403,
        )

    allowed_hi = set(_json_loads(row["hi_types_json"], []))
    requested_hi = {h for h in (hi_types or []) if h}
    if allowed_hi and requested_hi:
        extra = requested_hi - allowed_hi
        if extra:
            raise AbdmError(
                "abdm_hi_type_not_consented",
                f"Consent does not cover: {', '.join(sorted(extra))}",
                403,
            )
    return dict(row)


# ── FHIR bundle for ABDM ─────────────────────────────────────────────────────


def _allowed_resource_types(hi_types: list[str] | None) -> set[str] | None:
    if not hi_types:
        return None
    allowed = {"Patient"}
    for hi_type in hi_types:
        allowed |= HI_TYPE_RESOURCES.get(str(hi_type), set())
    return allowed


def _resource_date(resource: dict[str, Any]) -> datetime | None:
    rtype = resource.get("resourceType")
    candidates: list[Any] = []
    if rtype == "Observation":
        candidates = [resource.get("effectiveDateTime"), resource.get("effectivePeriod")]
    elif rtype == "MedicationRequest":
        candidates = [resource.get("authoredOn")]
    elif rtype == "MedicationAdministration":
        candidates = [resource.get("effectiveDateTime")]
    elif rtype == "MedicationDispense":
        candidates = [resource.get("whenHandedOver"), resource.get("whenPrepared")]
    elif rtype == "DiagnosticReport":
        candidates = [resource.get("issued"), resource.get("effectiveDateTime")]
    elif rtype in {"CarePlan", "Encounter"}:
        candidates = [resource.get("period"), resource.get("created")]
    elif rtype == "RiskAssessment":
        candidates = [resource.get("occurrenceDateTime")]
    elif rtype == "Consent":
        candidates = [resource.get("dateTime")]
    for candidate in candidates:
        if isinstance(candidate, dict):
            for key in ("start", "end"):
                dt = _parse_dt(candidate.get(key))
                if dt:
                    return dt
        else:
            dt = _parse_dt(candidate)
            if dt:
                return dt
    return None


def _in_range(resource: dict[str, Any], date_from: datetime | None, date_to: datetime | None) -> bool:
    if not date_from and not date_to:
        return True
    dt = _resource_date(resource)
    if not dt:
        return True
    if date_from and dt < date_from:
        return False
    if date_to and dt > date_to:
        return False
    return True


def _context_in_range(
    context: dict[str, Any], date_from: datetime | None, date_to: datetime | None
) -> bool:
    return _in_range(
        {"resourceType": "Encounter", "period": {"start": context.get("occurred_at")}},
        date_from,
        date_to,
    )


def _ensure_abdm_profile(resource: dict[str, Any]) -> None:
    url = ABDM_PROFILE_MAP.get(resource.get("resourceType", ""))
    if not url:
        return
    meta = resource.setdefault("meta", {})
    profiles = meta.setdefault("profile", [])
    if url not in profiles:
        profiles.insert(0, url)


def _resource_matches_context(resource: dict[str, Any], code: str, refs: set[str]) -> bool:
    rtype = resource.get("resourceType")
    rid = resource.get("id")
    if f"{rtype}/{rid}" in refs:
        return True
    if f"Patient/{code}" in refs and rtype in {
        "Observation", "RiskAssessment", "Condition", "AllergyIntolerance",
    }:
        return True
    for ref in refs:
        if ref.startswith("MedicationRequest/") and rtype in {"MedicationAdministration", "MedicationDispense"}:
            payload = json.dumps(resource)
            if ref in payload:
                return True
        if ref.startswith("DiagnosticReport/") and rtype == "Observation":
            if ref in json.dumps(resource):
                return True
    return False


def _encounter_for_context(code: str, context: dict[str, Any]) -> dict[str, Any]:
    occurred = context.get("occurred_at") or now_iso()
    return {
        "resourceType": "Encounter",
        "id": f"enc-{context['care_context_id'].lower()}",
        "meta": {"profile": [ABDM_PROFILE_MAP["Encounter"]]},
        "identifier": [
            {
                "system": "https://khai.hospital/fhir/care-context",
                "value": context["care_context_id"],
            }
        ],
        "status": "finished",
        "class": {
            "system": "http://terminology.hl7.org/CodeSystem/v3-ActCode",
            "code": "AMB",
            "display": "ambulatory",
        },
        "subject": {"reference": f"Patient/{code}"},
        "period": {"start": occurred, "end": occurred},
        "serviceProvider": {"display": "KHAI Hospital OS"},
    }


def build_abdm_bundle(
    conn: sqlite3.Connection,
    code: str,
    crypto,
    *,
    consent_id: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    hi_types: list[str] | None = None,
    care_context_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Build a minimum-necessary ABDM/NRCeS-aligned FHIR R4 collection bundle."""
    code = code.strip().upper()
    everything = build_fhir_everything(conn, code)
    all_contexts = sync_care_contexts(conn, code)
    by_id = {c["care_context_id"]: c for c in all_contexts}
    if care_context_ids:
        selected = [by_id[c] for c in care_context_ids if c in by_id]
        if not selected:
            raise AbdmError("abdm_care_context_not_found", "No requested care context belongs to this patient", 404)
    else:
        selected = all_contexts

    refs = {c["reference"] for c in selected}
    allowed = _allowed_resource_types(hi_types)
    df = _parse_dt(date_from)
    dt = _parse_dt(date_to)

    resources: list[dict[str, Any]] = []
    patient_resource: dict[str, Any] | None = None
    for entry in everything.get("entry", []):
        resource = entry.get("resource") or {}
        rtype = resource.get("resourceType")
        if rtype == "Patient":
            patient_resource = resource
            continue
        if rtype in {"Provenance", "Consent"}:
            continue
        if allowed is not None and rtype not in allowed:
            continue
        if not _in_range(resource, df, dt):
            continue
        if care_context_ids and not _resource_matches_context(resource, code, refs):
            continue
        resources.append(resource)

    if patient_resource is None:
        patient_resource = {"resourceType": "Patient", "id": code}

    abha = _abha_for_patient(conn, crypto, code)
    identifiers = [
        {"system": "https://khai.hospital/participant-code", "value": code},
    ]
    if abha:
        identifiers.insert(0, {"system": "https://healthid.ndhm.gov.in", "value": abha})
    patient_resource["identifier"] = identifiers
    if not patient_resource.get("name"):
        patient_resource["name"] = [{"text": code}]
    _ensure_abdm_profile(patient_resource)

    # Add an Encounter per selected context when the consent covers consultation
    # data. ABDM OPConsultation bundles are easier to reconcile with an Encounter.
    include_encounter = allowed is None or "Encounter" in allowed
    existing_ids = {r.get("id") for r in resources if r.get("resourceType") == "Encounter"}
    if include_encounter:
        for context in selected:
            enc = _encounter_for_context(code, context)
            if enc["id"] not in existing_ids:
                resources.insert(0, enc)
                existing_ids.add(enc["id"])

    for resource in resources:
        _ensure_abdm_profile(resource)

    entries = [
        {
            "fullUrl": f"urn:uuid:{r.get('resourceType', 'Resource')}-{r.get('id', uuid.uuid4().hex[:8])}",
            "resource": r,
        }
        for r in [patient_resource, *resources]
    ]
    return {
        "resourceType": "Bundle",
        "id": f"abdm-{uuid.uuid4().hex[:12]}",
        "meta": {"profile": [BUNDLE_PROFILE]},
        "identifier": {
            "system": "https://abdm.gov.in/consent",
            "value": consent_id or "KHAI-SANDBOX",
        },
        "type": "collection",
        "timestamp": now_iso(),
        "total": len(entries),
        "entry": entries,
    }


# ── Discovery / data request ─────────────────────────────────────────────────


def handle_discover(
    conn: sqlite3.Connection,
    crypto,
    payload: dict[str, Any],
    *,
    actor: str,
    role: str,
    region_code: str,
) -> dict[str, Any]:
    request_id = str(payload.get("requestId") or _pick(payload, "resp", "requestId", default=""))
    transaction_id = str(payload.get("transactionId") or f"TX-{uuid.uuid4().hex[:12].upper()}")
    if not request_id:
        request_id = f"REQ-{uuid.uuid4().hex[:8].upper()}"
    abha = (
        _pick(payload, "patient", "id", default="")
        or payload.get("patientId")
        or payload.get("abhaAddress")
        or ""
    )
    try:
        resolved = resolve_patient_by_abha(conn, str(abha))
        patient = resolved["patient"]
        contexts = sync_care_contexts(conn, patient["code"])
        body = {
            "requestId": request_id,
            "timestamp": now_iso(),
            "transactionId": transaction_id,
            "patient": {
                "referenceNumber": patient["code"],
                "display": patient["code"],
                "careContexts": [
                    {"referenceNumber": c["care_context_id"], "display": c["display"]}
                    for c in contexts
                ],
                "matchedBy": ["ABHA_ADDRESS"],
            },
            "resp": {"requestId": request_id},
        }
        status = "success"
        summary = f"{len(contexts)} care context(s) discovered"
    except AbdmError as exc:
        body = {
            "requestId": request_id,
            "timestamp": now_iso(),
            "transactionId": transaction_id,
            "error": {"code": exc.code, "message": str(exc)},
            "resp": {"requestId": request_id},
        }
        status = "error"
        summary = str(exc)

    record_transaction(
        conn, crypto,
        transaction_id=transaction_id, request_id=request_id, action="discover",
        direction="inbound", status=status, summary=summary, payload=payload,
    )
    append_audit(
        conn, actor=actor, role=role, action="abdm_discover_served",
        resource_type="abdm_care_context", resource_id=transaction_id,
        region_code=region_code, detail={"status": status},
    )
    return body


def _extract_requested_contexts(hi_request: dict[str, Any]) -> list[str]:
    raw = hi_request.get("careContexts") or hi_request.get("care_contexts") or []
    out: list[str] = []
    for item in raw:
        if isinstance(item, str):
            out.append(item)
        elif isinstance(item, dict):
            ref = item.get("careContextReference") or item.get("care_context_id") or item.get("referenceNumber")
            if ref:
                out.append(str(ref))
    return out


def _extract_key_material(payload: dict[str, Any], hi_request: dict[str, Any]) -> dict[str, Any]:
    material = hi_request.get("keyMaterial") or hi_request.get("key_material") or payload.get("keyMaterial")
    if not isinstance(material, dict):
        raise AbdmError("abdm_key_material_required", "HIU key material is required for encryption")
    dh = material.get("dhPublicKey") or material.get("dh_public_key") or {}
    if not isinstance(dh, dict):
        raise AbdmError("abdm_key_material_required", "HIU DH public key is required")
    public_key = dh.get("keyValue") or dh.get("key_value") or dh.get("publicKey")
    nonce = material.get("nonce") or dh.get("nonce")
    if not public_key or not nonce:
        raise AbdmError("abdm_key_material_required", "HIU public key and nonce are required")
    return {"public_key": public_key, "nonce": nonce, "raw": material}


def handle_data_request(
    conn: sqlite3.Connection,
    crypto,
    payload: dict[str, Any],
    *,
    actor: str,
    role: str,
    region_code: str,
) -> dict[str, Any]:
    """Validate consent, build encrypted care-context pushes, and queue delivery."""
    transaction_id = str(payload.get("transactionId") or f"TX-{uuid.uuid4().hex[:12].upper()}")
    request_id = str(payload.get("requestId") or _pick(payload, "resp", "requestId", default=""))
    if not request_id:
        request_id = f"REQ-{uuid.uuid4().hex[:8].upper()}"
    hi_request = payload.get("hiRequest") if isinstance(payload.get("hiRequest"), dict) else {}
    consent_id = str(
        _pick(hi_request, "consent", "id", default="")
        or payload.get("consentId")
        or _pick(payload, "consent", "id", default="")
    )
    date_range = hi_request.get("dateRange") if isinstance(hi_request.get("dateRange"), dict) else {}
    date_from = date_range.get("from") or payload.get("dateFrom")
    date_to = date_range.get("to") or payload.get("dateTo")
    data_push_url = str(
        hi_request.get("dataPushUrl") or payload.get("dataPushUrl") or "about:abdm-data-push-unconfigured"
    )
    if not consent_id:
        raise AbdmError("abdm_consent_required", "Consent ID is required for a data request", 403)

    consent = validate_consent(
        conn, consent_id=consent_id, date_from=date_from, date_to=date_to
    )
    code = consent["code"]
    consent_hi = _json_loads(consent["hi_types_json"], [])
    requested_hi = hi_request.get("hiTypes") or payload.get("hiTypes") or []
    if consent_hi and requested_hi:
        validate_consent(
            conn, consent_id=consent_id, date_from=date_from, date_to=date_to,
            hi_types=[str(h) for h in requested_hi], code=code,
        )
    hi_types = [str(h) for h in (requested_hi or consent_hi)]

    # When the HIU omits a bound, the consent's own range is the release window.
    # Without this, an omitted dateRange would bypass the consent date filter.
    effective_from = date_from or consent["date_from"]
    effective_to = date_to or consent["date_to"]
    window_from = _parse_dt(effective_from)
    window_to = _parse_dt(effective_to)

    key = _extract_key_material(payload, hi_request)
    requested_contexts = _extract_requested_contexts(hi_request)
    all_contexts = sync_care_contexts(conn, code)
    if requested_contexts:
        requested_set = set(requested_contexts)
        selected = [c for c in all_contexts if c["care_context_id"] in requested_set]
        if not selected:
            raise AbdmError(
                "abdm_care_context_not_found",
                "None of the requested care contexts belong to this patient",
                404,
            )
        outside = [c for c in selected if not _context_in_range(c, window_from, window_to)]
        if outside:
            raise AbdmError(
                "abdm_care_context_outside_consent",
                "A requested care context falls outside the consent date range",
                403,
            )
    else:
        selected = [c for c in all_contexts if _context_in_range(c, window_from, window_to)]
        if not selected:
            raise AbdmError(
                "abdm_no_data_in_range",
                "No care contexts fall inside the consent date range",
                404,
            )

    ts = now_iso()
    pushes: list[dict[str, Any]] = []
    for index, context in enumerate(selected, start=1):
        bundle = build_abdm_bundle(
            conn, code, crypto,
            consent_id=consent_id,
            date_from=effective_from,
            date_to=effective_to,
            hi_types=hi_types,
            care_context_ids=[context["care_context_id"]],
        )
        plaintext = json.dumps(bundle, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        encrypted = encrypt_bundle_for_transfer(plaintext, key["public_key"], key["nonce"])
        transfer_id = f"TRF-{uuid.uuid4().hex[:12].upper()}"
        conn.execute(
            """INSERT INTO abdm_data_transfers
                 (transfer_id, transaction_id, consent_id, code, care_context_id, status,
                  checksum, resource_count, sender_public_key, sender_nonce, created_at)
               VALUES (?, ?, ?, ?, ?, 'prepared', ?, ?, ?, ?, ?)""",
            (
                transfer_id, transaction_id, consent_id, code, context["care_context_id"],
                encrypted["checksum"], bundle["total"], encrypted["sender_public_key"],
                encrypted["sender_nonce"], ts,
            ),
        )
        push_body = {
            "transactionId": transaction_id,
            "entries": [
                {
                    "careContextReference": context["care_context_id"],
                    "content": encrypted["encrypted_data"],
                    "media": DATA_PUSH_MEDIA,
                    "checksum": encrypted["checksum"],
                }
            ],
            "keyMaterial": encrypted["key_material"],
            "pageNumber": index,
            "pageCount": len(selected),
        }
        message_id = queue_outbox(
            conn,
            transaction_id=transaction_id,
            endpoint=data_push_url,
            action="data_push",
            payload=push_body,
        )
        pushes.append(
            {
                "transferId": transfer_id,
                "careContextReference": context["care_context_id"],
                "resourceCount": bundle["total"],
                "checksum": encrypted["checksum"],
                "outboxMessageId": message_id,
                "pageNumber": index,
                "pageCount": len(selected),
            }
        )

    record_transaction(
        conn, crypto,
        transaction_id=transaction_id, request_id=request_id, action="data_request",
        direction="inbound", status="queued", consent_id=consent_id, code=code,
        summary=f"{len(pushes)} encrypted care-context push(es) queued", payload=payload,
    )
    append_audit(
        conn, actor=actor, role=role, action="abdm_data_transferred",
        resource_type="abdm_data_transfer", resource_id=transaction_id,
        region_code=region_code,
        detail={"consent_id": consent_id, "pushes": len(pushes)},
    )
    return {
        "transactionId": transaction_id,
        "requestId": request_id,
        "timestamp": now_iso(),
        "hiRequest": {
            "consent": {"id": consent_id},
            "transactionId": transaction_id,
            "sessionStatus": "QUEUED",
        },
        "delivery": {
            "mode": "outbox",
            "queued": len(pushes),
            "endpoint": data_push_url,
        },
        "transfers": pushes,
        "resp": {"requestId": request_id},
    }


# ── Transactions and outbox ──────────────────────────────────────────────────


def record_transaction(
    conn: sqlite3.Connection,
    crypto,
    *,
    transaction_id: str,
    request_id: str,
    action: str,
    direction: str,
    status: str,
    consent_id: str | None = None,
    code: str | None = None,
    summary: str = "",
    payload: dict[str, Any] | None = None,
) -> None:
    ts = now_iso()
    payload_enc = crypto.encrypt_json(payload) if payload is not None else None
    conn.execute(
        """INSERT INTO abdm_transactions
             (transaction_id, request_id, action, direction, status, consent_id, code,
              summary, payload_enc, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(transaction_id) DO UPDATE SET
             request_id = excluded.request_id,
             action = excluded.action,
             direction = excluded.direction,
             status = excluded.status,
             consent_id = excluded.consent_id,
             code = excluded.code,
             summary = excluded.summary,
             payload_enc = COALESCE(excluded.payload_enc, abdm_transactions.payload_enc),
             updated_at = excluded.updated_at""",
        (
            transaction_id, request_id, action, direction, status, consent_id, code,
            summary[:500], payload_enc, ts, ts,
        ),
    )


def queue_outbox(
    conn: sqlite3.Connection,
    *,
    transaction_id: str,
    endpoint: str,
    action: str,
    payload: dict[str, Any],
) -> str:
    message_id = f"ABDM-MSG-{uuid.uuid4().hex[:16].upper()}"
    conn.execute(
        """INSERT INTO abdm_outbox
             (message_id, transaction_id, endpoint, action, payload_json, status, created_at)
           VALUES (?, ?, ?, ?, ?, 'queued', ?)""",
        (
            message_id, transaction_id, endpoint, action,
            json.dumps(payload, separators=(",", ":")), now_iso(),
        ),
    )
    return message_id


def list_outbox(conn: sqlite3.Connection, *, status: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
    sql = "SELECT * FROM abdm_outbox"
    params: list[Any] = []
    if status:
        sql += " WHERE status = ?"
        params.append(status)
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(max(1, min(limit, 500)))
    out = []
    for row in conn.execute(sql, tuple(params)).fetchall():
        item = dict(row)
        item["payload"] = _json_loads(item.pop("payload_json"), {})
        out.append(item)
    return out


def mark_outbox_sent(conn: sqlite3.Connection, message_id: str, *, success: bool = True, error: str = "") -> dict[str, Any]:
    row = conn.execute("SELECT * FROM abdm_outbox WHERE message_id = ?", (message_id,)).fetchone()
    if not row:
        raise AbdmError("abdm_outbox_not_found", "Outbox message was not found", 404)
    ts = now_iso()
    status = "sent" if success else "failed"
    conn.execute(
        "UPDATE abdm_outbox SET status = ?, attempts = attempts + 1, sent_at = ?, last_error = ? WHERE message_id = ?",
        (status, ts if success else None, error[:500], message_id),
    )
    if success:
        conn.execute(
            "UPDATE abdm_data_transfers SET status = 'pushed', pushed_at = ? WHERE transaction_id = ? AND status = 'prepared'",
            (ts, row["transaction_id"]),
        )
        conn.execute(
            "UPDATE abdm_transactions SET status = 'transferred', updated_at = ? WHERE transaction_id = ?",
            (ts, row["transaction_id"]),
        )
    return {"message_id": message_id, "status": status, "transaction_id": row["transaction_id"]}


# ── Status and conformance ───────────────────────────────────────────────────


_COUNT_TABLES = {
    "abdm_identities", "abdm_patient_links", "abdm_consents", "abdm_care_contexts",
    "abdm_transactions", "abdm_data_transfers", "abdm_fetch_events", "abdm_outbox",
}

def _count(conn: sqlite3.Connection, table: str, where: str = "", params: tuple[Any, ...] = ()) -> int:
    if table not in _COUNT_TABLES:
        raise ValueError("unsupported_table")
    row = conn.execute(f"SELECT COUNT(*) AS c FROM {table} {where}", params).fetchone()
    return int(row["c"]) if row else 0


def adapter_status(conn: sqlite3.Connection, cfg: dict[str, Any]) -> dict[str, Any]:
    return {
        "adapter": ADAPTER_NAME,
        "version": ADAPTER_VERSION,
        "spec": ABDM_SPEC,
        "environment": str(cfg.get("ABDM_ENV") or "sandbox").lower(),
        "hip_id": str(cfg.get("ABDM_HIP_ID") or "UNCONFIGURED"),
        "enabled": bool(cfg.get("ABDM_ENABLED", False)),
        "callback_auth": "shared-token" if cfg.get("ABDM_CALLBACK_TOKEN") else "staff-jwt-dev-only",
        "capabilities": [
            "hip:care-context-discover",
            "hip:care-context-link",
            "hip:consent-init",
            "hip:consent-notify",
            "hip:data-request",
            "fhir:r4:nrces-baseline",
            "crypto:ecdh-curve25519",
            "crypto:aes-256-gcm",
        ],
        "counts": {
            "linked_patients": _count(conn, "abdm_patient_links", "WHERE link_status = 'linked'"),
            "care_contexts": _count(conn, "abdm_care_contexts"),
            "active_consents": _count(conn, "abdm_consents", "WHERE status = 'GRANTED'"),
            "transactions": _count(conn, "abdm_transactions"),
            "queued_outbox": _count(conn, "abdm_outbox", "WHERE status = 'queued'"),
            "transfers_prepared": _count(conn, "abdm_data_transfers", "WHERE status = 'prepared'"),
            "transfers_pushed": _count(conn, "abdm_data_transfers", "WHERE status = 'pushed'"),
        },
    }


def _check_required(obj: dict[str, Any], required: list[str]) -> list[str]:
    return [key for key in required if obj.get(key) in (None, "", [], {})]


def _validate_fixture(fixture: dict[str, Any], kind: str) -> list[str]:
    errors: list[str] = []
    if kind == "discover_request":
        if not _pick(fixture, "patient", "id"):
            errors.append("patient.id is required")
    elif kind == "discover_response":
        contexts = _pick(fixture, "patient", "careContexts", default=[])
        if not isinstance(contexts, list) or not contexts:
            errors.append("patient.careContexts must be a non-empty list")
        for ctx in contexts if isinstance(contexts, list) else []:
            if not ctx.get("referenceNumber") or not ctx.get("display"):
                errors.append("each care context needs referenceNumber and display")
    elif kind == "consent_request":
        if not _pick(fixture, "consent", "patient", "id"):
            errors.append("consent.patient.id is required")
        if not _pick(fixture, "consent", "purpose", "code"):
            errors.append("consent.purpose.code is required")
        if not isinstance(_pick(fixture, "consent", "hiTypes", default=None), list):
            errors.append("consent.hiTypes must be a list")
        if not _pick(fixture, "consent", "permission", "dateRange", "from"):
            errors.append("consent.permission.dateRange.from is required")
    elif kind == "consent_response":
        status = _pick(fixture, "acknowledgement", "status")
        if status not in {"GRANTED", "DENIED"}:
            errors.append("acknowledgement.status must be GRANTED or DENIED")
    elif kind == "data_request":
        if not _pick(fixture, "hiRequest", "consent", "id"):
            errors.append("hiRequest.consent.id is required")
        if not _pick(fixture, "hiRequest", "keyMaterial", "dhPublicKey", "keyValue"):
            errors.append("hiRequest.keyMaterial.dhPublicKey.keyValue is required")
        if not _pick(fixture, "hiRequest", "keyMaterial", "nonce"):
            errors.append("hiRequest.keyMaterial.nonce is required")
        if not _pick(fixture, "hiRequest", "dataPushUrl"):
            errors.append("hiRequest.dataPushUrl is required")
    elif kind == "data_push":
        entries = fixture.get("entries")
        if not isinstance(entries, list) or not entries:
            errors.append("entries must be a non-empty list")
        for entry in entries if isinstance(entries, list) else []:
            for key in ("careContextReference", "content", "checksum", "media"):
                if not entry.get(key):
                    errors.append(f"entry.{key} is required")
        if not _pick(fixture, "keyMaterial", "dhPublicKey", "keyValue"):
            errors.append("keyMaterial.dhPublicKey.keyValue is required")
    elif kind == "fhir_bundle":
        if fixture.get("resourceType") != "Bundle":
            errors.append("resourceType must be Bundle")
        entries = fixture.get("entry")
        if not isinstance(entries, list) or not entries:
            errors.append("entry must be a non-empty list")
        rtypes = []
        for entry in entries if isinstance(entries, list) else []:
            res = entry.get("resource") or {}
            if not res.get("resourceType"):
                errors.append("every entry needs resource.resourceType")
            rtypes.append(res.get("resourceType"))
            profiles = (res.get("meta") or {}).get("profile") or []
            if res.get("resourceType") in ABDM_PROFILE_MAP and ABDM_PROFILE_MAP[res["resourceType"]] not in profiles:
                errors.append(f"{res.get('resourceType')} is missing its NRCeS profile")
        if "Patient" not in rtypes:
            errors.append("bundle must include a Patient")
    elif kind == "notify":
        if not _pick(fixture, "notification", "consentId"):
            errors.append("notification.consentId is required")
        if _pick(fixture, "notification", "status") not in {"GRANTED", "REVOKED", "EXPIRED", "DENIED"}:
            errors.append("notification.status must be GRANTED/REVOKED/EXPIRED/DENIED")
    return errors


def run_conformance(fixtures_dir: str | Path | None = None) -> dict[str, Any]:
    """Validate the checked-in ABDM fixtures and run an encryption round-trip."""
    root = Path(fixtures_dir or DEFAULT_FIXTURES_DIR)
    manifest_path = root / "manifest.json"
    failures: list[dict[str, Any]] = []
    checked = 0
    if not manifest_path.exists():
        return {
            "ok": False,
            "spec": ABDM_SPEC,
            "fixtures_dir": str(root),
            "checked": 0,
            "failures": [{"file": "manifest.json", "errors": ["manifest is missing"]}],
            "crypto_selftest": False,
        }

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return {
            "ok": False,
            "spec": ABDM_SPEC,
            "fixtures_dir": str(root),
            "checked": 0,
            "failures": [{"file": "manifest.json", "errors": [f"invalid JSON: {exc}"]}],
            "crypto_selftest": False,
        }

    fixture_results: list[dict[str, Any]] = []
    for item in manifest.get("fixtures", []):
        filename = item.get("file")
        kind = item.get("kind")
        required = item.get("required") or []
        if not filename or not kind:
            failures.append({"file": str(filename), "errors": ["manifest entry needs file and kind"]})
            continue
        path = root / filename
        if not path.exists():
            failures.append({"file": filename, "errors": ["fixture file is missing"]})
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            failures.append({"file": filename, "errors": [f"invalid JSON: {exc}"]})
            continue
        errors = _check_required(data, required) + _validate_fixture(data, kind)
        checked += 1
        fixture_results.append({"file": filename, "kind": kind, "ok": not errors, "errors": errors})
        if errors:
            failures.append({"file": filename, "errors": errors})

    crypto_ok = False
    crypto_detail = ""
    try:
        receiver = generate_key_material()
        sender = generate_key_material()
        plaintext = json.dumps({"resourceType": "Bundle", "type": "collection", "entry": []}).encode("utf-8")
        encrypted = encrypt_bundle_for_transfer(
            plaintext,
            receiver["x509_public_key"],
            receiver["nonce"],
            sender_material=sender,
        )
        recovered = decrypt_bundle_from_transfer(
            encrypted["encrypted_data"],
            receiver["private_key"],
            encrypted["sender_public_key"],
            receiver["nonce"],
            encrypted["sender_nonce"],
        )
        crypto_ok = recovered == plaintext
        if not crypto_ok:
            crypto_detail = "round-trip plaintext mismatch"
    except Exception as exc:  # pragma: no cover - reported to caller
        crypto_detail = str(exc)

    if not crypto_ok:
        failures.append({"file": "crypto-selftest", "errors": [crypto_detail or "encryption round-trip failed"]})

    return {
        "ok": not failures,
        "adapter": ADAPTER_NAME,
        "version": ADAPTER_VERSION,
        "spec": ABDM_SPEC,
        "fixtures_dir": str(root),
        "checked": checked,
        "fixtures": fixture_results,
        "crypto_selftest": crypto_ok,
        "failures": failures,
    }
