"""Manual prescription-transcription workspace: NO OCR, NO interpretation.

This module stores a local-only image of a paper prescription and records a
*human-typed* transcription plus independent human verification against the
original. KHAI does not read handwriting, does not extract medication data,
does not interpret the image, and never creates, modifies, signs, refills, or
dispenses a medication order. Every record is a draft verification artefact.

Design precedent: ``khai_hospital/nutrition_review.py`` (local disk storage,
MIME sniffing, consent/authorisation acknowledgement, SHA-256, path traversal
guard, hash-chained audit, no automated estimates, no third-party transfer).
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from pathlib import Path
from typing import Any

from .db import now_iso
from .security import append_audit

DISCLAIMER_VERSION = "prescription-transcription-v1"
DISCLAIMER = (
    "Manual human transcription and independent verification workspace only. "
    "KHAI does NOT perform OCR, handwriting recognition, or image interpretation, "
    "and does NOT create, alter, sign, refill, or dispense any prescription or "
    "medication order. Images stay on local disk and are never sent to third "
    "parties. Illegible or uncertain prescriptions must be escalated to the "
    "originating prescriber or a named clinician."
)

_EXT_BY_MIME = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
}

TRANSCRIPTION_FIELDS = (
    "medication_name",
    "strength",
    "dose",
    "frequency",
    "route",
    "duration",
    "quantity",
    "prescriber_name",
    "prescription_date",
)
REQUIRED_LEGIBLE_FIELDS = ("medication_name", "dose", "frequency", "prescriber_name")
LEGIBILITY = ("legible", "partially_legible", "illegible")
VERIFY_DECISIONS = ("confirmed", "corrected", "rejected")
VALID_ROLES = {"clinician", "pharmacist"}


class PrescriptionReviewError(ValueError):
    def __init__(self, message: str, *, code: str = "bad_request", status: int = 400):
        super().__init__(message)
        self.code = code
        self.status = status


def _detect_mime(data: bytes) -> str | None:
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def _safe_segment(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_-]", "_", str(value or "")).strip("_")
    return cleaned or "patient"


def _ack_given(value: Any) -> bool:
    if value is True:
        return True
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def _json_dict(raw: Any, *, field: str = "json") -> dict[str, Any]:
    if isinstance(raw, dict):
        return dict(raw)
    try:
        parsed = json.loads(str(raw or "{}"))
    except (TypeError, ValueError) as exc:
        raise PrescriptionReviewError(f"Invalid stored {field}.", code="invalid_state", status=409) from exc
    return parsed if isinstance(parsed, dict) else {}


def _public(row) -> dict[str, Any]:
    return {
        "record_uid": row["record_uid"],
        "code": row["code"],
        "status": row["status"],
        "mime_type": row["mime_type"],
        "image_sha256": row["image_sha256"],
        "original_filename": row["original_filename"],
        "notes": row["notes"],
        "legibility": row["legibility"] or "",
        "transcription": _json_dict(row["transcription_json"], field="transcription"),
        "uncertainty_note": row["uncertainty_note"],
        "transcribed_by": row["transcribed_by"],
        "transcribed_at": row["transcribed_at"],
        "verification_decision": row["verification_decision"],
        "verification_note": row["verification_note"],
        "attestation": bool(row["attestation"]),
        "verified_by": row["verified_by"],
        "verified_at": row["verified_at"],
        "ocr_enabled": False,
        "interpretation_enabled": False,
        "order_created": bool(row["order_created"]),
        "disclaimer_version": row["disclaimer_version"],
        "disclaimer": DISCLAIMER,
        "created_by": row["created_by"],
        "created_role": row["created_role"],
        "created_at": row["created_at"],
    }


def load_record(conn, record_uid: str, *, code: str | None = None):
    if code:
        row = conn.execute(
            "SELECT * FROM prescription_review_records WHERE record_uid = ? AND code = ?",
            (record_uid, code),
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT * FROM prescription_review_records WHERE record_uid = ?", (record_uid,)
        ).fetchone()
    if not row:
        raise PrescriptionReviewError("Prescription review record not found.", code="not_found", status=404)
    return row


def get_record(conn, record_uid: str, *, code: str | None = None) -> dict[str, Any]:
    return _public(load_record(conn, record_uid, code=code))


def list_records(conn, code: str, *, limit: int = 20) -> list[dict[str, Any]]:
    limit = max(1, min(int(limit or 20), 100))
    rows = conn.execute(
        "SELECT * FROM prescription_review_records WHERE code = ? ORDER BY created_at DESC, rowid DESC LIMIT ?",
        (code, limit),
    ).fetchall()
    return [_public(r) for r in rows]


def summary(conn) -> dict[str, Any]:
    """PHI-free operational counts. Never includes patient codes, names or drug names."""
    rows = conn.execute(
        "SELECT status, COUNT(*) AS n FROM prescription_review_records GROUP BY status ORDER BY status"
    ).fetchall()
    counts = {str(r["status"]): int(r["n"]) for r in rows}
    return {
        "version": DISCLAIMER_VERSION,
        "status_counts": counts,
        "total": sum(counts.values()),
        "ocr_enabled": False,
        "interpretation_enabled": False,
        "order_creation_enabled": False,
        "phi_free": True,
        "disclaimer": DISCLAIMER,
    }


def store_intake(
    conn, storage_dir: str | Path, max_bytes: int, *,
    code: str, actor: str, role: str, region_code: str,
    file_obj, notes: str = "", authorisation_ack: Any = None,
) -> dict[str, Any]:
    """Store a paper-prescription image locally for later *human* transcription."""
    if not _ack_given(authorisation_ack):
        raise PrescriptionReviewError(
            "Authorisation acknowledgement is required before storing a prescription image.",
            code="authorisation_required", status=403,
        )
    if file_obj is None or not getattr(file_obj, "filename", ""):
        raise PrescriptionReviewError("A prescription image file is required.")
    data = file_obj.read(int(max_bytes) + 1)
    if not data:
        raise PrescriptionReviewError("The uploaded image is empty.")
    if len(data) > int(max_bytes):
        raise PrescriptionReviewError("The uploaded image exceeds the maximum allowed size.", status=413)
    mime = _detect_mime(data)
    if mime is None:
        raise PrescriptionReviewError("Only JPEG, PNG or WebP images are accepted.")
    declared = (getattr(file_obj, "mimetype", "") or "").strip().lower()
    if declared and declared in _EXT_BY_MIME and declared != mime:
        raise PrescriptionReviewError("The image content does not match its declared type.")

    patient = conn.execute("SELECT code FROM patients WHERE code = ?", (code,)).fetchone()
    if not patient:
        raise PrescriptionReviewError("Patient not found.", code="not_found", status=404)

    record_uid = "prx_" + uuid.uuid4().hex[:16]
    image_sha256 = hashlib.sha256(data).hexdigest()
    rel_path = f"{_safe_segment(code)}/{record_uid}{_EXT_BY_MIME[mime]}"
    target = Path(storage_dir) / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(target, "xb") as fh:
            fh.write(data)
    except FileExistsError as exc:
        raise PrescriptionReviewError("Upload conflict, please retry.", status=409) from exc

    now = now_iso()
    original = Path(str(file_obj.filename)).name[:120]
    conn.execute(
        """INSERT INTO prescription_review_records
           (record_uid, code, status, image_path, image_sha256, mime_type, original_filename,
            authorisation_ack, notes, disclaimer_version, created_by, created_role, created_at)
           VALUES (?, ?, 'intake_pending_transcription', ?, ?, ?, ?, 1, ?, ?, ?, ?, ?)""",
        (
            record_uid, code, rel_path, image_sha256, mime, original,
            str(notes or "")[:1000], DISCLAIMER_VERSION, actor, role, now,
        ),
    )
    # PHI-free audit detail: no patient code, drug name, prescriber or filename.
    append_audit(
        conn, actor=actor, role=role, action="prescription_intake_stored",
        resource_type="prescription_review", resource_id=record_uid,
        region_code=region_code,
        detail={"image_sha256": image_sha256, "mime_type": mime, "ocr_enabled": False},
    )
    return get_record(conn, record_uid)


def image_path_for(storage_dir: str | Path, row) -> Path:
    root = Path(storage_dir).resolve()
    target = (root / str(row["image_path"])).resolve()
    if root not in target.parents and target != root:
        raise PrescriptionReviewError("Stored image path is invalid.", code="not_found", status=404)
    if not target.is_file():
        raise PrescriptionReviewError("Stored image file is missing.", code="not_found", status=404)
    return target


def transcribe(
    conn, record_uid: str, *, payload: dict[str, Any], actor: str, role: str, region_code: str
) -> dict[str, Any]:
    """Record a *human-typed* transcription or an illegible escalation."""
    if role not in VALID_ROLES:
        raise PrescriptionReviewError("Only clinicians or pharmacists may transcribe.", status=403)
    row = load_record(conn, record_uid)
    if row["status"] != "intake_pending_transcription":
        raise PrescriptionReviewError(
            "Only records pending initial transcription may be transcribed.",
            code="invalid_state", status=409,
        )
    legibility = str(payload.get("legibility") or "").strip().lower()
    if legibility not in LEGIBILITY:
        raise PrescriptionReviewError("Legibility must be legible, partially_legible, or illegible.")

    raw = payload.get("transcription") or {}
    if not isinstance(raw, dict):
        raise PrescriptionReviewError("Transcription must be an object.")
    clean = {}
    for key in TRANSCRIPTION_FIELDS:
        val = str(raw.get(key) or "").strip()
        if len(val) > 200:
            raise PrescriptionReviewError(f"Transcription field '{key}' is too long.")
        if val:
            clean[key] = val
    uncertainty = str(payload.get("uncertainty_note") or "").strip()[:1000]

    if legibility == "illegible":
        if clean:
            raise PrescriptionReviewError(
                "An illegible prescription cannot carry transcribed medication fields; escalate instead."
            )
        status = "escalated_illegible"
    else:
        missing = [k for k in REQUIRED_LEGIBLE_FIELDS if not clean.get(k)]
        if missing:
            raise PrescriptionReviewError(f"Missing required manual transcription fields: {', '.join(missing)}")
        if legibility == "partially_legible" and not uncertainty:
            raise PrescriptionReviewError("An uncertainty note is required for partially legible prescriptions.")
        status = "pending_independent_verification"

    now = now_iso()
    conn.execute(
        """UPDATE prescription_review_records
           SET status = ?, legibility = ?, transcription_json = ?, uncertainty_note = ?,
               transcribed_by = ?, transcribed_at = ?
           WHERE record_uid = ?""",
        (status, legibility, json.dumps(clean, separators=(",", ":"), ensure_ascii=False),
         uncertainty, actor, now, record_uid),
    )
    append_audit(
        conn, actor=actor, role=role, action="prescription_transcribed_manually",
        resource_type="prescription_review", resource_id=record_uid,
        region_code=region_code,
        detail={"legibility": legibility, "status": status, "ocr_enabled": False, "order_created": False},
    )
    return get_record(conn, record_uid)


def verify(
    conn, record_uid: str, *, payload: dict[str, Any], actor: str, role: str, region_code: str
) -> dict[str, Any]:
    """Independent human verification against the original image; never creates an order."""
    if role not in VALID_ROLES:
        raise PrescriptionReviewError("Only clinicians or pharmacists may verify.", status=403)
    row = load_record(conn, record_uid)
    if row["status"] != "pending_independent_verification":
        raise PrescriptionReviewError(
            "Only records pending independent verification may be verified.",
            code="invalid_state", status=409,
        )
    if actor == row["transcribed_by"]:
        raise PrescriptionReviewError(
            "The transcriber cannot verify their own transcription; a second named reviewer is required.",
            code="independent_review_required", status=409,
        )
    if not _ack_given(payload.get("attestation")):
        raise PrescriptionReviewError(
            "Explicit line-by-line attestation against the original image is required.",
            code="attestation_required", status=403,
        )
    decision = str(payload.get("decision") or "").strip().lower()
    if decision not in VERIFY_DECISIONS:
        raise PrescriptionReviewError("Decision must be confirmed, corrected, or rejected.")
    note = str(payload.get("note") or "").strip()[:1000]
    transcription = _json_dict(row["transcription_json"], field="transcription")

    if decision == "confirmed":
        status = "verified_manual_transcription"
    elif decision == "rejected":
        if not note:
            raise PrescriptionReviewError("A rejection reason is required.")
        status = "rejected"
    else:  # corrected
        corrections = payload.get("corrections") or {}
        if not isinstance(corrections, dict) or not corrections:
            raise PrescriptionReviewError("At least one correction field is required.")
        for key, val in corrections.items():
            if key not in TRANSCRIPTION_FIELDS:
                raise PrescriptionReviewError(f"Unknown correction field '{key}'.")
            cleaned = str(val or "").strip()
            if len(cleaned) > 200:
                raise PrescriptionReviewError(f"Correction field '{key}' is too long.")
            if key in REQUIRED_LEGIBLE_FIELDS and not cleaned:
                raise PrescriptionReviewError(f"Correction field '{key}' cannot be empty.")
            if cleaned:
                transcription[key] = cleaned
        status = "verified_manual_transcription"

    now = now_iso()
    conn.execute(
        """UPDATE prescription_review_records
           SET status = ?, transcription_json = ?, verification_decision = ?, verification_note = ?,
               attestation = 1, verified_by = ?, verified_at = ?
           WHERE record_uid = ?""",
        (status, json.dumps(transcription, separators=(",", ":"), ensure_ascii=False),
         decision, note, actor, now, record_uid),
    )
    append_audit(
        conn, actor=actor, role=role, action="prescription_verified_manually",
        resource_type="prescription_review", resource_id=record_uid,
        region_code=region_code,
        detail={"decision": decision, "status": status, "independent_review": True, "order_created": False},
    )
    return get_record(conn, record_uid)
