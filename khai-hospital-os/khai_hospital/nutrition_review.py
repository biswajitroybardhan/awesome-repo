"""Meal-photo review uploads: local disk storage only.

Compliant MVP: images are validated and stored on local disk for human
(clinician/dietitian) review. No third-party image sending and no automated
nutrient / micronutrient / amino-acid estimates are produced.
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

DISCLAIMER_VERSION = "nutrition-review-v1"
DISCLAIMER = (
    "Photo stored for clinician/dietitian review only. Automated nutrient, "
    "micronutrient and amino-acid estimates are not enabled, and no image is "
    "sent to a third party. This is not a diagnosis, not medical nutrition "
    "therapy, and not a prescription."
)

_EXT_BY_MIME = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
}


class NutritionError(ValueError):
    def __init__(self, message: str, *, code: str = "invalid_image", status: int = 400):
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


def _consent_given(value: Any) -> bool:
    if value is True:
        return True
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def _safe_segment(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_-]", "_", str(value or "")).strip("_")
    return cleaned or "patient"


def _public(row, *, include_result: bool = True) -> dict[str, Any]:
    result: Any = {}
    if include_result:
        try:
            result = json.loads(row["result_json"] or "{}")
        except (TypeError, ValueError):
            result = {}
    return {
        "analysis_uid": row["analysis_uid"],
        "code": row["code"],
        "scope": row["scope"],
        "status": row["status"],
        "provider": row["provider"],
        "mime_type": row["mime_type"],
        "image_sha256": row["image_sha256"],
        "original_filename": row["original_filename"],
        "notes": row["notes"],
        "locale": row["locale"],
        "consent_ack": bool(row["consent_ack"]),
        "consent_ack_at": row["consent_ack_at"],
        "disclaimer_version": row["disclaimer_version"],
        "disclaimer": DISCLAIMER,
        "result": result,
        "review_note": row["review_note"],
        "reviewed_by": row["reviewed_by"],
        "reviewed_at": row["reviewed_at"],
        "created_by": row["created_by"],
        "created_at": row["created_at"],
    }


def save_upload(conn, storage_dir: str | Path, max_bytes: int, *, code: str, scope: str,
                actor: str, role: str, region_code: str, file_obj, notes: str = "",
                locale: str = "en", consent_ack: Any = None) -> dict[str, Any]:
    if not _consent_given(consent_ack):
        raise NutritionError(
            "Consent acknowledgement is required before uploading a meal photo.",
            code="consent_required", status=403,
        )
    if file_obj is None or not getattr(file_obj, "filename", ""):
        raise NutritionError("An image file is required.")
    data = file_obj.read(int(max_bytes) + 1)
    if not data:
        raise NutritionError("The uploaded image is empty.")
    if len(data) > int(max_bytes):
        raise NutritionError("The uploaded image exceeds the maximum allowed size.", status=413)
    mime = _detect_mime(data)
    if mime is None:
        raise NutritionError("Only JPEG, PNG or WebP images are accepted.")
    # Reject files whose declared type contradicts the sniffed type.
    declared = (getattr(file_obj, "mimetype", "") or "").strip().lower()
    if declared and declared in _EXT_BY_MIME and declared != mime:
        raise NutritionError("The image content does not match its declared type.")

    patient = conn.execute("SELECT code FROM patients WHERE code = ?", (code,)).fetchone()
    if not patient:
        raise NutritionError("Patient not found.", code="not_found", status=404)

    analysis_uid = "nut_" + uuid.uuid4().hex[:16]
    rel_path = f"{_safe_segment(code)}/{analysis_uid}{_EXT_BY_MIME[mime]}"
    root = Path(storage_dir)
    target = root / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(target, "xb") as fh:
            fh.write(data)
    except FileExistsError as exc:  # pragma: no cover - uuid collision guard
        raise NutritionError("Upload conflict, please retry.", status=409) from exc

    now = now_iso()
    result_json = json.dumps(
        {
            "mode": "stored_for_human_review",
            "estimates_enabled": False,
            "provider": "none",
            "message": "Stored for clinician/dietitian review. No automated nutrient estimates.",
        },
        separators=(",", ":"),
        ensure_ascii=False,
    )
    original = Path(str(file_obj.filename)).name[:120]
    conn.execute(
        """INSERT INTO nutrition_analyses
           (analysis_uid, code, scope, status, provider, mime_type, image_path, image_sha256,
            original_filename, notes, locale, consent_ack, consent_ack_at, disclaimer_version,
            result_json, created_by, created_role, created_at)
           VALUES (?, ?, ?, 'stored_pending_review', 'none', ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?, ?)""",
        (
            analysis_uid, code, scope, mime, rel_path,
            hashlib.sha256(data).hexdigest(), original,
            str(notes or "")[:1000], str(locale or "en")[:16],
            now, DISCLAIMER_VERSION, result_json, actor, role, now,
        ),
    )
    append_audit(
        conn, actor=actor, role=role, action="nutrition_upload_stored",
        resource_type="nutrition_analysis", resource_id=analysis_uid,
        region_code=region_code,
        detail={"code": code, "scope": scope, "mime_type": mime, "image_sha256": hashlib.sha256(data).hexdigest()},
    )
    row = conn.execute("SELECT * FROM nutrition_analyses WHERE analysis_uid = ?", (analysis_uid,)).fetchone()
    return _public(row)


def list_analyses(conn, code: str, *, limit: int = 20) -> list[dict[str, Any]]:
    limit = max(1, min(int(limit or 20), 100))
    rows = conn.execute(
        "SELECT * FROM nutrition_analyses WHERE code = ? ORDER BY created_at DESC, id DESC LIMIT ?",
        (code, limit),
    ).fetchall()
    return [_public(r) for r in rows]


def get_analysis(conn, analysis_uid: str, *, code: str | None = None) -> dict[str, Any]:
    if code:
        row = conn.execute(
            "SELECT * FROM nutrition_analyses WHERE analysis_uid = ? AND code = ?",
            (analysis_uid, code),
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT * FROM nutrition_analyses WHERE analysis_uid = ?", (analysis_uid,)
        ).fetchone()
    if not row:
        raise NutritionError("Meal-photo record not found.", code="not_found", status=404)
    return _public(row)


def load_record(conn, analysis_uid: str, *, code: str | None = None):
    if code:
        row = conn.execute(
            "SELECT * FROM nutrition_analyses WHERE analysis_uid = ? AND code = ?",
            (analysis_uid, code),
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT * FROM nutrition_analyses WHERE analysis_uid = ?", (analysis_uid,)
        ).fetchone()
    if not row:
        raise NutritionError("Meal-photo record not found.", code="not_found", status=404)
    return row


def image_path_for(storage_dir: str | Path, row) -> Path:
    root = Path(storage_dir).resolve()
    target = (root / str(row["image_path"])).resolve()
    if root not in target.parents and target != root:
        raise NutritionError("Stored image path is invalid.", code="not_found", status=404)
    if not target.is_file():
        raise NutritionError("Stored image file is missing.", code="not_found", status=404)
    return target


def review_analysis(conn, analysis_uid: str, *, note: str, actor: str, role: str,
                    region_code: str) -> dict[str, Any]:
    note = str(note or "").strip()[:1000]
    if not note:
        raise NutritionError("A review note is required.", code="bad_request", status=400)
    row = load_record(conn, analysis_uid)
    now = now_iso()
    conn.execute(
        "UPDATE nutrition_analyses SET status = 'reviewed', review_note = ?, reviewed_by = ?, reviewed_at = ? WHERE analysis_uid = ?",
        (note, actor, now, analysis_uid),
    )
    append_audit(
        conn, actor=actor, role=role, action="nutrition_reviewed",
        resource_type="nutrition_analysis", resource_id=analysis_uid,
        region_code=region_code, detail={"code": row["code"]},
    )
    return get_analysis(conn, analysis_uid)
