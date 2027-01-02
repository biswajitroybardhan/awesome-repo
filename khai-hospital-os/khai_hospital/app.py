"""Flask application factory and REST/HL7/FHIR/Sync API for KHAI Hospital OS."""

from __future__ import annotations

import functools
import hmac
import json
import os
import urllib.error
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from flask import Flask, Response, g, jsonify, request, send_from_directory
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Gauge, generate_latest

from .agents import (
    compute_hospital_resource_model,
    compute_ops_qc_metrics,
    compute_pilot_outcome_report,
    run_all_agents_for_patient,
    run_closed_loop_medication_agent,
    run_hospital_wide_sweep,
    run_mdt_diagnostics_agent,
)
from .abdm import (
    AbdmError,
    adapter_status,
    handle_consent_init,
    handle_consent_notify,
    handle_data_request,
    handle_discover,
    link_care_contexts,
    link_patient_abha,
    list_care_contexts,
    list_outbox,
    mark_outbox_sent,
    run_conformance,
    sync_care_contexts,
)
from .billing import (
    attach_portal_provision_details,
    check_entitlement,
    check_patient_feature_entitlement,
    create_consumer_checkout,
    create_portal_topup_order,
    ensure_default_subscription,
    get_billing_workspace,
    get_public_store_catalog,
    normalize_provider_webhook,
    process_payment_webhook,
    reconcile_gateway_order,
    sign_webhook_payload,
    switch_subscription,
)
from .sales import (
    compute_buyer_readiness,
    create_demo_lead,
    list_sales_leads,
    pilot_metrics_csv,
    recommend_b2b_package,
    sales_leads_csv,
    update_sales_lead_status,
)
from .assurance import compute_control_evidence_map
from .config import load_config
from .continuity import (
    CONTINUITY_NOTICE,
    ContinuityError,
    continuity_status,
    declare_outage,
    get_active_outage,
    get_outage,
    log_paper_marker,
    outage_reconciliation_report,
    reconcile_marker,
    resolve_outage,
)
from .db import connect, init_db, now_iso
from .early_warning import assess_patient, cohort_ews_summary, run_early_warning_agent
from .finance import (
    FinanceError,
    assumption_catalog,
    compute_board_dashboard,
    compute_tco_roi,
    get_tco_scenario,
    list_tco_scenarios,
    save_tco_scenario,
    tco_scenarios_csv,
)
from .jurisdictions import (
    build_jurisdiction_pack,
    jurisdiction_pack_csv,
    list_jurisdiction_packs,
)
from .procurement import build_procurement_matrix, procurement_matrix_csv
from .counsel_review import (
    CounselReviewError,
    counsel_review_summary,
    record_counsel_review,
)
from .accessibility import acr_draft_csv, build_acr_draft
from .committee import (
    GovernanceError,
    add_member,
    agenda_conflict_context,
    committee_summary,
    create_agenda_item,
    create_charter,
    create_committee,
    create_intended_use_revision,
    create_meeting,
    decision_evidence_csv,
    end_member,
    get_agenda_item_detail,
    get_committee_detail,
    get_decision_evidence,
    get_intended_use_revisions_view,
    link_coi_to_agenda,
    list_committees,
    list_decision_evidence,
    ratify_charter,
    record_decision,
    record_independent_review,
    record_position,
    record_recusal_decision,
    request_reconsideration,
    review_reconsideration,
    save_minutes,
    transition_meeting,
)
from .attribution import (
    AttributionError,
    attribution_summary,
    list_attributions,
    record_attribution,
)
from .incentives import (
    IncentiveWorkflowError,
    create_approval_request,
    incentive_workflow_summary,
    list_approval_requests,
    record_disbursement,
    review_approval_request,
)
from .federated_benchmark import (
    BenchmarkError,
    benchmark_summary,
    combine_submissions,
    list_submissions,
    prepare_submission,
)
from .onboarding import (
    OnboardingError,
    build_installer_manifest,
    confirm_onboarding_step,
    curriculum_catalog,
    get_onboarding_checklist,
    get_role_curriculum,
    get_training_record,
    list_training_records,
    onboarding_summary,
    refresher_report,
    record_competency_assessment,
    training_records_csv,
)
from .institutional_crm import (
    CRMError,
    crm_accounts_csv,
    crm_hierarchy_report,
    create_account,
    create_programme,
    get_account,
    link_lead,
    list_accounts,
    list_programmes,
    update_account,
    update_programme_stage,
)
from .governance import (
    compute_decision_conflict_context,
    compute_governance_evidence,
    compute_human_factors_telemetry,
    normalize_proposal_decision,
    record_proposal_decision,
)
from .i18n import get_i18n_bundle
from .intended_use import get_intended_use_register
from .legacy_import import list_import_batches, preview_mapping
from .interoperability import (
    build_capability_statement,
    build_fhir_everything,
    decode_hl7_bytes,
    ingest_dicomweb_study,
    ingest_fhir_bundle,
    ingest_khai_sync_v2,
    parse_and_ingest_hl7,
    validate_fhir_rail,
)
from .nutrition_review import (
    NutritionError,
    get_analysis,
    image_path_for,
    list_analyses,
    load_record,
    review_analysis,
    save_upload,
)
from .prescription_review import (
    PrescriptionReviewError,
    get_record as get_prescription_record,
    image_path_for as prescription_image_path_for,
    list_records as list_prescription_records,
    load_record as load_prescription_record,
    store_intake,
    summary as prescription_summary,
    transcribe as transcribe_prescription,
    verify as verify_prescription,
)
from .medication_adherence import (
    adherence_snapshot,
    adherence_summary,
    create_plan_from_order,
    ensure_schedule,
    instruction_card,
    pause_plan,
    plan_snapshot,
    record_dose,
    resume_plan,
    run_adherence_sweep,
    update_plan,
)
from .pilot_evidence import (
    compare_pilot_snapshots,
    get_pilot_snapshot,
    list_pilot_snapshots,
    pilot_snapshots_csv,
    record_pilot_snapshot,
)
from .regions import get_region, list_regions
from .reports import (
    answer_grounded_guide,
    generate_b2b_proposal_pdf,
    generate_clinician_one_pager_pdf,
    generate_patient_emergency_card_pdf,
    generate_purchase_receipt_pdf,
)
from .patient_tools import (
    build_patient_portable_fhir,
    consume_teleconsult_credit,
    get_caregiver_digest,
    get_portal_trends,
    get_teleconsult_credits,
    issue_caregiver_invite,
    list_caregivers,
    record_portal_vitals,
    revoke_caregiver_access,
    revoke_caregivers_for_patient,
    update_caregiver_scopes,
    verify_dispense_qr_for_patient,
)
from .clinical_toolkit import (
    ToolkitError,
    answer_ecg_drill,
    build_ecg_drill,
    calculate as toolkit_calculate,
    ecg_drill_stats,
    get_case_of_day,
    list_ecg_rhythms,
    list_playbooks,
    list_reference_cards,
    submit_case_answer,
    toolkit_meta as build_toolkit_meta,
    require_toolkit_feature,
)
from .drug_reference import drug_reference_meta, reference_catalog_meta, search_drugs, search_reference_catalog, seed_reference_catalog
from .stakeholder_hub import (
    create_disclosure, create_engagement, create_incentive_event, create_profile,
    ensure_default_programs, incentive_summary, list_disclosures, list_engagements,
    list_incentive_programs, list_profiles, update_engagement,
)

from .shadow import (
    ShadowError,
    SHADOW_ALLOWED_POST_PATHS,
    SHADOW_ALLOWED_PREFIXES,
    compute_shadow_evidence,
    list_shadow_proposals,
    open_readonly,
    review_shadow_proposal,
    run_shadow_sweep,
    verify_shadow_audit_chain,
)
from .security import append_audit as _append_audit

def audit(conn, actor: str, action: str, resource_type: str, resource_id: str = "", detail: dict[str, Any] | None = None, *, role: str = "", region_code: str = "") -> None:
    try:
        _append_audit(conn, actor=actor, role=role, action=action, resource_type=resource_type, resource_id=resource_id or "", region_code=region_code, detail=detail or {})
    except Exception:
        pass

from .patient_flow import (
    assign_bed,
    block_bed,
    compute_capacity_metrics,
    discharge_bed,
    get_flow_board,
    release_bed,
    run_capacity_agent,
)
from .patient_portal import (
    DEMO_PORTAL_CODE,
    DEMO_PORTAL_PIN,
    PortalError,
    authenticate_access,
    build_portal_summary,
    create_appointment_request,
    confirm_appointment_request_by_patient,
    create_refill_request,
    decode_session,
    issue_access,
    issue_session,
    list_staff_overview,
    record_patient_dose,
    require_feature,
    resolve_request,
    review_checkin,
    revoke_access,
    revoke_all_for_patient,
    submit_checkin,
    suggest_appointment_slots,
    validate_session,
)
from .identity import (
    SCOPE_DESCRIPTIONS,
    SERVICE_SCOPES,
    compute_identity_evidence,
    deprovision_idp_user,
    identity_audit_csv,
    issue_service_identity,
    list_service_identities,
    provision_idp_user,
    revoke_service_identity,
    revoke_user_sessions,
)
from .tenancy import (
    TenancyError,
    assign_user_sites,
    code_scope_clause,
    compute_tenancy_evidence,
    create_site,
    patient_scope_clause,
    selected_site,
    site_kpi_rollup,
    tenant_hierarchy,
)
from .security import (
    ROLES,
    CryptoBox,
    append_audit,
    authenticate_sync_device,
    decode_jwt,
    hash_password,
    issue_jwt,
    needs_password_rehash,
    require_roles,
    require_staff_or_service,
    sha256_hex,
    verify_audit_chain,
    verify_password,
)
from .seed import seed_demo_hospital, seed_operational_layout
from .sustainability import compute_sustainability_report, run_retention, storage_metrics


def create_app(overrides: dict[str, Any] | None = None) -> Flask:
    cfg = load_config(overrides)
    static_dir = str(Path(__file__).resolve().parent / "static")
    app = Flask(__name__, static_folder=static_dir, static_url_path="/static")
    app.config["JSON_SORT_KEYS"] = False
    app.config["MAX_CONTENT_LENGTH"] = cfg.get("MAX_CONTENT_LENGTH", 2 * 1024 * 1024)
    # No browser sessions/cookies are used (JWT bearer auth), but set a stable
    # secret so Flask's session/signing surfaces are never left at default.
    app.config["SECRET_KEY"] = cfg.get("JWT_SECRET") or os.urandom(32).hex()
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["SESSION_COOKIE_SECURE"] = bool(cfg.get("ENV") == "production")

    limiter = Limiter(
        app=app,
        key_func=get_remote_address,
        default_limits=[cfg["RATE_LIMIT_DEFAULT"]] if cfg.get("RATE_LIMIT_DEFAULT") else [],
        storage_uri=cfg.get("RATE_LIMIT_STORAGE_URI") or "memory://",
        strategy="fixed-window",
    )
    app.limiter = limiter

    @app.errorhandler(413)
    def _request_entity_too_large(e):
        return jsonify({"error": "payload_too_large", "message": "Request body exceeds allowed size."}), 413

    @app.errorhandler(429)
    def _rate_limited(e):
        return jsonify({"error": "rate_limited", "message": "Too many requests, try again later."}), 429

    @app.errorhandler(500)
    def _internal_error(_e):
        # Never leak stack traces or internal exception details to clients.
        return jsonify({"error": "internal_error", "message": "An internal error occurred."}), 500

    crypto = CryptoBox(cfg["DATA_KEY"])

    # Initialize database schema and optional reference hospital cohort.
    init_conn = connect(cfg["DB_PATH"])
    init_db(init_conn)
    if cfg.get("SEED_DEMO", True):
        seed_demo_hospital(init_conn, crypto, cfg["DEFAULT_REGION"])
        seed_operational_layout(init_conn)
    else:
        ensure_default_subscription(init_conn, cfg["DEFAULT_REGION"])
        init_conn.commit()
    from .tenancy import ensure_default_tenancy

    ensure_default_tenancy(init_conn, cfg["DEFAULT_REGION"])
    init_conn.close()

    def active_region_code(conn) -> str:
        row = conn.execute("SELECT value FROM site_config WHERE key = 'active_region'").fetchone()
        return row["value"] if row else cfg["DEFAULT_REGION"]

    @app.before_request
    def _open_request_context():
        g.cfg = cfg
        g.crypto = crypto
        # Shadow endpoints never open the clinical database read-write.
        if cfg.get("SHADOW_MODE") and (
            request.path.startswith("/api/shadow/") or request.path.startswith("/api/continuity/")
        ):
            g.db = open_readonly(cfg["DB_PATH"])
        else:
            g.db = connect(cfg["DB_PATH"])

    @app.before_request
    def _shadow_mode_write_guard():
        """N-05: when observe-only mode is active, refuse every mutating clinical write."""
        if not cfg.get("SHADOW_MODE"):
            return None
        g.shadow_mode = True
        if request.method in ("GET", "HEAD", "OPTIONS"):
            return None
        path = request.path
        allowed = path in SHADOW_ALLOWED_POST_PATHS or path.startswith(SHADOW_ALLOWED_PREFIXES)
        if allowed:
            return None
        return (
            jsonify(
                {
                    "error": "shadow_mode_read_only",
                    "message": (
                        "Observe-only shadow deployment: clinical writes, ingest, booking, "
                        "ordering, dispensing, and decisions are disabled."
                    ),
                    "mode": "observe_only_sandbox",
                    "clinical_actions": 0,
                }
            ),
            403,
        )

    @app.before_request
    def _continuity_outage_write_guard():
        """N-08: operator-declared outage pauses mutating clinical endpoints.

        Allows login and explicit continuity bookkeeping (paper markers/reconciliation)
        so staff can record and reconcile paper fallback without touching clinical tables.
        """
        if cfg.get("SHADOW_MODE"):
            return None
        if request.method in ("GET", "HEAD", "OPTIONS"):
            return None
        path = request.path
        if path == "/api/auth/login" or path.startswith("/api/continuity/"):
            return None
        outage = get_active_outage(g.db)
        if not outage:
            return None
        return (
            jsonify(
                {
                    "error": "continuity_outage_active",
                    "message": (
                        "Operator-declared outage is active: clinical writes are paused. "
                        "Use paper fallback and record PHI-free markers via /api/continuity; "
                        "no action is auto-replayed on reconnect."
                    ),
                    "outage_uid": outage["outage_uid"],
                    "started_at": outage["started_at"],
                    "clinical_actions": 0,
                }
            ),
            503,
        )

    @app.teardown_request
    def _close_request_context(_exc):
        db = getattr(g, "db", None)
        if db is not None:
            db.close()

    @app.after_request
    def _security_headers(resp: Response) -> Response:
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "no-referrer"
        resp.headers["Permissions-Policy"] = (
            "accelerometer=(), autoplay=(), camera=(), cross-origin-isolated=(), display-capture=(), "
            "encrypted-media=(), fullscreen=(self), geolocation=(), gyroscope=(), keyboard-map=(), "
            "magnetometer=(), microphone=(), midi=(), payment=(), picture-in-picture=(), "
            "publickey-credentials-get=(), screen-wake-lock=(), usb=(), xr-spatial-tracking=()"
        )
        resp.headers["Cross-Origin-Opener-Policy"] = "same-origin"
        resp.headers["Cross-Origin-Resource-Policy"] = "same-origin"
        resp.headers["X-Permitted-Cross-Domain-Policies"] = "none"
        resp.headers["X-DNS-Prefetch-Control"] = "off"
        resp.headers["Origin-Agent-Cluster"] = "?1"
        resp.headers["X-Robots-Tag"] = "noindex, nofollow"
        resp.headers["Cache-Control"] = (
            "no-store"
            if request.path.startswith(("/api/", "/fhir/", "/portal", "/metrics", "/readyz", "/healthz"))
            else resp.headers.get("Cache-Control", "no-cache")
        )
        resp.headers["Content-Security-Policy"] = (
            "default-src 'self'; base-uri 'self'; form-action 'self'; "
            "script-src 'self'; style-src 'self'; "
            "img-src 'self' data:; font-src 'self'; "
            "connect-src 'self'; object-src 'none'; frame-ancestors 'none'; upgrade-insecure-requests"
        )
        if cfg.get("HSTS_ENABLED"):
            hsts = f"max-age={int(cfg.get('HSTS_MAX_AGE', 31536000))}"
            if cfg.get("HSTS_INCLUDE_SUBDOMAINS"):
                hsts += "; includeSubDomains"
            resp.headers["Strict-Transport-Security"] = hsts
        if cfg.get("COEP_ENABLED"):
            resp.headers["Cross-Origin-Embedder-Policy"] = "require-corp"

        origin = request.headers.get("Origin")
        allowed = cfg.get("CORS_ALLOWED_ORIGINS") or []
        if origin:
            origin_norm = origin.rstrip("/")
            if origin_norm in allowed:
                resp.headers["Vary"] = "Origin"
                resp.headers["Access-Control-Allow-Origin"] = origin_norm
                resp.headers["Access-Control-Allow-Credentials"] = "true"
                resp.headers["Access-Control-Allow-Headers"] = "Authorization, Content-Type"
                resp.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, PATCH, DELETE, OPTIONS"
                if request.method == "OPTIONS":
                    return Response(status=204, headers=resp.headers)
        return resp

    def require_abdm_callback(fn):
        """Authenticate an ABDM HIE-CM callback.

        Production requires the shared ``X-ABDM-Callback-Token`` (set
        ``KHAI_ABDM_CALLBACK_TOKEN``) until real gateway JWT/mTLS verification is
        wired in. In development, a staff JWT is accepted so the flow can be
        exercised from tests and the browser.
        """

        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            if not cfg.get("ABDM_ENABLED", False):
                return jsonify({"error": "abdm_disabled", "message": "ABDM adapter is disabled"}), 503
            configured = (cfg.get("ABDM_CALLBACK_TOKEN") or "").strip()
            provided = request.headers.get("X-ABDM-Callback-Token", "")
            if configured:
                if not hmac.compare_digest(provided, configured):
                    return jsonify({"error": "unauthorized", "message": "Invalid ABDM callback token"}), 401
                g.user = {
                    "username": "abdm_gateway",
                    "display_name": "ABDM HIE-CM Gateway",
                    "role": "system",
                    "department": "Interoperability",
                    "active": 1,
                }
            else:
                if (cfg.get("ENV") or "").lower() == "production":
                    return (
                        jsonify(
                            {
                                "error": "abdm_not_configured",
                                "message": "ABDM_CALLBACK_TOKEN must be configured in production",
                            }
                        ),
                        503,
                    )
                auth_header = request.headers.get("Authorization", "")
                token = auth_header[7:].strip() if auth_header.startswith("Bearer ") else ""
                claims = decode_jwt(token, cfg["JWT_SECRET"]) if token else None
                if not claims:
                    return (
                        jsonify(
                            {
                                "error": "unauthorized",
                                "message": "Staff JWT or X-ABDM-Callback-Token is required",
                            }
                        ),
                        401,
                    )
                user = g.db.execute(
                    "SELECT username, display_name, role, department, active FROM users WHERE username = ?",
                    (claims.get("sub"),),
                ).fetchone()
                if not user or not user["active"] or user["role"] not in ("admin", "coordinator", "clinician"):
                    return jsonify({"error": "forbidden", "message": "ABDM callback role is not permitted"}), 403
                g.user = dict(user)
            return fn(*args, **kwargs)

        return wrapper

    def abdm_error(exc: AbdmError):
        return jsonify({"error": exc.code, "message": str(exc)}), exc.status

    def portal_error(exc: PortalError):
        return jsonify({"error": exc.code, "message": str(exc), **exc.extra}), exc.status

    def toolkit_error(exc: ToolkitError):
        return jsonify({"error": exc.code, "message": str(exc)}), exc.status

    def nutrition_error(exc: NutritionError):
        return jsonify({"error": exc.code, "message": str(exc)}), exc.status

    def nutrition_unavailable():
        return jsonify({"error": "nutrition_disabled", "message": "Meal-photo review is not enabled on this server."}), 503

    def nutrition_image_response(row, actor: str, role: str, action: str):
        try:
            path = image_path_for(cfg.get("NUTRITION_UPLOAD_DIR", ""), row)
        except NutritionError as exc:
            return nutrition_error(exc)
        append_audit(
            g.db, actor=actor, role=role, action=action,
            resource_type="nutrition_analysis", resource_id=row["analysis_uid"],
            region_code=active_region_code(g.db), detail={"code": row["code"]},
        )
        g.db.commit()
        return Response(
            path.read_bytes(), mimetype=row["mime_type"] or "application/octet-stream",
            headers={"Content-Disposition": "inline", "Cache-Control": "private, no-store"},
        )

    def prescription_error(exc: PrescriptionReviewError):
        return jsonify({"error": exc.code, "message": str(exc)}), exc.status

    def prescription_unavailable():
        return jsonify({
            "error": "prescription_review_disabled",
            "message": "Manual prescription-transcription workspace is not enabled on this server.",
        }), 503

    def prescription_image_response(row, actor: str, role: str):
        try:
            path = prescription_image_path_for(cfg.get("PRESCRIPTION_UPLOAD_DIR", ""), row)
        except PrescriptionReviewError as exc:
            return prescription_error(exc)
        append_audit(
            g.db, actor=actor, role=role, action="prescription_image_viewed",
            resource_type="prescription_review", resource_id=row["record_uid"],
            region_code=active_region_code(g.db),
            detail={"image_sha256": row["image_sha256"]},
        )
        g.db.commit()
        return Response(
            path.read_bytes(), mimetype=row["mime_type"] or "application/octet-stream",
            headers={
                "Content-Disposition": "inline",
                "Cache-Control": "private, no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )

    def require_portal_session(fn):
        """Authenticate a patient portal session; staff JWTs are rejected here."""

        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            auth_header = request.headers.get("Authorization", "")
            token = auth_header[7:].strip() if auth_header.startswith("Bearer ") else ""
            if not token:
                return jsonify({"error": "unauthorized", "message": "Patient portal session required"}), 401
            claims = decode_session(token, cfg["JWT_SECRET"])
            if not claims:
                return jsonify({"error": "unauthorized", "message": "Invalid or expired portal session"}), 401
            try:
                require_feature(g.db, "patient_portal")
                row = validate_session(g.db, claims)
            except PortalError as exc:
                return portal_error(exc)
            g.portal = {"code": row["code"], "token_uid": row["token_uid"]}
            g.user = {
                "username": f"patient:{row['code']}",
                "display_name": f"Patient {row['code']}",
                "role": "patient",
                "department": "Patient portal",
            }
            return fn(*args, **kwargs)

        return wrapper

    def require_engagement(conn) -> None:
        require_feature(conn, "patient_engagement")

    def client_ip() -> str:
        return (request.remote_addr or "")[:64]

    # ── Public / Health / Meta / Metrics ──────────────────────────────────────

    @app.get("/")
    def index():
        return send_from_directory(static_dir, "index.html")

    @app.get("/portal")
    def patient_portal_page():
        return send_from_directory(static_dir, "portal.html")

    @app.get("/.well-known/security.txt")
    @app.get("/security.txt")
    def security_txt():
        contact = (g.cfg.get("SECURITY_CONTACT") or "").strip() or "mailto:security@example.invalid"
        policy = (g.cfg.get("SECURITY_POLICY_URL") or "").strip()
        ack = (g.cfg.get("SECURITY_ACK_URL") or "").strip()
        langs = (g.cfg.get("SECURITY_PREFERRED_LANGUAGES") or "en").strip() or "en"
        # RFC 9116 requires Expires. Use a rolling window (< 1 year) to avoid a stale file.
        expires = (datetime.now(timezone.utc).replace(microsecond=0) + timedelta(days=180)).isoformat().replace("+00:00", "Z")
        lines = [
            f"Contact: {contact}",
            f"Expires: {expires}",
            f"Preferred-Languages: {langs}",
        ]
        # Only publish Canonical/derived Policy when PUBLIC_BASE_URL is an explicit
        # non-localhost HTTPS URL. The app default is localhost for dev; leaking it
        # into a deployed security.txt would publish an untrusted canonical.
        public_base = (g.cfg.get("PUBLIC_BASE_URL") or "").strip().rstrip("/")
        public_base_lower = public_base.lower()
        is_local_base = public_base_lower.startswith(("http://127.0.0.1", "http://localhost", "https://127.0.0.1", "https://localhost"))
        canonical_base = public_base if (public_base_lower.startswith("https://") and not is_local_base) else ""
        if policy:
            lines.append(f"Policy: {policy}")
        elif canonical_base:
            lines.append(f"Policy: {canonical_base}/.well-known/security.txt")
        if canonical_base:
            lines.append(f"Canonical: {canonical_base}/.well-known/security.txt")
        if ack:
            lines.append(f"Acknowledgments: {ack}")
        lines.append("")
        lines.append("# KHAI Hospital OS coordinated vulnerability disclosure.")
        lines.append("# No patient data / PHI in reports. Use synthetic data only.")
        if contact == "mailto:security@example.invalid":
            lines.append("# ACTION REQUIRED: set KHAI_SECURITY_CONTACT to a monitored security mailbox or URL.")
        if not canonical_base:
            lines.append("# NOTE: set KHAI_PUBLIC_BASE_URL to the public HTTPS origin to publish Canonical/Policy.")
        body = "\n".join(lines) + "\n"
        return Response(body, mimetype="text/plain; charset=utf-8")

    @app.get("/healthz")
    def healthz():
        # Deliberately minimal: liveness only, no config/version/key-source disclosure.
        return jsonify({"status": "ok"})

    @app.get("/readyz")
    def readyz():
        try:
            g.db.execute("SELECT 1").fetchone()
            token = g.crypto.encrypt_text("probe")
            if g.crypto.decrypt_text(token) != "probe":
                return jsonify({"ready": False}), 503
            return jsonify({"ready": True})
        except Exception:
            return jsonify({"ready": False}), 503

    @app.get("/metrics")
    def metrics():
        # In production, Prometheus scraping requires a dedicated bearer token or
        # an explicit scraper IP allowlist; fail closed when neither is configured.
        if cfg.get("ENV") == "production":
            metrics_token = str(cfg.get("METRICS_ACCESS_TOKEN") or "")
            allowed_ips = set(cfg.get("METRICS_ALLOWED_IPS") or [])
            auth_hdr = request.headers.get("Authorization", "")
            supplied = auth_hdr[7:] if auth_hdr.startswith("Bearer ") else ""
            token_ok = bool(metrics_token) and hmac.compare_digest(metrics_token, supplied)
            ip_ok = bool(allowed_ips) and (request.remote_addr or "") in allowed_ips
            if not (token_ok or ip_ok):
                return jsonify({"error": "not_found"}), 404
        m = compute_ops_qc_metrics(g.db)
        registry = CollectorRegistry()
        Gauge("khai_patients_total", "Total registered patients", registry=registry).set(m["patients_total"])
        Gauge("khai_cohort_completeness_pct", "Cohort completeness percentage", registry=registry).set(m["cohort_completeness_pct"])
        Gauge("khai_open_review_tasks", "Open review tasks", registry=registry).set(m["open_tasks"])
        Gauge("khai_critical_review_tasks", "Open critical tasks", registry=registry).set(m["critical_tasks"])
        Gauge("khai_open_med_discrepancies", "Open medication discrepancies", registry=registry).set(m["open_med_discrepancies"])
        Gauge("khai_pending_diagnostic_studies", "Diagnostic studies awaiting sign-off", registry=registry).set(m["pending_diagnostic_studies"])
        Gauge("khai_clinician_override_rate_pct", "Clinician override rate percentage", registry=registry).set(m["clinician_override_rate_pct"])
        Gauge("khai_news2_high_risk_patients", "Patients with NEWS2 high risk", registry=registry).set(m["news2_high_risk_patients"])
        Gauge("khai_sepsis_screening_concerns", "Patients with sepsis screening concerns", registry=registry).set(m["sepsis_screening_concerns"])
        adherence = adherence_summary(g.db)
        Gauge("khai_med_adherence_pct_7d", "Medication doses taken as a percentage of due doses (7d)", registry=registry).set(adherence["med_adherence_pct_7d"])
        Gauge("khai_med_on_time_pct_7d", "Medication doses taken within the scheduled window (7d)", registry=registry).set(adherence["med_on_time_pct_7d"])
        Gauge("khai_missed_doses_24h", "Medication doses missed in the last 24 hours", registry=registry).set(adherence["missed_doses_24h"])
        Gauge("khai_high_alert_missed_doses_24h", "High-alert medication doses missed in the last 24 hours", registry=registry).set(adherence["high_alert_missed_doses_24h"])
        Gauge("khai_adherence_alerts_open", "Open medication adherence review tasks", registry=registry).set(adherence["adherence_alerts_open"])
        sm = storage_metrics(g.db)
        Gauge("khai_storage_bytes", "SQLite database size in bytes", registry=registry).set(sm["db_bytes"])
        Gauge("khai_archive_candidates", "Records beyond the retention policy", registry=registry).set(sm["archive_candidates"])
        Gauge("khai_stale_sync_devices", "Active sync devices with no recent records", registry=registry).set(sm["stale_sync_devices"])
        Gauge("khai_sync_coverage_pct", "Patients with any synced day record", registry=registry).set(sm["sync_coverage_pct"])
        return Response(generate_latest(registry), mimetype=CONTENT_TYPE_LATEST)

    @app.get("/api/meta")
    def api_meta():
        reg_code = active_region_code(g.db)
        return jsonify(
            {
                "app": cfg["APP_NAME"],
                "version": cfg["VERSION"],
                "active_region": get_region(reg_code),
                "regions": list_regions(),
                "i18n": get_i18n_bundle(),
            }
        )

    # ── Authentication & Site Configuration ───────────────────────────────────

    def _login_account_key() -> str:
        """Per-account throttle key so brute force is bounded across source IPs.

        Hash the supplied username so raw (possibly PHI-like) login guesses are
        never persisted in a shared rate-limit backend.
        """
        body = request.get_json(silent=True) or {}
        username = str(body.get("username") or "").strip().lower()[:120]
        return f"account:{sha256_hex(username)}" if username else f"ip:{get_remote_address()}"

    def _audit_auth_event(conn, *, actor: str, role: str, action: str, detail: dict[str, Any]) -> None:
        if cfg.get("SHADOW_MODE"):
            # Keep the clinical DB byte-for-byte untouched in observe-only mode;
            # authentication evidence goes to the isolated shadow audit chain.
            from .shadow import append_shadow_audit, connect_shadow_db

            sconn = connect_shadow_db(cfg["SHADOW_DB_PATH"])
            try:
                append_shadow_audit(
                    sconn,
                    actor=actor,
                    role=role,
                    action=action,
                    resource_type="session",
                    resource_id=actor,
                    detail={"shadow_mode": True, **detail},
                )
                sconn.commit()
            finally:
                sconn.close()
        else:
            append_audit(
                conn,
                actor=actor,
                role=role,
                action=action,
                resource_type="session",
                resource_id=actor,
                region_code=active_region_code(conn),
                detail=detail,
            )
            conn.commit()

    @app.post("/api/auth/login")
    @limiter.limit("10 per minute")
    @limiter.limit("10 per minute", key_func=_login_account_key)
    def login():
        body = request.get_json(silent=True) or {}
        username = (body.get("username") or "").strip()
        password = body.get("password") or ""
        user = g.db.execute("SELECT * FROM users WHERE username = ? AND active = 1", (username,)).fetchone()
        # verify_password performs constant-work scrypt on unknown/inactive/IdP-managed
        # hashes too, reducing timing-based staff account enumeration.
        if not (user and verify_password(password, user["password_hash"])):
            _audit_auth_event(
                g.db,
                # Unknown username is never written verbatim into the audit log,
                # keeping failed-login evidence PHI-free.
                actor=user["username"] if user else "unknown",
                role=user["role"] if user else "unknown",
                action="staff_login_failed",
                detail={"reason": "invalid_credentials"},
            )
            return jsonify({"error": "invalid_credentials", "message": "Invalid username or password"}), 401
        upgraded = False
        if not cfg.get("SHADOW_MODE") and needs_password_rehash(user["password_hash"]):
            g.db.execute(
                "UPDATE users SET password_hash = ? WHERE username = ?",
                (hash_password(password), user["username"]),
            )
            upgraded = True
        user_dict = {
            "username": user["username"],
            "display_name": user["display_name"],
            "role": user["role"],
            "department": user["department"],
            "token_version": int(user["token_version"] or 1),
        }
        token = issue_jwt(user_dict, cfg["JWT_SECRET"])
        _audit_auth_event(
            g.db,
            actor=user["username"],
            role=user["role"],
            action="staff_login",
            detail={"department": user["department"], **({"password_hash_upgraded": True} if upgraded else {})},
        )
        return jsonify({"token": token, "user": user_dict})

    # ── Bedside Toolkit & Clinical Learning (staff) ───────────────────────────

    @app.get("/api/toolkit/meta")
    @require_roles("clinician", "pharmacist", "radiologist_mdt", "coordinator", "admin")
    def toolkit_meta():
        try:
            require_toolkit_feature(g.db)
        except ToolkitError as exc:
            return toolkit_error(exc)
        data = build_toolkit_meta()
        data["features"] = {"clinical_toolkit": True}
        return jsonify(data)

    @app.get("/api/toolkit/references")
    @require_roles("clinician", "pharmacist", "radiologist_mdt", "coordinator", "admin")
    def toolkit_references():
        try:
            require_toolkit_feature(g.db)
        except ToolkitError as exc:
            return toolkit_error(exc)
        category = (request.args.get("category") or "").strip().lower() or None
        return jsonify({"cards": list_reference_cards(category), "category": category})

    @app.get("/api/toolkit/playbooks")
    @require_roles("clinician", "pharmacist", "radiologist_mdt", "coordinator", "admin")
    def toolkit_playbooks():
        try:
            require_toolkit_feature(g.db)
        except ToolkitError as exc:
            return toolkit_error(exc)
        category = (request.args.get("category") or "").strip().lower() or None
        return jsonify({"playbooks": list_playbooks(category), "category": category})

    @app.get("/api/toolkit/ecg/rhythms")
    @require_roles("clinician", "pharmacist", "radiologist_mdt", "coordinator", "admin")
    def toolkit_ecg_rhythms():
        try:
            require_toolkit_feature(g.db)
        except ToolkitError as exc:
            return toolkit_error(exc)
        category = (request.args.get("category") or "").strip().lower() or None
        return jsonify({"rhythms": list_ecg_rhythms(category), "category": category})

    @app.get("/api/toolkit/ecg/drill")
    @require_roles("clinician", "pharmacist", "radiologist_mdt", "coordinator", "admin")
    def toolkit_ecg_drill():
        try:
            require_toolkit_feature(g.db)
            stats = ecg_drill_stats(g.db, username=g.user["username"])
            drill = build_ecg_drill(
                secret=cfg["JWT_SECRET"],
                username=g.user["username"],
                index=stats["attempts"],
            )
            drill["stats"] = stats
        except ToolkitError as exc:
            return toolkit_error(exc)
        return jsonify(drill)

    @app.post("/api/toolkit/ecg/drill/answer")
    @require_roles("clinician", "pharmacist", "radiologist_mdt", "coordinator", "admin")
    def toolkit_ecg_drill_answer():
        body = request.get_json(silent=True) or {}
        try:
            require_toolkit_feature(g.db)
            result = answer_ecg_drill(
                g.db,
                drill_id=body.get("drill_id") or "",
                selected=body.get("selected"),
                secret=cfg["JWT_SECRET"],
                username=g.user["username"],
                role=g.user["role"],
                region_code=active_region_code(g.db),
            )
        except ToolkitError as exc:
            return toolkit_error(exc)
        return jsonify(result)

    @app.post("/api/toolkit/calculators/<code>")
    @require_roles("clinician", "pharmacist", "radiologist_mdt", "coordinator", "admin")
    def toolkit_run_calculator(code: str):
        body = request.get_json(silent=True) or {}
        try:
            require_toolkit_feature(g.db)
            result = toolkit_calculate(
                g.db,
                code=code,
                inputs=body.get("inputs") or {},
                actor=g.user["username"],
                role=g.user["role"],
                region_code=active_region_code(g.db),
            )
        except ToolkitError as exc:
            return toolkit_error(exc)
        return jsonify(result)

    @app.get("/api/toolkit/case-of-day")
    @require_roles("clinician", "pharmacist", "radiologist_mdt", "coordinator", "admin")
    def toolkit_case_of_day():
        try:
            require_toolkit_feature(g.db)
            data = get_case_of_day(g.db, username=g.user["username"])
        except ToolkitError as exc:
            return toolkit_error(exc)
        return jsonify(data)

    @app.post("/api/toolkit/case-of-day")
    @require_roles("clinician", "pharmacist", "radiologist_mdt", "coordinator", "admin")
    def toolkit_answer_case():
        body = request.get_json(silent=True) or {}
        try:
            require_toolkit_feature(g.db)
            result = submit_case_answer(
                g.db,
                username=g.user["username"],
                selected_index=body.get("selected_index"),
                role=g.user["role"],
                region_code=active_region_code(g.db),
            )
        except ToolkitError as exc:
            return toolkit_error(exc)
        return jsonify(result)

    # ── Patient Portal (separate patient-scoped session) ──────────────────────

    @app.get("/api/portal/meta")
    def portal_meta():
        demo = None
        # Seeded demo credentials are advertised only for loopback development;
        # production forbids SEED_DEMO and non-loopback dev hosts never publish them.
        if cfg.get("SEED_DEMO") and cfg.get("HOST", "127.0.0.1") in ("127.0.0.1", "localhost", "::1"):
            row = g.db.execute(
                "SELECT token_uid, code FROM patient_portal_tokens WHERE token_digest = ? AND status = 'active'",
                (sha256_hex(DEMO_PORTAL_CODE),),
            ).fetchone()
            if row:
                demo = {
                    "access_code": DEMO_PORTAL_CODE,
                    "pin": DEMO_PORTAL_PIN,
                    "code": row["code"],
                    "notice": "Seeded demo access. Disable KHAI_SEED_DEMO for production.",
                }
        return jsonify(
            {
                "app": cfg["APP_NAME"],
                "version": cfg["VERSION"],
                "demo": demo,
                "i18n": get_i18n_bundle(),
                "session_hours": max(1, int(cfg.get("PATIENT_PORTAL_SESSION_HOURS", 2))),
                "nutrition_enabled": bool(cfg.get("NUTRITION_ENABLED", False)),
            }
        )

    @app.post("/api/portal/login")
    @limiter.limit("10 per minute")
    def portal_login():
        body = request.get_json(silent=True) or {}
        try:
            require_feature(g.db, "patient_portal")
            row = authenticate_access(
                g.db,
                access_code=body.get("access_code") or "",
                pin=body.get("pin") or "",
                ip_address=client_ip(),
                region_code=active_region_code(g.db),
            )
        except PortalError as exc:
            return portal_error(exc)
        ttl_hours = max(1, int(cfg.get("PATIENT_PORTAL_SESSION_HOURS", 2)))
        token = issue_session(row["code"], row["token_uid"], cfg["JWT_SECRET"], ttl_hours=ttl_hours)
        g.db.commit()
        return jsonify(
            {
                "token": token,
                "expires_in_hours": ttl_hours,
                "patient": {"code": row["code"], "label": row["label"]},
            }
        )

    @app.get("/api/portal/summary")
    @require_portal_session
    def portal_summary():
        try:
            summary = build_portal_summary(g.db, g.crypto, g.portal["code"])
        except PortalError as exc:
            return portal_error(exc)
        engagement, _reason = check_patient_feature_entitlement(g.db, g.portal["code"], "patient_engagement")
        cg_ok, _cg_reason = check_patient_feature_entitlement(g.db, g.portal["code"], "caregiver_circle")
        fhir_ok, _fhir_reason = check_patient_feature_entitlement(g.db, g.portal["code"], "fhir_everything")
        summary["features"] = {
            "patient_portal": True,
            "patient_engagement": bool(engagement),
            "caregiver_circle": bool(cg_ok),
            "fhir_everything": bool(fhir_ok),
        }
        summary["teleconsult_credits"] = get_teleconsult_credits(g.db, g.portal["code"])
        if not engagement:
            summary["checkins"] = []
            summary["requests"] = []
            summary["care_gaps"] = []
        g.db.commit()
        return jsonify(summary)

    @app.post("/api/portal/checkins")
    @require_portal_session
    def portal_checkin():
        try:
            ok, reason = check_patient_feature_entitlement(g.db, g.portal["code"], "patient_engagement")
            if not ok:
                raise PortalError(reason, status=402, code="entitlement_required")
            result = submit_checkin(
                g.db,
                code=g.portal["code"],
                body=request.get_json(silent=True) or {},
                actor=f"patient:{g.portal['code']}",
                role="patient",
                region_code=active_region_code(g.db),
            )
        except PortalError as exc:
            return portal_error(exc)
        g.db.commit()
        return jsonify(result), 201

    @app.post("/api/portal/refills")
    @require_portal_session
    def portal_refill():
        try:
            ok, reason = check_patient_feature_entitlement(g.db, g.portal["code"], "patient_engagement")
            if not ok:
                raise PortalError(reason, status=402, code="entitlement_required")
            result = create_refill_request(
                g.db,
                code=g.portal["code"],
                body=request.get_json(silent=True) or {},
                actor=f"patient:{g.portal['code']}",
                role="patient",
                region_code=active_region_code(g.db),
            )
        except PortalError as exc:
            return portal_error(exc)
        g.db.commit()
        return jsonify(result), 201

    @app.get("/api/portal/appointments/suggestions")
    @require_portal_session
    def portal_appointment_suggestions():
        try:
            ok, reason = check_patient_feature_entitlement(g.db, g.portal["code"], "patient_engagement")
            if not ok:
                raise PortalError(reason, status=402, code="entitlement_required")
            return jsonify(suggest_appointment_slots(
                g.db,
                code=g.portal["code"],
                requested_for=request.args.get("requested_for") or "",
                window=request.args.get("window") or "any",
            ))
        except PortalError as exc:
            return portal_error(exc)

    @app.post("/api/portal/appointments")
    @require_portal_session
    def portal_appointment():
        body = request.get_json(silent=True) or {}
        try:
            ok, reason = check_patient_feature_entitlement(g.db, g.portal["code"], "patient_engagement")
            if not ok:
                raise PortalError(reason, status=402, code="entitlement_required")
            credits_left = None
            if body.get("use_credit"):
                try:
                    credits_left = consume_teleconsult_credit(
                        g.db,
                        g.portal["code"],
                        reason=body.get("reason") or "tele-consult appointment",
                        region_code=active_region_code(g.db),
                    )
                except ValueError as exc:
                    return jsonify({"error": "no_credits", "message": str(exc)}), 402
            result = create_appointment_request(
                g.db,
                code=g.portal["code"],
                body=body,
                actor=f"patient:{g.portal['code']}",
                role="patient",
                region_code=active_region_code(g.db),
            )
            if credits_left is not None:
                result["teleconsult_credits_remaining"] = credits_left
        except PortalError as exc:
            return portal_error(exc)
        g.db.commit()
        return jsonify(result), 201

    @app.post("/api/portal/appointments/<request_uid>/confirm")
    @require_portal_session
    def portal_appointment_confirm(request_uid: str):
        try:
            ok, reason = check_patient_feature_entitlement(g.db, g.portal["code"], "patient_engagement")
            if not ok:
                raise PortalError(reason, status=402, code="entitlement_required")
            result = confirm_appointment_request_by_patient(
                g.db,
                code=g.portal["code"],
                request_uid=request_uid,
                actor=f"patient:{g.portal['code']}",
                role="patient",
                region_code=active_region_code(g.db),
            )
        except PortalError as exc:
            return portal_error(exc)
        g.db.commit()
        return jsonify(result)

    @app.post("/api/portal/doses/<int:dose_id>/record")
    @require_portal_session
    def portal_record_dose(dose_id: int):
        body = request.get_json(silent=True) or {}
        try:
            ok, reason = check_patient_feature_entitlement(g.db, g.portal["code"], "patient_engagement")
            if not ok:
                raise PortalError(reason, status=402, code="entitlement_required")
            result = record_patient_dose(
                g.db,
                code=g.portal["code"],
                dose_id=dose_id,
                action=body.get("action") or "",
                notes=body.get("notes") or "",
                actor=f"patient:{g.portal['code']}",
                role="patient",
                region_code=active_region_code(g.db),
            )
        except PortalError as exc:
            return portal_error(exc)
        g.db.commit()
        return jsonify(result)

    @app.post("/api/portal/readings")
    @require_portal_session
    def portal_record_vitals():
        ok, reason = check_patient_feature_entitlement(g.db, g.portal["code"], "patient_engagement")
        if not ok:
            return jsonify({"error": "entitlement_required", "message": reason}), 402
        body = request.get_json(silent=True) or {}
        try:
            res = record_portal_vitals(g.db, g.crypto, g.portal["code"], body, active_region_code(g.db))
        except ValueError as exc:
            return jsonify({"error": "invalid_reading", "message": str(exc)}), 400
        g.db.commit()
        return jsonify(res), 201

    @app.get("/api/portal/trends")
    @require_portal_session
    def portal_trends():
        ok, reason = check_patient_feature_entitlement(g.db, g.portal["code"], "patient_engagement")
        if not ok:
            return jsonify({"error": "entitlement_required", "message": reason}), 402
        return jsonify(get_portal_trends(g.db, g.crypto, g.portal["code"]))

    @app.post("/api/portal/nutrition/analyses")
    @limiter.limit("20 per minute")
    @require_portal_session
    def portal_nutrition_upload():
        if not cfg.get("NUTRITION_ENABLED", False):
            return nutrition_unavailable()
        try:
            result = save_upload(
                g.db, cfg.get("NUTRITION_UPLOAD_DIR", ""), int(cfg.get("NUTRITION_MAX_IMAGE_BYTES", 10 * 1024 * 1024)),
                code=g.portal["code"], scope="portal",
                actor=f"patient:{g.portal['code']}", role="patient",
                region_code=active_region_code(g.db),
                file_obj=request.files.get("image"),
                notes=request.form.get("notes") or "",
                locale=request.form.get("locale") or "",
                consent_ack=request.form.get("consent_ack"),
            )
        except NutritionError as exc:
            return nutrition_error(exc)
        g.db.commit()
        return jsonify(result), 201

    @app.get("/api/portal/nutrition/analyses")
    @require_portal_session
    def portal_nutrition_list():
        if not cfg.get("NUTRITION_ENABLED", False):
            return nutrition_unavailable()
        try:
            limit = int(request.args.get("limit") or 20)
        except (TypeError, ValueError):
            limit = 20
        return jsonify({"analyses": list_analyses(g.db, g.portal["code"], limit=limit)})

    @app.get("/api/portal/nutrition/analyses/<analysis_uid>")
    @require_portal_session
    def portal_nutrition_detail(analysis_uid: str):
        if not cfg.get("NUTRITION_ENABLED", False):
            return nutrition_unavailable()
        try:
            return jsonify(get_analysis(g.db, analysis_uid, code=g.portal["code"]))
        except NutritionError as exc:
            return nutrition_error(exc)

    @app.get("/api/portal/nutrition/analyses/<analysis_uid>/image")
    @require_portal_session
    def portal_nutrition_image(analysis_uid: str):
        if not cfg.get("NUTRITION_ENABLED", False):
            return nutrition_unavailable()
        try:
            row = load_record(g.db, analysis_uid, code=g.portal["code"])
        except NutritionError as exc:
            return nutrition_error(exc)
        return nutrition_image_response(row, f"patient:{g.portal['code']}", "patient", "nutrition_image_viewed")

    @app.post("/api/portal/verify-dispense-qr")
    @require_portal_session
    def portal_verify_qr():
        body = request.get_json(silent=True) or {}
        try:
            res = verify_dispense_qr_for_patient(g.db, g.portal["code"], body.get("qr_token") or "", active_region_code(g.db))
        except ValueError as exc:
            return jsonify({"error": "invalid_qr", "message": str(exc)}), 400
        except LookupError as exc:
            return jsonify({"error": "not_found", "message": str(exc)}), 404
        g.db.commit()
        return jsonify(res)

    @app.get("/api/portal/emergency-card.pdf")
    @limiter.limit("30 per minute")
    @require_portal_session
    def portal_emergency_card():
        pdf_bytes = generate_patient_emergency_card_pdf(g.db, g.portal["code"])
        return Response(
            pdf_bytes,
            mimetype="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="khai-emergency-card-{g.portal["code"]}.pdf"'},
        )

    @app.get("/api/portal/fhir")
    @limiter.limit("30 per minute")
    @require_portal_session
    def portal_portable_fhir():
        ok, reason = check_patient_feature_entitlement(g.db, g.portal["code"], "fhir_everything")
        if not ok:
            return jsonify({"error": "entitlement_required", "message": reason}), 402
        bundle = build_patient_portable_fhir(g.db, g.portal["code"])
        append_audit(
            g.db,
            actor=f"patient:{g.portal['code']}",
            role="patient",
            action="patient_portable_fhir_exported",
            resource_type="patient",
            resource_id=g.portal["code"],
            region_code=active_region_code(g.db),
            detail={"total_resources": bundle["total"]},
        )
        g.db.commit()
        return jsonify(bundle)

    @app.get("/api/portal/credits")
    @require_portal_session
    def portal_credits():
        return jsonify({"code": g.portal["code"], "teleconsult_credits": get_teleconsult_credits(g.db, g.portal["code"])})

    @app.post("/api/portal/topup")
    @require_portal_session
    def portal_topup():
        body = request.get_json(silent=True) or {}
        try:
            order = create_portal_topup_order(
                g.db,
                cfg,
                code=g.portal["code"],
                kind=str(body.get("kind") or "credits_3"),
                region_code=str(body.get("region_code") or active_region_code(g.db)),
                payment_method=str(body.get("payment_method") or "stripe_card"),
            )
        except KeyError:
            return jsonify({"error": "not_found"}), 404
        except ValueError as exc:
            return jsonify({"error": "invalid_topup", "message": str(exc)}), 400
        g.db.commit()
        return jsonify({"ok": True, "order": order}), 201

    @app.post("/api/portal/topup/<order_uid>/confirm-sandbox")
    @require_portal_session
    def portal_topup_confirm_sandbox(order_uid: str):
        order = g.db.execute("SELECT * FROM consumer_orders WHERE order_uid = ?", (order_uid,)).fetchone()
        if not order or order["participant_code"] != g.portal["code"]:
            return jsonify({"error": "not_found"}), 404
        if order["provider_mode"] != "sandbox":
            return jsonify({"error": "not_sandbox", "message": "Live orders must settle via payment webhook"}), 400
        if order["status"] != "active":
            hook_payload = json.dumps(
                {
                    "event_id": f"sandbox_topup_{order['order_uid']}",
                    "provider": order["payment_method"],
                    "event_type": "payment.succeeded",
                    "invoice_uid": order["invoice_uid"],
                }
            ).encode("utf-8")
            sig = sign_webhook_payload(hook_payload, cfg["PAYMENT_WEBHOOK_SECRET"])
            process_payment_webhook(g.db, hook_payload, sig, cfg["PAYMENT_WEBHOOK_SECRET"])
            g.db.commit()
        return jsonify(
            {
                "ok": True,
                "order_uid": order_uid,
                "teleconsult_credits": get_teleconsult_credits(g.db, g.portal["code"]),
            }
        )

    @app.get("/api/portal/caregivers")
    @require_portal_session
    def portal_list_caregivers():
        return jsonify({"caregivers": list_caregivers(g.db, g.portal["code"])})

    @app.post("/api/portal/caregivers")
    @require_portal_session
    def portal_add_caregiver():
        ok, reason = check_patient_feature_entitlement(g.db, g.portal["code"], "caregiver_circle")
        if not ok:
            return jsonify({"error": "entitlement_required", "message": reason}), 402
        body = request.get_json(silent=True) or {}
        try:
            res = issue_caregiver_invite(
                g.db,
                code=g.portal["code"],
                caregiver_name=body.get("caregiver_name") or "",
                relationship=body.get("relationship") or "Family",
                consent_scopes=body.get("consent_scopes"),
                actor=f"patient:{g.portal['code']}",
                region_code=active_region_code(g.db),
            )
        except ValueError as exc:
            return jsonify({"error": "bad_request", "message": str(exc)}), 400
        except PermissionError as exc:
            return jsonify({"error": "consent_required", "message": str(exc)}), 403
        g.db.commit()
        return jsonify(res), 201

    @app.post("/api/portal/caregivers/<caregiver_uid>/scopes")
    @require_portal_session
    def portal_update_caregiver_scopes(caregiver_uid: str):
        body = request.get_json(silent=True) or {}
        try:
            res = update_caregiver_scopes(
                g.db,
                code=g.portal["code"],
                caregiver_uid=caregiver_uid,
                consent_scopes=body.get("consent_scopes"),
                actor=f"patient:{g.portal['code']}",
                region_code=active_region_code(g.db),
            )
        except LookupError as exc:
            return jsonify({"error": "not_found", "message": str(exc)}), 404
        except ValueError as exc:
            return jsonify({"error": "bad_request", "message": str(exc)}), 400
        except PermissionError as exc:
            return jsonify({"error": "forbidden", "message": str(exc)}), 403
        g.db.commit()
        return jsonify(res)

    @app.post("/api/portal/caregivers/<caregiver_uid>/revoke")
    @require_portal_session
    def portal_revoke_caregiver(caregiver_uid: str):
        try:
            res = revoke_caregiver_access(
                g.db,
                code=g.portal["code"],
                caregiver_uid=caregiver_uid,
                actor=f"patient:{g.portal['code']}",
                region_code=active_region_code(g.db),
            )
        except LookupError as exc:
            return jsonify({"error": "not_found", "message": str(exc)}), 404
        except PermissionError as exc:
            return jsonify({"error": "forbidden", "message": str(exc)}), 403
        g.db.commit()
        return jsonify(res)

    @app.get("/api/caregiver/summary")
    def caregiver_summary():
        hdr = request.headers.get("Authorization", "")
        raw = hdr[7:].strip() if hdr.startswith("Bearer ") else (request.headers.get("X-Caregiver-Code") or "").strip()
        if not raw:
            return jsonify({"error": "unauthorized", "message": "Caregiver access code required"}), 401
        try:
            digest = get_caregiver_digest(g.db, raw)
        except PermissionError as exc:
            return jsonify({"error": "forbidden", "message": str(exc)}), 403
        return jsonify(digest)

    @app.get("/api/patient-portal/overview")
    @require_roles("coordinator", "clinician", "pharmacist", "admin")
    def patient_portal_overview():
        code = (request.args.get("code") or "").strip().upper() or None
        try:
            require_feature(g.db, "patient_portal")
            data = list_staff_overview(g.db, code=code)
        except PortalError as exc:
            return portal_error(exc)
        engagement, _reason = check_entitlement(g.db, feature="patient_engagement")
        data["features"] = {"patient_portal": True, "patient_engagement": bool(engagement)}
        return jsonify(data)

    @app.post("/api/patients/<code>/portal-access")
    @require_roles("coordinator", "clinician", "admin")
    def patient_portal_issue(code: str):
        body = request.get_json(silent=True) or {}
        try:
            result = issue_access(
                g.db,
                code=code,
                actor=g.user["username"],
                role=g.user["role"],
                region_code=active_region_code(g.db),
                label=body.get("label") or "Patient portal",
                ttl_hours=body.get("ttl_hours") or cfg.get("PATIENT_PORTAL_INVITE_HOURS", 72),
                pin=body.get("pin"),
            )
        except PortalError as exc:
            return portal_error(exc)
        g.db.commit()
        return jsonify(result), 201

    @app.post("/api/patient-portal/tokens/<token_uid>/revoke")
    @require_roles("coordinator", "clinician", "admin")
    def patient_portal_revoke(token_uid: str):
        try:
            result = revoke_access(
                g.db,
                token_uid=token_uid,
                actor=g.user["username"],
                role=g.user["role"],
                region_code=active_region_code(g.db),
            )
        except PortalError as exc:
            return portal_error(exc)
        g.db.commit()
        return jsonify(result)

    @app.post("/api/patient-portal/requests/<request_uid>/resolve")
    @require_roles("coordinator", "clinician", "pharmacist", "admin")
    def patient_portal_resolve_request(request_uid: str):
        body = request.get_json(silent=True) or {}
        try:
            result = resolve_request(
                g.db,
                request_uid=request_uid,
                status=body.get("status") or "",
                note=body.get("note") or "",
                actor=g.user["username"],
                role=g.user["role"],
                region_code=active_region_code(g.db),
                scheduled_for=body.get("scheduled_for") or "",
                followup_channel=body.get("followup_channel") or "",
            )
        except PortalError as exc:
            return portal_error(exc)
        g.db.commit()
        return jsonify(result)

    @app.post("/api/patient-portal/checkins/<checkin_uid>/review")
    @require_roles("clinician", "admin")
    def patient_portal_review_checkin(checkin_uid: str):
        body = request.get_json(silent=True) or {}
        try:
            result = review_checkin(
                g.db,
                checkin_uid=checkin_uid,
                note=body.get("note") or "",
                actor=g.user["username"],
                role=g.user["role"],
                region_code=active_region_code(g.db),
            )
        except PortalError as exc:
            return portal_error(exc)
        g.db.commit()
        return jsonify(result)

    @app.post("/api/patients/<code>/nutrition/analyses")
    @limiter.limit("20 per minute")
    @require_roles("coordinator", "clinician", "pharmacist", "admin")
    def staff_nutrition_upload(code: str):
        if not cfg.get("NUTRITION_ENABLED", False):
            return nutrition_unavailable()
        try:
            result = save_upload(
                g.db, cfg.get("NUTRITION_UPLOAD_DIR", ""), int(cfg.get("NUTRITION_MAX_IMAGE_BYTES", 10 * 1024 * 1024)),
                code=code, scope="clinic",
                actor=g.user["username"], role=g.user["role"],
                region_code=active_region_code(g.db),
                file_obj=request.files.get("image"),
                notes=request.form.get("notes") or "",
                locale=request.form.get("locale") or "",
                consent_ack=request.form.get("consent_ack"),
            )
        except NutritionError as exc:
            return nutrition_error(exc)
        g.db.commit()
        return jsonify(result), 201

    @app.get("/api/patients/<code>/nutrition/analyses")
    @require_roles("coordinator", "clinician", "pharmacist", "admin")
    def staff_nutrition_list(code: str):
        if not cfg.get("NUTRITION_ENABLED", False):
            return nutrition_unavailable()
        if not g.db.execute("SELECT code FROM patients WHERE code = ?", (code,)).fetchone():
            return jsonify({"error": "not_found", "message": "Patient not found"}), 404
        try:
            limit = int(request.args.get("limit") or 20)
        except (TypeError, ValueError):
            limit = 20
        return jsonify({"analyses": list_analyses(g.db, code, limit=limit)})

    @app.get("/api/nutrition/analyses/<analysis_uid>")
    @require_roles("coordinator", "clinician", "pharmacist", "admin")
    def staff_nutrition_detail(analysis_uid: str):
        if not cfg.get("NUTRITION_ENABLED", False):
            return nutrition_unavailable()
        try:
            return jsonify(get_analysis(g.db, analysis_uid))
        except NutritionError as exc:
            return nutrition_error(exc)

    @app.get("/api/nutrition/analyses/<analysis_uid>/image")
    @require_roles("coordinator", "clinician", "pharmacist", "admin")
    def staff_nutrition_image(analysis_uid: str):
        if not cfg.get("NUTRITION_ENABLED", False):
            return nutrition_unavailable()
        try:
            row = load_record(g.db, analysis_uid)
        except NutritionError as exc:
            return nutrition_error(exc)
        return nutrition_image_response(row, g.user["username"], g.user["role"], "nutrition_image_viewed")

    @app.post("/api/nutrition/analyses/<analysis_uid>/review")
    @require_roles("clinician", "admin")
    def staff_nutrition_review(analysis_uid: str):
        if not cfg.get("NUTRITION_ENABLED", False):
            return nutrition_unavailable()
        body = request.get_json(silent=True) or {}
        try:
            result = review_analysis(
                g.db, analysis_uid, note=body.get("note") or "",
                actor=g.user["username"], role=g.user["role"],
                region_code=active_region_code(g.db),
            )
        except NutritionError as exc:
            return nutrition_error(exc)
        g.db.commit()
        return jsonify(result)

    @app.post("/api/prescription-review/intake")
    @require_roles("coordinator", "clinician", "pharmacist", "admin")
    def prescription_intake():
        """Local-only paper-prescription image intake. No OCR or interpretation."""
        if not cfg.get("PRESCRIPTION_REVIEW_ENABLED", False):
            return prescription_unavailable()
        try:
            result = store_intake(
                g.db, cfg.get("PRESCRIPTION_UPLOAD_DIR", ""),
                int(cfg.get("PRESCRIPTION_MAX_IMAGE_BYTES", 10 * 1024 * 1024)),
                code=request.form.get("code") or "",
                actor=g.user["username"], role=g.user["role"],
                region_code=active_region_code(g.db),
                file_obj=request.files.get("image"),
                notes=request.form.get("notes") or "",
                authorisation_ack=request.form.get("authorisation_ack"),
            )
        except PrescriptionReviewError as exc:
            return prescription_error(exc)
        g.db.commit()
        return jsonify(result), 201

    @app.get("/api/prescription-review/records")
    @require_roles("clinician", "pharmacist", "admin")
    def prescription_records():
        if not cfg.get("PRESCRIPTION_REVIEW_ENABLED", False):
            return prescription_unavailable()
        code = (request.args.get("code") or "").strip()
        if not code:
            return jsonify({"error": "bad_request", "message": "Patient code is required."}), 400
        return jsonify({
            "records": list_prescription_records(g.db, code, limit=int(request.args.get("limit", 20))),
            "ocr_enabled": False,
            "interpretation_enabled": False,
        })

    @app.get("/api/prescription-review/records/<record_uid>")
    @require_roles("clinician", "pharmacist", "admin")
    def prescription_record_detail(record_uid: str):
        if not cfg.get("PRESCRIPTION_REVIEW_ENABLED", False):
            return prescription_unavailable()
        try:
            return jsonify(get_prescription_record(g.db, record_uid))
        except PrescriptionReviewError as exc:
            return prescription_error(exc)

    @app.get("/api/prescription-review/records/<record_uid>/image")
    @require_roles("clinician", "pharmacist", "admin")
    def prescription_record_image(record_uid: str):
        if not cfg.get("PRESCRIPTION_REVIEW_ENABLED", False):
            return prescription_unavailable()
        try:
            row = load_prescription_record(g.db, record_uid)
        except PrescriptionReviewError as exc:
            return prescription_error(exc)
        return prescription_image_response(row, g.user["username"], g.user["role"])

    @app.post("/api/prescription-review/records/<record_uid>/transcribe")
    @require_roles("clinician", "pharmacist")
    def prescription_record_transcribe(record_uid: str):
        if not cfg.get("PRESCRIPTION_REVIEW_ENABLED", False):
            return prescription_unavailable()
        body = request.get_json(silent=True) or {}
        try:
            result = transcribe_prescription(
                g.db, record_uid, payload=body,
                actor=g.user["username"], role=g.user["role"],
                region_code=active_region_code(g.db),
            )
        except PrescriptionReviewError as exc:
            return prescription_error(exc)
        g.db.commit()
        return jsonify(result)

    @app.post("/api/prescription-review/records/<record_uid>/verify")
    @require_roles("clinician", "pharmacist")
    def prescription_record_verify(record_uid: str):
        if not cfg.get("PRESCRIPTION_REVIEW_ENABLED", False):
            return prescription_unavailable()
        body = request.get_json(silent=True) or {}
        try:
            result = verify_prescription(
                g.db, record_uid, payload=body,
                actor=g.user["username"], role=g.user["role"],
                region_code=active_region_code(g.db),
            )
        except PrescriptionReviewError as exc:
            return prescription_error(exc)
        g.db.commit()
        return jsonify(result)

    @app.get("/api/admin/prescription-review/summary")
    @require_roles("admin")
    def admin_prescription_review_summary():
        """PHI-free aggregate counts of the manual transcription workspace."""
        return jsonify(prescription_summary(g.db))

    @app.post("/api/auth/change-password")
    @limiter.limit("5 per minute")
    @require_roles()
    def change_password():
        body = request.get_json(silent=True) or {}
        cur_pw = body.get("current_password") or ""
        new_pw = body.get("new_password") or ""
        if len(new_pw) < 12 or len(new_pw.encode("utf-8")) > 1024:
            return jsonify({"error": "weak_password", "message": "New password must be 12-1024 characters"}), 400
        row = g.db.execute(
            "SELECT password_hash, display_name, role, department, token_version FROM users WHERE username = ?",
            (g.user["username"],),
        ).fetchone()
        if not row or row["password_hash"] == "idp_managed_no_local_password":
            return jsonify({"error": "idp_managed_account", "message": "Password rotation is not available for IdP-managed accounts"}), 403
        if not verify_password(cur_pw, row["password_hash"]):
            return jsonify({"error": "invalid_credentials", "message": "Current password is incorrect"}), 401
        new_version = int(row["token_version"] or 1) + 1
        g.db.execute(
            "UPDATE users SET password_hash = ?, token_version = ? WHERE username = ?",
            (hash_password(new_pw), new_version, g.user["username"]),
        )
        append_audit(
            g.db,
            actor=g.user["username"],
            role=g.user["role"],
            action="password_rotated",
            resource_type="user",
            resource_id=g.user["username"],
            region_code=active_region_code(g.db),
            detail={"other_sessions_revoked": True},
        )
        g.db.commit()
        token = issue_jwt(
            {
                "username": g.user["username"],
                "display_name": row["display_name"],
                "role": row["role"],
                "department": row["department"],
                "token_version": new_version,
            },
            cfg["JWT_SECRET"],
        )
        return jsonify({"ok": True, "token": token, "other_sessions_revoked": True})

    @app.get("/api/admin/users")
    @require_roles("admin")
    def list_users():
        rows = [
            dict(r)
            for r in g.db.execute(
                "SELECT username, display_name, role, department, active, created_at FROM users ORDER BY username ASC"
            ).fetchall()
        ]
        return jsonify({"users": rows})

    @app.post("/api/admin/users")
    @require_roles("admin")
    def upsert_user():
        body = request.get_json(silent=True) or {}
        uname = (body.get("username") or "").strip()
        dname = (body.get("display_name") or "").strip()
        role = (body.get("role") or "").strip()
        dept = (body.get("department") or "General Medicine").strip()
        pw = body.get("password") or ""
        if not uname or not dname or role not in ROLES or len(pw) < 12 or len(pw.encode("utf-8")) > 1024:
            return (
                jsonify(
                    {
                        "error": "invalid_user",
                        "message": f"username, display_name, valid role {sorted(ROLES)}, and 12-1024 char password required",
                    }
                ),
                400,
            )
        try:
            pw_hash = hash_password(pw)
        except ValueError:
            return jsonify({"error": "invalid_user", "message": "Password must be 12-1024 characters"}), 400
        existing = g.db.execute(
            "SELECT username, token_version, password_hash FROM users WHERE username = ?",
            (uname,),
        ).fetchone()
        next_tv = int(existing["token_version"] or 1) + 1 if existing else 1
        g.db.execute(
            """INSERT INTO users (username, display_name, role, department, password_hash, active, created_at, token_version)
               VALUES (?, ?, ?, ?, ?, 1, ?, ?)
               ON CONFLICT(username) DO UPDATE SET
               display_name = excluded.display_name, role = excluded.role,
               department = excluded.department, password_hash = excluded.password_hash,
               active = 1, token_version = ?""",
            (uname, dname, role, dept, pw_hash, now_iso(), next_tv, next_tv),
        )
        if body.get("site_codes"):
            try:
                scope_res = assign_user_sites(
                    g.db, username=uname, site_codes=body["site_codes"],
                    actor=g.user["username"], role=g.user["role"],
                )
                assigned_sites = scope_res["site_codes"]
            except TenancyError as exc:
                g.db.rollback()
                return exc.to_response()
        else:
            assigned_sites = sorted(
                r["site_code"] for r in g.db.execute("SELECT site_code FROM tenant_sites WHERE active = 1").fetchall()
            )
            for site_code in assigned_sites:
                g.db.execute(
                    "INSERT OR IGNORE INTO user_site_scopes (username, site_code, created_at) VALUES (?, ?, ?)",
                    (uname, site_code, now_iso()),
                )
        append_audit(
            g.db,
            actor=g.user["username"],
            role=g.user["role"],
            action="staff_account_provisioned",
            resource_type="user",
            resource_id=uname,
            region_code=active_region_code(g.db),
            detail={
                "assigned_role": role,
                "department": dept,
                "site_codes": assigned_sites,
                "rotated_existing": bool(existing),
                "other_sessions_revoked": bool(existing),
            },
        )
        g.db.commit()
        payload = {"ok": True, "username": uname, "role": role, "site_codes": assigned_sites}
        # If an admin rotated their own credentials, issue a fresh bound token so the
        # current session is not stranded by the token_version bump.
        if uname == g.user.get("username"):
            payload["token"] = issue_jwt(
                {
                    "username": uname,
                    "display_name": dname,
                    "role": role,
                    "department": dept,
                    "token_version": next_tv,
                },
                cfg["JWT_SECRET"],
            )
            payload["other_sessions_revoked"] = bool(existing)
        return jsonify(payload), 201

    # ── Enterprise Identity / IGA hooks & scoped service identities (G-15/G-17) ─

    @app.get("/api/admin/identity/evidence")
    @require_roles("admin")
    def identity_evidence():
        return jsonify(compute_identity_evidence(cfg, g.db))

    @app.get("/api/admin/identity/audit.csv")
    @require_roles("admin")
    def identity_audit_export():
        body = identity_audit_csv(g.db)
        return Response(body, mimetype="text/csv; charset=utf-8", headers={
            "Content-Disposition": "attachment; filename=khai_identity_audit.csv"
        })

    @app.get("/api/admin/identity/service-identities")
    @require_roles("admin")
    def get_service_identities():
        return jsonify({
            "service_identities": list_service_identities(g.db),
            "allowed_scopes": sorted(SERVICE_SCOPES),
            "scope_descriptions": SCOPE_DESCRIPTIONS,
        })

    @app.post("/api/admin/identity/service-identities")
    @require_roles("admin")
    def create_service_identity():
        body = request.get_json(silent=True) or {}
        try:
            issued = issue_service_identity(
                g.db,
                name=body.get("name") or "",
                scopes=body.get("scopes") or [],
                ttl_minutes=body.get("ttl_minutes", cfg["SERVICE_IDENTITY_TTL_MINUTES"]),
                created_by=g.user["username"],
                actor_role=g.user["role"],
                region_code=active_region_code(g.db),
                max_ttl_minutes=cfg["SERVICE_IDENTITY_TTL_MINUTES"],
                site_codes=body.get("site_codes") or [],
            )
        except (ValueError, TenancyError) as exc:
            status = exc.status if isinstance(exc, TenancyError) else 400
            return jsonify({"error": "invalid_service_identity", "message": str(exc)}), status
        return jsonify(issued), 201

    @app.post("/api/admin/identity/service-identities/<int:identity_id>/revoke")
    @require_roles("admin")
    def revoke_service_token(identity_id: int):
        body = request.get_json(silent=True) or {}
        ok = revoke_service_identity(
            g.db,
            identity_id=identity_id,
            actor=g.user["username"],
            actor_role=g.user["role"],
            region_code=active_region_code(g.db),
            reason=str(body.get("reason") or ""),
        )
        if not ok:
            return jsonify({"error": "not_found", "message": "Service identity not found"}), 404
        return jsonify({"ok": True, "id": identity_id, "active": False})

    @app.post("/api/admin/identity/provision")
    @require_roles("admin")
    def idp_provision():
        body = request.get_json(silent=True) or {}
        try:
            res = provision_idp_user(
                g.db,
                external_id=str(body.get("external_id") or ""),
                username=str(body.get("username") or ""),
                display_name=str(body.get("display_name") or ""),
                role=body.get("role"),
                department=str(body.get("department") or "General Medicine"),
                groups=body.get("groups") or [],
                group_role_map=cfg.get("IDP_GROUP_ROLE_MAP") or {},
                actor=g.user["username"],
                actor_role=g.user["role"],
                region_code=active_region_code(g.db),
                secret=cfg["JWT_SECRET"],
                provider=str(body.get("identity_provider") or cfg.get("SSO_PROVIDER") or "oidc").strip().lower(),
                group_site_map=cfg.get("IDP_GROUP_SITE_MAP") or {},
            )
        except (ValueError, TenancyError) as exc:
            status = exc.status if isinstance(exc, TenancyError) else 400
            return jsonify({"error": "invalid_provisioning", "message": str(exc)}), status
        return jsonify({"ok": True, **res}), 201

    @app.post("/api/admin/identity/deprovision")
    @require_roles("admin")
    def idp_deprovision():
        body = request.get_json(silent=True) or {}
        try:
            res = deprovision_idp_user(
                g.db,
                username=str(body.get("username") or ""),
                actor=g.user["username"],
                actor_role=g.user["role"],
                region_code=active_region_code(g.db),
                reason=str(body.get("reason") or ""),
            )
        except ValueError as exc:
            return jsonify({"error": "invalid_deprovisioning", "message": str(exc)}), 400
        return jsonify(res)

    @app.post("/api/admin/identity/revoke-sessions")
    @require_roles("admin")
    def admin_revoke_sessions():
        body = request.get_json(silent=True) or {}
        try:
            res = revoke_user_sessions(
                g.db,
                username=str(body.get("username") or ""),
                actor=g.user["username"],
                actor_role=g.user["role"],
                region_code=active_region_code(g.db),
                reason=str(body.get("reason") or ""),
                all_users=bool(body.get("all_users")),
            )
        except ValueError as exc:
            return jsonify({"error": "invalid_revocation", "message": str(exc)}), 400
        # An admin revoking all sessions also invalidates their own current JWT.
        return jsonify(res)

    @app.post("/api/site/region")
    @require_roles("admin", "coordinator")
    def set_region():
        body = request.get_json(silent=True) or {}
        code = (body.get("region_code") or "").strip().upper()
        reg = get_region(code)
        if reg["code"] != code:
            return jsonify({"error": "invalid_region", "message": "Unknown region code"}), 400
        g.db.execute(
            "INSERT OR REPLACE INTO site_config (key, value, updated_at) VALUES ('active_region', ?, ?)",
            (code, now_iso()),
        )
        append_audit(
            g.db,
            actor=g.user["username"],
            role=g.user["role"],
            action="region_profile_changed",
            resource_type="site",
            resource_id=code,
            region_code=code,
            detail={"region_name": reg["name"], "fhir_profile": reg["fhir_profile"]},
        )
        g.db.commit()
        return jsonify({"ok": True, "active_region": reg})

    # ── G-16 Multi-site tenancy: hierarchy, site scopes, PHI-free rollup ───────

    @app.get("/api/admin/tenancy/hierarchy")
    @require_roles("admin", "coordinator")
    def tenancy_hierarchy_view():
        return jsonify(tenant_hierarchy(g.db))

    @app.post("/api/admin/tenancy/sites")
    @require_roles("admin")
    def tenancy_create_site():
        body = request.get_json(silent=True) or {}
        try:
            site = create_site(
                g.db,
                site_code=str(body.get("site_code") or ""),
                org_code=str(body.get("org_code") or "CHAIN-DEFAULT"),
                name=str(body.get("name") or ""),
                region_code=str(body.get("region_code") or cfg["DEFAULT_REGION"]),
                actor=g.user["username"],
                role=g.user["role"],
            )
        except TenancyError as exc:
            return exc.to_response()
        return jsonify({"ok": True, "site": site}), 201

    @app.post("/api/admin/tenancy/scope")
    @require_roles("admin")
    def tenancy_assign_scope():
        body = request.get_json(silent=True) or {}
        try:
            result = assign_user_sites(
                g.db,
                username=str(body.get("username") or ""),
                site_codes=list(body.get("site_codes") or []),
                actor=g.user["username"],
                role=g.user["role"],
            )
        except TenancyError as exc:
            return exc.to_response()
        return jsonify({"ok": True, **result})

    @app.get("/api/admin/tenancy/rollup")
    @require_roles("admin", "coordinator")
    def tenancy_rollup():
        try:
            target = selected_site(g.db, g.actor_sites, request.headers.get("X-Site-Code", "") or request.args.get("site_code", ""))
        except TenancyError as exc:
            return exc.to_response()
        report = site_kpi_rollup(g.db, [target] if target else g.actor_sites)
        append_audit(
            g.db,
            actor=g.user["username"],
            role=g.user["role"],
            action="chain_rollup_viewed",
            resource_type="tenancy_rollup",
            resource_id=target or "SCOPED_SITES",
            region_code=active_region_code(g.db),
            detail={"sites_visible": report["chain_totals"]["sites_visible"], "phi_free": True},
        )
        g.db.commit()
        return jsonify(report)

    @app.get("/api/admin/tenancy/evidence")
    @require_roles("admin", "coordinator")
    def tenancy_evidence():
        return jsonify(compute_tenancy_evidence(g.db))

    # ── Command Center & Multi-Agent Orchestrator ─────────────────────────────

    @app.get("/api/dashboard")
    @require_roles()
    def dashboard():
        from .tenancy import site_in_clause

        site_scope = site_in_clause(g.actor_sites, selected=g.selected_site)
        code_sql, code_params = code_scope_clause(g.actor_sites, selected=g.selected_site)
        metrics_data = compute_ops_qc_metrics(g.db, site_scope=site_scope)
        tasks = [
            dict(r)
            for r in g.db.execute(
                f"""SELECT * FROM review_tasks WHERE {code_sql}
                   ORDER BY CASE status WHEN 'open' THEN 0 ELSE 1 END,
                            CASE priority WHEN 'critical' THEN 0 WHEN 'high' THEN 1 WHEN 'medium' THEN 2 ELSE 3 END,
                            sla_due_at ASC
                   LIMIT 50""",
                code_params,
            ).fetchall()
        ]
        proposals = [
            dict(r)
            for r in g.db.execute(
                f"SELECT * FROM agent_proposals WHERE {code_sql} ORDER BY CASE decision WHEN 'pending' THEN 0 ELSE 1 END, id DESC LIMIT 30",
                code_params,
            ).fetchall()
        ]
        hl7_recent = [
            dict(r)
            for r in g.db.execute(
                f"SELECT id, message_control_id, message_type, sending_app, code, status, summary, received_at "
                f"FROM hl7_inbox WHERE {code_sql} ORDER BY id DESC LIMIT 15",
                code_params,
            ).fetchall()
        ]
        return jsonify(
            {
                "active_region": get_region(active_region_code(g.db)),
                "selected_site": g.selected_site,
                "actor_sites": g.actor_sites,
                "metrics": metrics_data,
                "capacity": compute_capacity_metrics(g.db, site_code=g.selected_site),
                "ews": {
                    "high_risk_patients": metrics_data["news2_high_risk_patients"],
                    "medium_or_higher_patients": metrics_data["news2_medium_or_higher_patients"],
                    "sepsis_concerns": metrics_data["sepsis_screening_concerns"],
                    "incomplete_vitals_patients": metrics_data["ews_vitals_incomplete_patients"],
                },
                "adherence": adherence_summary(g.db),
                "tasks": tasks,
                "proposals": proposals,
                "hl7_inbox": hl7_recent,
            }
        )

    @app.post("/api/agents/sweep")
    @require_staff_or_service("agents:run", "admin", "coordinator", "clinician")
    def trigger_sweep():
        reg = active_region_code(g.db)
        sweep_sites = [g.selected_site] if g.selected_site else g.actor_sites
        # Service identities can only draft proposals/tasks; they never sign or decide.
        summary = run_hospital_wide_sweep(
            g.db, g.crypto, actor=g.actor, role=g.actor_role, region_code=reg, site_codes=sweep_sites
        )
        g.db.commit()
        return jsonify(
            {
                "ok": True,
                "sweep": summary,
                "actor": g.actor,
                "actor_role": g.actor_role,
                "site_scope": sweep_sites,
            }
        )

    @app.post("/api/proposals/<proposal_uid>/decision")
    @require_roles("clinician", "radiologist_mdt", "admin")
    def decide_proposal(proposal_uid: str):
        body = request.get_json(silent=True) or {}
        try:
            decision = normalize_proposal_decision(
                body, role=g.user["role"], username=g.user["username"]
            )
        except ValueError as exc:
            return jsonify({"error": "invalid_decision", "message": str(exc)}), 400
        row = g.db.execute("SELECT * FROM agent_proposals WHERE proposal_uid = ?", (proposal_uid,)).fetchone()
        if not row:
            return jsonify({"error": "not_found", "message": "Proposal not found"}), 404
        try:
            from .tenancy import assert_code_in_scope

            assert_code_in_scope(g.db, row["code"], g.actor_sites, selected=g.selected_site)
        except TenancyError as exc:
            return exc.to_response()
        if row["decision"] != "pending":
            return jsonify({"error": "already_decided", "message": "Proposal already has a recorded human decision"}), 409
        review = record_proposal_decision(
            g.db,
            proposal_row=dict(row),
            decision=decision,
            actor=g.user["username"],
            role=g.user["role"],
            region_code=active_region_code(g.db),
        )
        g.db.commit()
        return jsonify(
            {
                "ok": True,
                "proposal_uid": proposal_uid,
                "decision": decision["decision"],
                "review": review,
            }
        )

    @app.post("/api/tasks/<task_uid>/resolve")
    @require_roles()
    def resolve_task(task_uid: str):
        body = request.get_json(silent=True) or {}
        note = (body.get("note") or "Reviewed").strip()
        row = g.db.execute("SELECT * FROM review_tasks WHERE task_uid = ?", (task_uid,)).fetchone()
        if not row:
            return jsonify({"error": "not_found", "message": "Task not found"}), 404
        try:
            from .tenancy import assert_code_in_scope

            assert_code_in_scope(g.db, row["code"], g.actor_sites, selected=g.selected_site)
        except TenancyError as exc:
            return exc.to_response()
        if g.user["role"] not in ("admin", "coordinator", row["owner_role"]):
            return jsonify({"error": "forbidden", "message": f"Task owned by {row['owner_role']}"}), 403
        ts = now_iso()
        g.db.execute(
            "UPDATE review_tasks SET status = 'resolved', resolved_by = ?, resolution_note = ?, resolved_at = ? WHERE task_uid = ?",
            (g.user["username"], note, ts, task_uid),
        )
        append_audit(
            g.db,
            actor=g.user["username"],
            role=g.user["role"],
            action="review_task_resolved",
            resource_type="review_task",
            resource_id=task_uid,
            region_code=active_region_code(g.db),
            detail={"code": row["code"], "note": note},
        )
        g.db.commit()
        return jsonify({"ok": True, "task_uid": task_uid, "status": "resolved"})

    # ── Patients, Longitudinal Record, Consent, Identity Link, PDF ────────────

    @app.get("/api/patients")
    @require_roles()
    def list_patients():
        site_sql, site_params = patient_scope_clause(g.db, g.actor_sites, selected=g.selected_site)
        rows = g.db.execute(
            f"""SELECT p.*,
                      (SELECT COUNT(*) FROM review_tasks t WHERE t.code = p.code AND t.status = 'open') AS open_tasks,
                      (SELECT COUNT(*) FROM med_discrepancies d WHERE d.code = p.code AND d.status = 'open') AS open_discrepancies,
                      (SELECT COUNT(*) FROM day_records dr WHERE dr.code = p.code) AS logged_days
               FROM patients p WHERE {site_sql} ORDER BY p.code ASC""",
            site_params,
        ).fetchall()
        return jsonify({"patients": [dict(r) for r in rows], "selected_site": g.selected_site})

    @app.post("/api/patients")
    @require_roles("admin", "coordinator", "clinician")
    def create_patient():
        body = request.get_json(silent=True) or {}
        code = (body.get("code") or "").strip().upper()
        if not code or len(code) < 3 or len(code) > 24:
            return jsonify({"error": "invalid_code", "message": "code must be 3-24 characters"}), 400
        exists = g.db.execute("SELECT 1 FROM patients WHERE code = ?", (code,)).fetchone()
        if not exists:
            allowed, reason = check_entitlement(g.db, check_patient_quota=True)
            if not allowed:
                return jsonify({"error": "entitlement_required", "message": reason}), 402
        age_band = (body.get("age_band") or "40_49").strip()
        sex = (body.get("sex") or "unknown").strip()
        ward = (body.get("ward_or_clinic") or "Outpatient Chronic Care").strip()
        reg = (body.get("region_code") or active_region_code(g.db)).strip().upper()
        risk = (body.get("risk_tier") or "standard").strip()
        conds = body.get("conditions") or []
        from .tenancy import default_write_site

        requested_site = (body.get("site_code") or "").strip().upper() or g.selected_site
        try:
            selected_site(g.db, g.actor_sites, requested_site)
        except TenancyError as exc:
            return exc.to_response()
        site_code = default_write_site(g.db, g.actor_sites, requested_site)
        if not site_code:
            return jsonify({"error": "site_forbidden", "message": "No site scope assigned"}), 403
        ts = now_iso()
        g.db.execute(
            """INSERT INTO patients (code, age_band, sex, ward_or_clinic, region_code, site_code, conditions_json, assigned_clinician, risk_tier, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(code) DO UPDATE SET
               age_band = excluded.age_band, sex = excluded.sex, ward_or_clinic = excluded.ward_or_clinic,
               region_code = excluded.region_code, site_code = excluded.site_code,
               conditions_json = excluded.conditions_json,
               risk_tier = excluded.risk_tier, updated_at = excluded.updated_at""",
            (code, age_band, sex, ward, reg, site_code, json.dumps(conds), "dr.chen", risk, ts, ts),
        )
        g.db.execute(
            "INSERT OR IGNORE INTO tenant_site_wards (site_code, ward, created_at) VALUES (?, ?, ?)",
            (site_code, ward, ts),
        )
        g.db.execute(
            "INSERT INTO consents (code, region_code, purpose, consent_version, language, status, granted_at, recorded_by) VALUES (?, ?, 'hospital_care_and_sync', '2.0', 'en', 'active', ?, ?)",
            (code, reg, ts, g.user["username"]),
        )
        append_audit(
            g.db,
            actor=g.user["username"],
            role=g.user["role"],
            action="patient_registered",
            resource_type="patient",
            resource_id=code,
            region_code=reg,
            detail={"ward_or_clinic": ward, "risk_tier": risk, "site_code": site_code},
        )
        g.db.commit()
        return jsonify({"ok": True, "code": code}), 201

    @app.get("/api/patients/<code>")
    @require_roles()
    def get_patient_detail(code: str):
        code = code.upper()
        p = g.db.execute("SELECT * FROM patients WHERE code = ?", (code,)).fetchone()
        if not p:
            return jsonify({"error": "not_found", "message": "Patient not found"}), 404

        day_rows = g.db.execute(
            "SELECT date, completeness, updated_at, payload_enc FROM day_records WHERE code = ? ORDER BY date DESC LIMIT 21",
            (code,),
        ).fetchall()
        days = []
        for dr in day_rows:
            rec = g.crypto.decrypt_json(dr["payload_enc"])
            days.append({"date": dr["date"], "completeness": dr["completeness"], "updated_at": dr["updated_at"], "record": rec})

        obs = [dict(r) for r in g.db.execute("SELECT * FROM observations WHERE code = ? ORDER BY observed_at DESC LIMIT 60", (code,)).fetchall()]
        orders = [dict(r) for r in g.db.execute("SELECT * FROM med_orders WHERE code = ? ORDER BY id DESC", (code,)).fetchall()]
        dispenses = [dict(r) for r in g.db.execute("SELECT * FROM med_dispenses WHERE code = ? ORDER BY id DESC", (code,)).fetchall()]
        discrepancies = [dict(r) for r in g.db.execute("SELECT * FROM med_discrepancies WHERE code = ? ORDER BY id DESC", (code,)).fetchall()]
        studies = [dict(r) for r in g.db.execute("SELECT * FROM diagnostic_studies WHERE code = ? ORDER BY id DESC", (code,)).fetchall()]
        proposals = [dict(r) for r in g.db.execute("SELECT * FROM agent_proposals WHERE code = ? ORDER BY id DESC", (code,)).fetchall()]
        consents = [dict(r) for r in g.db.execute("SELECT * FROM consents WHERE code = ? ORDER BY id DESC", (code,)).fetchall()]
        links = [
            dict(r)
            for r in g.db.execute(
                "SELECT id, system_type, external_id_last4, active, linked_by, created_at, revoked_at FROM identity_links WHERE code = ?",
                (code,),
            ).fetchall()
        ]
        return jsonify(
            {
                "patient": dict(p),
                "days": days,
                "observations": obs,
                "early_warning": assess_patient(g.db, code),
                "med_orders": orders,
                "med_dispenses": dispenses,
                "med_discrepancies": discrepancies,
                "diagnostic_studies": studies,
                "proposals": proposals,
                "consents": consents,
                "identity_links": links,
            }
        )

    @app.get("/api/patients/<code>/early-warning")
    @require_roles()
    def get_early_warning(code: str):
        try:
            return jsonify(assess_patient(g.db, code))
        except KeyError:
            return jsonify({"error": "not_found", "message": "Patient not found"}), 404

    @app.post("/api/patients/<code>/early-warning/assess")
    @require_roles("clinician", "coordinator", "admin")
    def assess_early_warning(code: str):
        try:
            res = run_early_warning_agent(
                g.db,
                code,
                actor=g.user["username"],
                role=g.user["role"],
                region_code=active_region_code(g.db),
            )
        except KeyError:
            return jsonify({"error": "not_found", "message": "Patient not found"}), 404
        g.db.commit()
        return jsonify({"ok": True, "assessment": res})

    @app.get("/api/patients/<code>/one-pager.pdf")
    @require_roles("clinician", "coordinator", "radiologist_mdt", "admin")
    def patient_one_pager_pdf(code: str):
        code = code.upper()
        try:
            pdf_bytes = generate_clinician_one_pager_pdf(g.db, g.crypto, code)
        except KeyError:
            return jsonify({"error": "not_found", "message": "Patient not found"}), 404
        append_audit(
            g.db,
            actor=g.user["username"],
            role=g.user["role"],
            action="clinician_one_pager_exported",
            resource_type="patient",
            resource_id=code,
            region_code=active_region_code(g.db),
            detail={"format": "application/pdf"},
        )
        g.db.commit()
        return Response(
            pdf_bytes,
            mimetype="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="khai-clinician-brief-{code}.pdf"'},
        )

    @app.post("/api/patients/<code>/consent")
    @require_roles("coordinator", "clinician", "admin")
    def update_consent(code: str):
        code = code.upper()
        if not g.db.execute("SELECT 1 FROM patients WHERE code = ?", (code,)).fetchone():
            return jsonify({"error": "not_found"}), 404
        body = request.get_json(silent=True) or {}
        action = (body.get("action") or "grant").lower()
        purpose = (body.get("purpose") or "hospital_care_and_sync").strip()
        reg = active_region_code(g.db)
        ts = now_iso()
        if action == "revoke":
            g.db.execute("UPDATE consents SET status = 'revoked', revoked_at = ? WHERE code = ? AND status = 'active'", (ts, code))
            g.db.execute("UPDATE identity_links SET active = 0, revoked_at = ? WHERE code = ? AND active = 1", (ts, code))
            g.db.execute("UPDATE sync_devices SET active = 0 WHERE code = ?", (code,))
            revoke_all_for_patient(
                g.db,
                code=code,
                actor=g.user["username"],
                role=g.user["role"],
                region_code=reg,
            )
            revoke_caregivers_for_patient(g.db, code)
        else:
            g.db.execute(
                "INSERT INTO consents (code, region_code, purpose, consent_version, language, status, granted_at, recorded_by) VALUES (?, ?, ?, '2.0', ?, 'active', ?, ?)",
                (code, reg, purpose, body.get("language", "en"), ts, g.user["username"]),
            )
        append_audit(
            g.db,
            actor=g.user["username"],
            role=g.user["role"],
            action=f"consent_{action}",
            resource_type="consent",
            resource_id=code,
            region_code=reg,
            detail={"purpose": purpose},
        )
        g.db.commit()
        return jsonify({"ok": True, "code": code, "action": action})

    @app.post("/api/patients/<code>/identity-link")
    @require_roles("coordinator", "admin")
    def link_external_identity(code: str):
        code = code.upper()
        active_consent = g.db.execute(
            "SELECT id FROM consents WHERE code = ? AND status = 'active' ORDER BY id DESC LIMIT 1",
            (code,),
        ).fetchone()
        if not active_consent:
            return jsonify({"error": "consent_required", "message": "Active patient consent is required before linking MRN/national ID"}), 403
        body = request.get_json(silent=True) or {}
        sys_type = (body.get("system_type") or "HIS_MRN").strip()
        ext_id = (body.get("external_id") or "").strip()
        if not ext_id:
            return jsonify({"error": "invalid_id", "message": "external_id is required"}), 400
        g.db.execute(
            """INSERT INTO identity_links (code, system_type, external_id_enc, external_id_last4, consent_id, active, linked_by, created_at)
               VALUES (?, ?, ?, ?, ?, 1, ?, ?)""",
            (code, sys_type, g.crypto.encrypt_text(ext_id), ext_id[-4:], active_consent["id"], g.user["username"], now_iso()),
        )
        append_audit(
            g.db,
            actor=g.user["username"],
            role=g.user["role"],
            action="identity_linked",
            resource_type="identity_link",
            resource_id=code,
            region_code=active_region_code(g.db),
            detail={"system_type": sys_type, "last4": ext_id[-4:]},
        )
        g.db.commit()
        return jsonify({"ok": True, "code": code, "system_type": sys_type, "last4": ext_id[-4:]})

    # ── Bed Board, Capacity & Patient Flow ────────────────────────────────────

    @app.get("/api/flow/board")
    @require_roles()
    def flow_board():
        return jsonify(get_flow_board(g.db))

    @app.post("/api/flow/beds/<int:bed_id>/assign")
    @require_roles("coordinator", "clinician", "admin")
    def flow_assign_bed(bed_id: int):
        body = request.get_json(silent=True) or {}
        try:
            res = assign_bed(
                g.db,
                bed_id,
                body.get("code") or "",
                body.get("expected_discharge") or "",
                actor=g.user["username"],
                role=g.user["role"],
                region_code=active_region_code(g.db),
            )
        except KeyError as exc:
            return jsonify({"error": "not_found", "message": str(exc)}), 404
        except ValueError as exc:
            return jsonify({"error": "invalid_bed_operation", "message": str(exc)}), 400
        return jsonify(res)

    @app.post("/api/flow/beds/<int:bed_id>/discharge")
    @require_roles("coordinator", "admin")
    def flow_discharge_bed(bed_id: int):
        body = request.get_json(silent=True) or {}
        try:
            res = discharge_bed(
                g.db,
                bed_id,
                body.get("barrier") or "",
                actor=g.user["username"],
                role=g.user["role"],
                region_code=active_region_code(g.db),
            )
        except KeyError as exc:
            return jsonify({"error": "not_found", "message": str(exc)}), 404
        except ValueError as exc:
            return jsonify({"error": "invalid_bed_operation", "message": str(exc)}), 400
        return jsonify(res)

    @app.post("/api/flow/beds/<int:bed_id>/release")
    @require_roles("coordinator", "admin")
    def flow_release_bed(bed_id: int):
        try:
            res = release_bed(
                g.db,
                bed_id,
                actor=g.user["username"],
                role=g.user["role"],
                region_code=active_region_code(g.db),
            )
        except KeyError as exc:
            return jsonify({"error": "not_found", "message": str(exc)}), 404
        except ValueError as exc:
            return jsonify({"error": "invalid_bed_operation", "message": str(exc)}), 400
        return jsonify(res)

    @app.post("/api/flow/beds/<int:bed_id>/block")
    @require_roles("coordinator", "admin")
    def flow_block_bed(bed_id: int):
        body = request.get_json(silent=True) or {}
        try:
            res = block_bed(
                g.db,
                bed_id,
                body.get("reason") or "",
                actor=g.user["username"],
                role=g.user["role"],
                region_code=active_region_code(g.db),
            )
        except KeyError as exc:
            return jsonify({"error": "not_found", "message": str(exc)}), 404
        except ValueError as exc:
            return jsonify({"error": "invalid_bed_operation", "message": str(exc)}), 400
        return jsonify(res)

    @app.post("/api/flow/escalate")
    @require_roles("coordinator", "admin")
    def flow_escalate():
        res = run_capacity_agent(
            g.db,
            actor=g.user["username"],
            role=g.user["role"],
            region_code=active_region_code(g.db),
        )
        return jsonify({"ok": True, "capacity": res})

    # ── Closed-Loop Medication & Pharmacy ─────────────────────────────────────

    @app.get("/api/medications/workspace")
    @require_roles()
    def med_workspace():
        orders = [dict(r) for r in g.db.execute("SELECT * FROM med_orders ORDER BY id DESC").fetchall()]
        dispenses = [dict(r) for r in g.db.execute("SELECT * FROM med_dispenses ORDER BY id DESC").fetchall()]
        discrepancies = [dict(r) for r in g.db.execute("SELECT * FROM med_discrepancies ORDER BY CASE status WHEN 'open' THEN 0 ELSE 1 END, id DESC").fetchall()]
        adherence = adherence_snapshot(g.db)
        adherence["plans"] = plan_snapshot(g.db, active_only=False)
        return jsonify(
            {
                "orders": orders,
                "dispenses": dispenses,
                "discrepancies": discrepancies,
                "adherence": adherence,
            }
        )

    @app.get("/api/medications/adherence")
    @require_roles()
    def med_adherence():
        code = (request.args.get("code") or "").strip().upper() or None
        return jsonify(adherence_snapshot(g.db, code=code))

    @app.post("/api/medications/orders/<order_uid>/plan")
    @require_roles("clinician", "pharmacist", "admin")
    def upsert_med_plan(order_uid: str):
        body = request.get_json(silent=True) or {}
        try:
            plan = update_plan(
                g.db,
                order_uid,
                body,
                actor=g.user["username"],
                role=g.user["role"],
                region_code=active_region_code(g.db),
            )
        except KeyError:
            return jsonify({"error": "not_found", "message": "Order not found"}), 404
        except ValueError as exc:
            return jsonify({"error": "bad_request", "message": str(exc)}), 400
        return jsonify({"ok": True, "plan": plan})

    @app.get("/api/drugs/search")
    @require_roles()
    def drugs_search():
        q = (request.args.get("q") or "").strip()
        try:
            limit = int(request.args.get("limit") or 30)
        except ValueError:
            limit = 30
        limit = min(100, max(1, limit))
        return jsonify({"q": q, "results": search_drugs(g.db, q=q, limit=limit)})

    @app.get("/api/drugs/meta")
    @require_roles()
    def drugs_meta():
        return jsonify(drug_reference_meta(g.db))

    @app.get("/api/reference/catalog")
    @require_roles()
    def reference_catalog_search():
        q = (request.args.get("q") or "").strip()
        source_id = (request.args.get("source_id") or "").strip()
        try:
            limit = int(request.args.get("limit") or 50)
        except ValueError:
            limit = 50
        limit = min(200, max(1, limit))
        return jsonify({"q": q, "source_id": source_id, "results": search_reference_catalog(g.db, q=q, source_id=source_id, limit=limit)})

    @app.get("/api/reference/catalog/meta")
    @require_roles()
    def reference_catalog_meta_endpoint():
        # Seed-on-read ensures the 4 requested sources/details are present (metadata/links only).
        meta = reference_catalog_meta(g.db)
        if not meta.get("source_count"):
            seed_reference_catalog(g.db, imported_by=g.user["username"])
            meta = reference_catalog_meta(g.db)
        return jsonify(meta)

    @app.post("/api/reference/catalog/seed")
    @require_roles("admin")
    def reference_catalog_seed():
        res = seed_reference_catalog(g.db, imported_by=g.user["username"])
        audit(g.db, actor=g.user["username"], role=g.user["role"], action="reference_catalog_seeded", resource_type="reference_catalog", resource_id=res.get("batch_id"), detail=res)
        g.db.commit()
        return jsonify({"ok": True, **res})

    # -- Stakeholder / medical representative hub (compliance-first) -----------

    @app.get("/api/stakeholders/workspace")
    @require_roles()
    def stakeholders_workspace():
        ensure_default_programs(g.db, created_by=g.user["username"])
        return jsonify({
            "profiles": list_profiles(g.db),
            "engagements": list_engagements(g.db),
            "disclosures": list_disclosures(g.db),
            "programs": list_incentive_programs(g.db),
            "incentives": incentive_summary(g.db),
            "compliance": {
                "no_prescription_kickbacks": True,
                "decision_support_only": True,
                "disclosure_required": True,
                "note": "Incentives/rewards must not be tied to prescribing/recommendation volume. Log engagements and disclosures for transparency.",
            },
        })

    @app.post("/api/stakeholders/profiles")
    @require_roles("admin", "coordinator")
    def stakeholders_create_profile():
        b = request.get_json(silent=True) or {}
        name = (b.get("name") or "").strip()
        kind = (b.get("kind") or "other").strip()
        if not name:
            return jsonify({"error": "bad_request", "message": "name is required"}), 400
        profile = create_profile(g.db, kind=kind, name=name, organization=(b.get("organization") or ""), contact_email=(b.get("contact_email") or ""), territory=(b.get("territory") or ""), linked_username=(b.get("linked_username") or ""), notes=(b.get("notes") or ""), created_by=g.user["username"])
        audit(g.db, g.user["username"], "stakeholder_profile_created", "stakeholder_profile", profile["profile_id"], {"kind": profile["kind"], "name": profile["name"]}, role=g.user["role"])
        g.db.commit()
        return jsonify({"ok": True, "profile": profile}), 201

    @app.post("/api/stakeholders/engagements")
    @require_roles("admin", "coordinator", "clinician", "pharmacist")
    def stakeholders_create_engagement():
        b = request.get_json(silent=True) or {}
        purpose = (b.get("purpose") or "").strip()
        if not purpose:
            return jsonify({"error": "bad_request", "message": "purpose is required"}), 400
        eng = create_engagement(g.db, mr_profile_id=(b.get("mr_profile_id") or ""), company_name=(b.get("company_name") or ""), clinician_username=(b.get("clinician_username") or g.user["username"]), requested_by=g.user["username"], purpose=purpose, subject=(b.get("subject") or ""), details=(b.get("details") or ""), scheduled_at=(b.get("scheduled_at") or ""))
        audit(g.db, g.user["username"], "mr_engagement_created", "mr_engagement", eng["engagement_id"], {"purpose": eng["purpose"], "company_name": eng["company_name"]}, role=g.user["role"])
        g.db.commit()
        return jsonify({"ok": True, "engagement": eng}), 201

    @app.post("/api/stakeholders/engagements/<engagement_id>/status")
    @require_roles("admin", "coordinator", "clinician", "pharmacist")
    def stakeholders_update_engagement(engagement_id: str):
        b = request.get_json(silent=True) or {}
        status = (b.get("status") or "").strip()
        if status not in {"requested", "scheduled", "completed", "cancelled", "declined"}:
            return jsonify({"error": "bad_request", "message": "invalid status"}), 400
        try:
            eng = update_engagement(g.db, engagement_id=engagement_id, status=status, outcome_notes=(b.get("outcome_notes") or ""), scheduled_at=b.get("scheduled_at"))
        except KeyError:
            return jsonify({"error": "not_found"}), 404
        audit(g.db, g.user["username"], "mr_engagement_updated", "mr_engagement", engagement_id, {"status": status}, role=g.user["role"])
        g.db.commit()
        return jsonify({"ok": True, "engagement": eng})

    @app.post("/api/stakeholders/disclosures")
    @require_roles()
    def stakeholders_create_disclosure():
        b = request.get_json(silent=True) or {}
        relationship_type = (b.get("relationship_type") or "").strip()
        if not relationship_type:
            return jsonify({"error": "bad_request", "message": "relationship_type is required"}), 400
        # non-admins can only disclose for themselves
        username = (b.get("username") or g.user["username"]).strip()
        if g.user["role"] != "admin" and username != g.user["username"]:
            return jsonify({"error": "forbidden", "message": "can only disclose for self"}), 403
        disc = create_disclosure(g.db, username=username, role=(b.get("role") or g.user["role"]), company_name=(b.get("company_name") or ""), relationship_type=relationship_type, description=(b.get("description") or ""), amount_range=(b.get("amount_range") or ""), expires_at=(b.get("expires_at") or ""))
        audit(g.db, g.user["username"], "conflict_disclosure_created", "conflict_disclosure", disc["disclosure_id"], {"username": username, "company_name": disc["company_name"], "relationship_type": relationship_type}, role=g.user["role"])
        g.db.commit()
        return jsonify({"ok": True, "disclosure": disc}), 201

    @app.post("/api/stakeholders/incentives/events")
    @require_roles("admin", "coordinator")
    def stakeholders_create_incentive_event():
        b = request.get_json(silent=True) or {}
        program_id = (b.get("program_id") or "").strip()
        username = (b.get("username") or "").strip()
        if not program_id or not username:
            return jsonify({"error": "bad_request", "message": "program_id and username are required"}), 400
        # Metric/kind/points are server-derived from an approved, non-prescribing
        # program; client-supplied incentive metrics or amounts are ignored.
        try:
            ev = create_incentive_event(g.db, program_id=program_id, username=username, note=(b.get("note") or ""), evidence_ref=(b.get("evidence_ref") or ""), created_by=g.user["username"])
        except ValueError:
            return jsonify({"error": "bad_request", "message": "invalid or non-compliant incentive program"}), 400
        audit(g.db, g.user["username"], "incentive_event_created", "incentive_event", ev["event_id"], {"username": username, "metric": ev["metric"], "points": ev["points"]}, role=g.user["role"])
        g.db.commit()
        return jsonify({"ok": True, "event": ev}), 201

    @app.get("/api/medications/orders/<order_uid>/instruction-card")
    @require_roles()
    def med_instruction_card(order_uid: str):
        try:
            card = instruction_card(g.db, order_uid)
        except KeyError:
            return jsonify({"error": "not_found", "message": "Administration plan not found"}), 404
        return jsonify({"ok": True, "card": card})

    @app.post("/api/medications/doses/<int:dose_id>/record")
    @require_roles("clinician", "pharmacist", "coordinator", "admin")
    def record_med_dose(dose_id: int):
        body = request.get_json(silent=True) or {}
        try:
            result = record_dose(
                g.db,
                dose_id,
                action=body.get("action") or "",
                actor=g.user["username"],
                role=g.user["role"],
                region_code=active_region_code(g.db),
                method=body.get("method") or "staff_recorded",
                notes=body.get("notes") or "",
            )
        except KeyError:
            return jsonify({"error": "not_found", "message": "Dose not found"}), 404
        except PermissionError as exc:
            return jsonify({"error": "forbidden", "message": str(exc)}), 403
        except ValueError as exc:
            return jsonify({"error": "bad_request", "message": str(exc)}), 400
        return jsonify(result)

    @app.post("/api/medications/orders/<order_uid>/pause")
    @require_roles("clinician", "pharmacist", "admin")
    def pause_med_plan(order_uid: str):
        body = request.get_json(silent=True) or {}
        try:
            result = pause_plan(
                g.db,
                order_uid,
                reason=body.get("reason") or "",
                actor=g.user["username"],
                role=g.user["role"],
                region_code=active_region_code(g.db),
            )
        except KeyError:
            return jsonify({"error": "not_found", "message": "Administration plan not found"}), 404
        except ValueError as exc:
            return jsonify({"error": "bad_request", "message": str(exc)}), 400
        return jsonify(result)

    @app.post("/api/medications/orders/<order_uid>/resume")
    @require_roles("clinician", "pharmacist", "admin")
    def resume_med_plan(order_uid: str):
        try:
            result = resume_plan(
                g.db,
                order_uid,
                actor=g.user["username"],
                role=g.user["role"],
                region_code=active_region_code(g.db),
            )
        except KeyError:
            return jsonify({"error": "not_found", "message": "Administration plan not found"}), 404
        except ValueError as exc:
            return jsonify({"error": "bad_request", "message": str(exc)}), 400
        return jsonify(result)

    @app.post("/api/medications/adherence/sweep")
    @require_roles("clinician", "pharmacist", "coordinator", "admin")
    def med_adherence_sweep():
        totals = run_adherence_sweep(
            g.db,
            actor=g.user["username"],
            role=g.user["role"],
            region_code=active_region_code(g.db),
        )
        return jsonify({"ok": True, "sweep": totals})

    @app.post("/api/medications/orders")
    @require_roles("clinician", "admin")
    def create_med_order():
        allowed, reason = check_entitlement(g.db, feature="closed_loop_meds")
        if not allowed:
            return jsonify({"error": "entitlement_required", "message": reason}), 402
        body = request.get_json(silent=True) or {}
        code = (body.get("code") or "").strip().upper()
        med_name = (body.get("medication_name") or "").strip()
        dose = (body.get("dose") or "").strip()
        freq = (body.get("frequency") or "once daily").strip()
        drug_id = (body.get("drug_id") or "").strip() or None
        if not code or (not med_name and not drug_id) or not dose:
            return jsonify({"error": "bad_request", "message": "code, medication_name (or drug_id), and dose are required"}), 400
        if not g.db.execute("SELECT 1 FROM patients WHERE code = ?", (code,)).fetchone():
            return jsonify({"error": "not_found", "message": "Patient not found"}), 404
        order_uid = f"ORD-{uuid.uuid4().hex[:8].upper()}"
        rxnorm = (body.get("rxnorm_or_code") or body.get("drug_code") or "").strip()
        drug_system = (body.get("drug_system") or ("drug_reference" if drug_id else "")).strip()
        drug_code = (body.get("drug_code") or body.get("rxnorm_or_code") or "").strip()
        # Validate drug_id exists if provided (reference-only link)
        if drug_id:
            row = g.db.execute("SELECT canonical_name FROM drug_master WHERE drug_id = ?", (drug_id,)).fetchone()
            if not row:
                return jsonify({"error": "bad_request", "message": "Unknown drug_id (import/select from drug reference)"}), 400
            # If clinician didn't type a name, fall back to canonical (still editable client-side)
            if not med_name:
                med_name = row["canonical_name"]
        if not med_name:
            return jsonify({"error": "bad_request", "message": "code, medication_name, and dose are required"}), 400
        ts = now_iso()
        # Decision-support workflow: orders are created as DRAFTS and require explicit clinician sign-off.
        # No autonomous prescribing/dispensing.
        g.db.execute(
            """INSERT INTO med_orders
               (order_uid, code, medication_name, rxnorm_or_code, dose, frequency, prescriber, status, prescribed_at,
                drug_id, drug_system, drug_code, drafted_by, drafted_at, signed_by, signed_at, signoff_note)
               VALUES (?, ?, ?, ?, ?, ?, ?, 'draft', ?, ?, ?, ?, ?, ?, '', NULL, ?)""",
            (order_uid, code, med_name, rxnorm, dose, freq, g.user["username"], ts, drug_id, drug_system, drug_code, g.user["username"], ts, (body.get("note") or "")[:500]),
        )
        order_row = g.db.execute("SELECT * FROM med_orders WHERE order_uid = ?", (order_uid,)).fetchone()
        try:
            # Draft plan is allowed for review; no active schedule is generated until signed.
            create_plan_from_order(g.db, order_row, body, created_by=g.user["username"], generate=False)
        except ValueError as exc:
            g.db.execute("DELETE FROM med_orders WHERE order_uid = ?", (order_uid,))
            g.db.commit()
            return jsonify({"error": "bad_request", "message": str(exc)}), 400
        append_audit(
            g.db,
            actor=g.user["username"],
            role=g.user["role"],
            action="medication_order_drafted",
            resource_type="med_order",
            resource_id=order_uid,
            region_code=active_region_code(g.db),
            detail={"code": code, "medication": med_name, "dose": dose, "status": "draft", "requires_signoff": True},
        )
        g.db.commit()
        return jsonify({"ok": True, "order_uid": order_uid, "status": "draft", "requires_signoff": True, "message": "Draft medication order saved. Clinician sign-off is required before it becomes active."}), 201

    @app.post("/api/medications/orders/<order_uid>/sign")
    @require_roles("clinician", "admin")
    def sign_med_order(order_uid: str):
        body = request.get_json(silent=True) or {}
        note = (body.get("note") or "").strip()
        if not note:
            return jsonify({"error": "bad_request", "message": "A clinician sign-off note is required (human review)."}), 400
        order = g.db.execute("SELECT * FROM med_orders WHERE order_uid = ?", (order_uid,)).fetchone()
        if not order:
            return jsonify({"error": "not_found", "message": "Order not found"}), 404
        if (order["status"] or "") == "active":
            return jsonify({"ok": True, "order_uid": order_uid, "status": "active", "message": "Order already signed/active."})
        ts = now_iso()
        g.db.execute(
            """UPDATE med_orders
               SET status = 'active', prescriber = ?, signed_by = ?, signed_at = ?, signoff_note = ?, prescribed_at = ?
               WHERE order_uid = ?""",
            (g.user["username"], g.user["username"], ts, note[:1000], ts, order_uid),
        )
        order_row = g.db.execute("SELECT * FROM med_orders WHERE order_uid = ?", (order_uid,)).fetchone()
        plan = g.db.execute("SELECT * FROM med_admin_plans WHERE order_uid = ?", (order_uid,)).fetchone()
        if plan and not plan["needs_review"]:
            ensure_schedule(g.db, order_uid=order_uid)
        run_closed_loop_medication_agent(g.db, g.crypto, order_row["code"])
        append_audit(
            g.db,
            actor=g.user["username"],
            role=g.user["role"],
            action="medication_order_signed",
            resource_type="med_order",
            resource_id=order_uid,
            region_code=active_region_code(g.db),
            detail={"code": order_row["code"], "medication": order_row["medication_name"], "status": "active", "note": note[:200]},
        )
        g.db.commit()
        return jsonify({"ok": True, "order_uid": order_uid, "status": "active", "message": "Medication order signed by clinician. Scheduling/dispense workflows may proceed under human control."})

    @app.post("/api/medications/dispense")
    @require_roles("pharmacist", "admin")
    def dispense_med():
        body = request.get_json(silent=True) or {}
        order_uid = (body.get("order_uid") or "").strip()
        qty = (body.get("quantity") or "30 units").strip()
        ord_row = g.db.execute("SELECT * FROM med_orders WHERE order_uid = ?", (order_uid,)).fetchone()
        if not ord_row:
            return jsonify({"error": "not_found", "message": "Order not found"}), 404
        if (ord_row["status"] or "") != "active":
            return jsonify({"error": "conflict", "message": "Order is not clinician-signed/active. Draft orders cannot be dispensed."}), 409
        disp_uid = f"DSP-{uuid.uuid4().hex[:8].upper()}"
        qr_token = f"QR-{active_region_code(g.db)}-{uuid.uuid4().hex[:6].upper()}"
        g.db.execute(
            """INSERT INTO med_dispenses (dispense_uid, order_uid, code, qr_token, quantity, pharmacist, dispensed_at, handover_confirmed)
               VALUES (?, ?, ?, ?, ?, ?, ?, 0)""",
            (disp_uid, order_uid, ord_row["code"], qr_token, qty, g.user["username"], now_iso()),
        )
        # Close any prescribed_not_dispensed discrepancy for this order
        g.db.execute(
            "UPDATE med_discrepancies SET status = 'resolved', resolved_by = ?, resolution_note = ?, resolved_at = ? WHERE order_uid = ? AND discrepancy_type = 'prescribed_not_dispensed' AND status = 'open'",
            (g.user["username"], f"Dispensed via {disp_uid} ({qr_token})", now_iso(), order_uid),
        )
        run_closed_loop_medication_agent(g.db, g.crypto, ord_row["code"])
        append_audit(
            g.db,
            actor=g.user["username"],
            role=g.user["role"],
            action="medication_dispensed",
            resource_type="med_dispense",
            resource_id=disp_uid,
            region_code=active_region_code(g.db),
            detail={"order_uid": order_uid, "qr_token": qr_token},
        )
        g.db.commit()
        return jsonify({"ok": True, "dispense_uid": disp_uid, "qr_token": qr_token}), 201

    @app.post("/api/medications/handover/<dispense_uid>")
    @require_roles("pharmacist", "coordinator", "admin")
    def confirm_handover(dispense_uid: str):
        disp = g.db.execute("SELECT * FROM med_dispenses WHERE dispense_uid = ?", (dispense_uid,)).fetchone()
        if not disp:
            return jsonify({"error": "not_found"}), 404
        ts = now_iso()
        g.db.execute(
            "UPDATE med_dispenses SET handover_confirmed = 1, handover_at = ?, handover_by = ? WHERE dispense_uid = ?",
            (ts, g.user["username"], dispense_uid),
        )
        g.db.execute(
            "UPDATE med_discrepancies SET status = 'resolved', resolved_by = ?, resolution_note = 'Handover QR confirmed', resolved_at = ? WHERE order_uid = ? AND discrepancy_type = 'dispensed_not_handed_over' AND status = 'open'",
            (g.user["username"], ts, disp["order_uid"]),
        )
        append_audit(
            g.db,
            actor=g.user["username"],
            role=g.user["role"],
            action="medication_handover_confirmed",
            resource_type="med_dispense",
            resource_id=dispense_uid,
            region_code=active_region_code(g.db),
            detail={"code": disp["code"], "qr_token": disp["qr_token"]},
        )
        g.db.commit()
        return jsonify({"ok": True, "dispense_uid": dispense_uid, "handover_confirmed": True})

    @app.post("/api/medications/discrepancies/<int:disc_id>/resolve")
    @require_roles("pharmacist", "clinician", "admin")
    def resolve_discrepancy(disc_id: int):
        body = request.get_json(silent=True) or {}
        note = (body.get("note") or "").strip()
        if not note:
            return jsonify({"error": "note_required", "message": "Resolution note is mandatory"}), 400
        row = g.db.execute("SELECT * FROM med_discrepancies WHERE id = ?", (disc_id,)).fetchone()
        if not row:
            return jsonify({"error": "not_found"}), 404
        g.db.execute(
            "UPDATE med_discrepancies SET status = 'resolved', resolved_by = ?, resolution_note = ?, resolved_at = ? WHERE id = ?",
            (g.user["username"], note, now_iso(), disc_id),
        )
        append_audit(
            g.db,
            actor=g.user["username"],
            role=g.user["role"],
            action="medication_discrepancy_resolved",
            resource_type="med_discrepancy",
            resource_id=str(disc_id),
            region_code=active_region_code(g.db),
            detail={"code": row["code"], "note": note},
        )
        g.db.commit()
        return jsonify({"ok": True, "id": disc_id, "status": "resolved"})

    # ── Radiology / Pathology & MDT ───────────────────────────────────────────

    @app.get("/api/mdt/workspace")
    @require_roles()
    def mdt_workspace():
        studies = [dict(r) for r in g.db.execute("SELECT * FROM diagnostic_studies ORDER BY id DESC").fetchall()]
        cases = [dict(r) for r in g.db.execute("SELECT * FROM mdt_cases ORDER BY id DESC").fetchall()]
        return jsonify({"studies": studies, "mdt_cases": cases})

    @app.post("/api/studies")
    @require_roles("clinician", "radiologist_mdt", "admin")
    def create_study():
        allowed, reason = check_entitlement(g.db, feature="mdt_orchestrator")
        if not allowed:
            return jsonify({"error": "entitlement_required", "message": reason}), 402
        body = request.get_json(silent=True) or {}
        code = (body.get("code") or "").strip().upper()
        modality = (body.get("modality") or "CT").strip().upper()
        study_type = (body.get("study_type") or "Diagnostic Study").strip()
        dept = (body.get("department") or ("Pathology" if modality == "PATH" else "Radiology")).strip()
        priority = (body.get("priority") or "urgent").strip().lower()
        if not g.db.execute("SELECT 1 FROM patients WHERE code = ?", (code,)).fetchone():
            return jsonify({"error": "not_found", "message": "Patient not found"}), 404
        study_uid = f"STD-{uuid.uuid4().hex[:8].upper()}"
        ts = now_iso()
        g.db.execute(
            """INSERT INTO diagnostic_studies (study_uid, code, modality, study_type, department, status, priority, ordered_at, acquired_at, ai_preread_json)
               VALUES (?, ?, ?, ?, ?, 'acquired', ?, ?, ?, '{}')""",
            (study_uid, code, modality, study_type, dept, priority, ts, ts),
        )
        run_mdt_diagnostics_agent(g.db, code)
        append_audit(
            g.db,
            actor=g.user["username"],
            role=g.user["role"],
            action="diagnostic_study_created",
            resource_type="diagnostic_study",
            resource_id=study_uid,
            region_code=active_region_code(g.db),
            detail={"code": code, "modality": modality, "priority": priority},
        )
        g.db.commit()
        return jsonify({"ok": True, "study_uid": study_uid}), 201

    @app.post("/api/studies/<study_uid>/signoff")
    @require_roles("radiologist_mdt", "clinician", "admin")
    def signoff_study(study_uid: str):
        body = request.get_json(silent=True) or {}
        report = (body.get("report") or "").strip()
        if not report:
            return jsonify({"error": "report_required", "message": "Clinician report text is required"}), 400
        row = g.db.execute("SELECT * FROM diagnostic_studies WHERE study_uid = ?", (study_uid,)).fetchone()
        if not row:
            return jsonify({"error": "not_found"}), 404
        ts = now_iso()
        g.db.execute(
            "UPDATE diagnostic_studies SET status = 'signed_off', clinician_report = ?, signed_by = ?, signed_at = ? WHERE study_uid = ?",
            (report, g.user["username"], ts, study_uid),
        )
        append_audit(
            g.db,
            actor=g.user["username"],
            role=g.user["role"],
            action="diagnostic_study_signed_off",
            resource_type="diagnostic_study",
            resource_id=study_uid,
            region_code=active_region_code(g.db),
            detail={"code": row["code"]},
        )
        g.db.commit()
        return jsonify({"ok": True, "study_uid": study_uid, "status": "signed_off"})

    @app.post("/api/mdt/<case_uid>/decide")
    @require_roles("clinician", "radiologist_mdt", "admin")
    def decide_mdt(case_uid: str):
        body = request.get_json(silent=True) or {}
        note = (body.get("decision_note") or "").strip()
        if not note:
            return jsonify({"error": "note_required"}), 400
        row = g.db.execute("SELECT * FROM mdt_cases WHERE case_uid = ?", (case_uid,)).fetchone()
        if not row:
            return jsonify({"error": "not_found"}), 404
        ts = now_iso()
        g.db.execute(
            "UPDATE mdt_cases SET status = 'decided', chair_clinician = ?, decision_note = ?, decided_at = ? WHERE case_uid = ?",
            (g.user["username"], note, ts, case_uid),
        )
        append_audit(
            g.db,
            actor=g.user["username"],
            role=g.user["role"],
            action="mdt_case_decided",
            resource_type="mdt_case",
            resource_id=case_uid,
            region_code=active_region_code(g.db),
            detail={"code": row["code"], "note": note},
        )
        g.db.commit()
        return jsonify({"ok": True, "case_uid": case_uid, "status": "decided"})

    # ── Internet-Hospital Follow-Up & Grounded Guide ──────────────────────────

    @app.get("/api/followups")
    @require_roles()
    def list_followups():
        rows = [dict(r) for r in g.db.execute("SELECT * FROM followups ORDER BY id DESC").fetchall()]
        return jsonify({"followups": rows})

    @app.post("/api/followups")
    @require_roles("clinician", "coordinator", "admin")
    def create_followup():
        allowed, reason = check_entitlement(g.db, feature="internet_hospital")
        if not allowed:
            return jsonify({"error": "entitlement_required", "message": reason}), 402
        body = request.get_json(silent=True) or {}
        code = (body.get("code") or "").strip().upper()
        if not g.db.execute("SELECT 1 FROM patients WHERE code = ?", (code,)).fetchone():
            return jsonify({"error": "not_found"}), 404
        fup_uid = f"FUP-{uuid.uuid4().hex[:8].upper()}"
        ts = now_iso()
        msgs = [{"at": ts, "sender": g.user["username"], "text": body.get("summary") or "Virtual follow-up scheduled.", "read_by_patient": False}]
        g.db.execute(
            """INSERT INTO followups (followup_uid, code, channel, followup_type, scheduled_for, status, clinician, summary, messages_json, created_at)
               VALUES (?, ?, ?, ?, ?, 'scheduled', ?, ?, ?, ?)""",
            (
                fup_uid,
                code,
                body.get("channel") or "internet_hospital_video",
                body.get("followup_type") or "chronic_review",
                body.get("scheduled_for") or ts,
                g.user["username"],
                body.get("summary") or "Routine virtual follow-up",
                json.dumps(msgs),
                ts,
            ),
        )
        append_audit(
            g.db,
            actor=g.user["username"],
            role=g.user["role"],
            action="followup_scheduled",
            resource_type="followup",
            resource_id=fup_uid,
            region_code=active_region_code(g.db),
            detail={"code": code},
        )
        g.db.commit()
        return jsonify({"ok": True, "followup_uid": fup_uid}), 201

    @app.post("/api/followups/<followup_uid>/message")
    @require_roles("clinician", "coordinator", "admin")
    def post_followup_message(followup_uid: str):
        body = request.get_json(silent=True) or {}
        text = (body.get("text") or "").strip()
        if not text:
            return jsonify({"error": "text_required"}), 400
        row = g.db.execute("SELECT * FROM followups WHERE followup_uid = ?", (followup_uid,)).fetchone()
        if not row:
            return jsonify({"error": "not_found"}), 404
        msgs = json.loads(row["messages_json"] or "[]")
        msgs.append({"at": now_iso(), "sender": g.user["username"], "text": text, "read_by_patient": bool(body.get("read_by_patient", False))})
        g.db.execute("UPDATE followups SET messages_json = ? WHERE followup_uid = ?", (json.dumps(msgs), followup_uid))
        g.db.commit()
        return jsonify({"ok": True, "messages": msgs})

    @app.post("/api/guide")
    @limiter.limit("60 per minute")
    def grounded_guide():
        body = request.get_json(silent=True) or {}
        return jsonify(answer_grounded_guide(body.get("question", ""), body.get("lang", "en")))

    # ── Interoperability: Brownfield HL7 v2, Greenfield FHIR R4, Mobile Sync ──

    @app.post("/api/hl7/ingest")
    @require_roles("admin", "coordinator", "clinician")
    def hl7_ingest():
        allowed, reason = check_entitlement(g.db, feature="hl7_bridge")
        if not allowed:
            return jsonify({"error": "entitlement_required", "message": reason}), 402
        if request.is_json:
            body = request.get_json(silent=True) or {}
            raw_hl7 = decode_hl7_bytes(body.get("message") or "")
        else:
            raw_hl7 = decode_hl7_bytes(request.get_data())
        reg = active_region_code(g.db)
        try:
            res = parse_and_ingest_hl7(g.db, g.crypto, raw_hl7, actor=g.user["username"], role=g.user["role"], region_code=reg)
        except ValueError as exc:
            return jsonify({"error": "invalid_hl7", "message": str(exc)}), 400
        agent_res = run_all_agents_for_patient(g.db, g.crypto, res["code"], actor=g.user["username"], role=g.user["role"], region_code=reg)
        g.db.commit()
        res["agents"] = agent_res
        return jsonify(res), 201

    @app.post("/api/dicomweb/studies")
    @require_roles("admin", "radiologist_mdt", "clinician")
    def dicomweb_ingest():
        allowed, reason = check_entitlement(g.db, feature="mdt_orchestrator")
        if not allowed:
            return jsonify({"error": "entitlement_required", "message": reason}), 402
        payload = request.get_json(silent=True) or {}
        reg = active_region_code(g.db)
        try:
            res = ingest_dicomweb_study(g.db, payload, actor=g.user["username"], role=g.user["role"], region_code=reg)
        except ValueError as exc:
            return jsonify({"error": "invalid_dicomweb", "message": str(exc)}), 400
        agent_res = run_all_agents_for_patient(g.db, g.crypto, res["code"], actor=g.user["username"], role=g.user["role"], region_code=reg)
        g.db.commit()
        res["agents"] = agent_res
        return jsonify(res), 201

    @app.get("/api/interop/validate-rail/<code>")
    @require_roles()
    def validate_patient_rail(code: str):
        code = code.upper()
        reg = (request.args.get("region") or active_region_code(g.db)).strip().upper()
        try:
            bundle = build_fhir_everything(g.db, code)
        except KeyError:
            return jsonify({"error": "not_found"}), 404
        return jsonify(validate_fhir_rail(bundle, reg))

    @app.get("/api/pilot/metrics")
    @require_roles()
    def pilot_metrics():
        return jsonify(compute_pilot_outcome_report(g.db))

    @app.get("/api/pilot/metrics.csv")
    @require_roles()
    def pilot_metrics_csv_export():
        report = compute_pilot_outcome_report(g.db)
        csv_body = pilot_metrics_csv(report)
        return Response(
            csv_body,
            mimetype="text/csv",
            headers={"Content-Disposition": "attachment; filename=khai-pilot-metrics.csv"},
        )

    # ── G-12: PHI-free baseline/endline snapshots and observational deltas ────

    @app.get("/api/pilot/snapshots")
    @require_roles("admin", "coordinator")
    def pilot_list_snapshots():
        return jsonify({"snapshots": list_pilot_snapshots(g.db, phase=request.args.get("phase") or "")})

    @app.post("/api/pilot/snapshots")
    @require_roles("admin", "coordinator")
    def pilot_record_snapshot():
        body = request.get_json(silent=True) or {}
        try:
            snap = record_pilot_snapshot(
                g.db,
                label=str(body.get("label") or ""),
                phase=str(body.get("phase") or "baseline"),
                note=str(body.get("note") or ""),
                recorded_by=g.user["username"],
                region_code=active_region_code(g.db),
            )
        except ValueError as exc:
            return jsonify({"error": "invalid_snapshot", "message": str(exc)}), 400
        g.db.commit()
        return jsonify({"ok": True, "snapshot": snap}), 201

    @app.get("/api/pilot/snapshots/<snapshot_uid>")
    @require_roles("admin", "coordinator")
    def pilot_get_snapshot(snapshot_uid: str):
        snap = get_pilot_snapshot(g.db, snapshot_uid)
        if not snap:
            return jsonify({"error": "not_found"}), 404
        return jsonify(snap)

    @app.get("/api/pilot/snapshot-compare")
    @require_roles("admin", "coordinator")
    def pilot_compare_snapshots():
        base, end = request.args.get("baseline") or "", request.args.get("endline") or ""
        if not base or not end:
            return jsonify({"error": "invalid_request", "message": "baseline and endline are required"}), 400
        try:
            return jsonify(compare_pilot_snapshots(g.db, baseline_uid=base, endline_uid=end))
        except KeyError:
            return jsonify({"error": "not_found"}), 404

    @app.get("/api/pilot/baseline-endline.csv")
    @require_roles("admin", "coordinator")
    def pilot_baseline_endline_csv():
        base, end = request.args.get("baseline") or "", request.args.get("endline") or ""
        if base and end:
            try:
                comparison = compare_pilot_snapshots(g.db, baseline_uid=base, endline_uid=end)
            except KeyError:
                return jsonify({"error": "not_found"}), 404
            body = pilot_snapshots_csv(comparison=comparison)
        else:
            body = pilot_snapshots_csv(snapshots=list_pilot_snapshots(g.db))
        return Response(
            body,
            mimetype="text/csv",
            headers={"Content-Disposition": "attachment; filename=khai-pilot-baseline-endline.csv"},
        )

    # ── N-08: explicit outage / continuity mode and reconnect reconciliation ────

    @app.get("/api/continuity/status")
    @require_roles()
    def continuity_get_status():
        return jsonify(continuity_status(g.db))

    @app.get("/api/continuity/outages")
    @require_roles("admin", "coordinator")
    def continuity_list_outages():
        rows = g.db.execute(
            "SELECT * FROM continuity_outages ORDER BY started_at DESC"
        ).fetchall()
        return jsonify({"outages": [dict(r) for r in rows], "notice": CONTINUITY_NOTICE})

    @app.post("/api/continuity/outage")
    @require_roles("admin")
    def continuity_declare_outage():
        body = request.get_json(silent=True) or {}
        try:
            outage = declare_outage(
                g.db,
                reason=str(body.get("reason") or ""),
                site_code=str(body.get("site_code") or ""),
                declared_by=g.user["username"],
                region_code=active_region_code(g.db),
            )
        except ContinuityError as exc:
            return jsonify({"error": exc.code, "message": str(exc)}), exc.status
        g.db.commit()
        return jsonify({"ok": True, "outage": outage}), 201

    @app.post("/api/continuity/markers")
    @require_roles("admin", "coordinator", "clinician")
    def continuity_log_marker():
        body = request.get_json(silent=True) or {}
        try:
            marker = log_paper_marker(
                g.db,
                outage_uid=str(body.get("outage_uid") or ""),
                category=str(body.get("category") or ""),
                site_code=str(body.get("site_code") or ""),
                count=body.get("count", 1),
                note=str(body.get("note") or ""),
                recorded_by=g.user["username"],
                region_code=active_region_code(g.db),
            )
        except ContinuityError as exc:
            return jsonify({"error": exc.code, "message": str(exc)}), exc.status
        g.db.commit()
        return jsonify({"ok": True, "marker": marker}), 201

    @app.post("/api/continuity/markers/<marker_uid>/reconcile")
    @require_roles("admin", "coordinator")
    def continuity_reconcile_marker(marker_uid: str):
        body = request.get_json(silent=True) or {}
        outage_uid = str(body.get("outage_uid") or "")
        try:
            result = reconcile_marker(
                g.db,
                outage_uid=outage_uid,
                marker_uid=marker_uid,
                decision=str(body.get("decision") or ""),
                note=str(body.get("note") or ""),
                reviewer=g.user["username"],
                region_code=active_region_code(g.db),
            )
        except ContinuityError as exc:
            return jsonify({"error": exc.code, "message": str(exc)}), exc.status
        g.db.commit()
        return jsonify({"ok": True, "reconciliation": result})

    @app.post("/api/continuity/outage/<outage_uid>/resolve")
    @require_roles("admin")
    def continuity_resolve_outage(outage_uid: str):
        body = request.get_json(silent=True) or {}
        try:
            outage = resolve_outage(
                g.db,
                outage_uid=outage_uid,
                resolution_note=str(body.get("resolution_note") or ""),
                resolved_by=g.user["username"],
                region_code=active_region_code(g.db),
            )
        except ContinuityError as exc:
            return jsonify({"error": exc.code, "message": str(exc)}), exc.status
        g.db.commit()
        return jsonify({"ok": True, "outage": outage})

    @app.get("/api/continuity/reconciliation/<outage_uid>")
    @require_roles("admin", "coordinator")
    def continuity_reconciliation(outage_uid: str):
        try:
            return jsonify(outage_reconciliation_report(g.db, outage_uid))
        except ContinuityError as exc:
            return jsonify({"error": exc.code, "message": str(exc)}), exc.status

    @app.get("/api/admin/legacy-import/mapping")
    @require_roles("admin")
    def admin_legacy_mapping():
        """Return the frozen, PHI-free legacy-EMR mapping profile."""
        return jsonify(preview_mapping("legacy-emr-v1"))

    @app.get("/api/admin/legacy-import/batches")
    @require_roles("admin")
    def admin_legacy_batches():
        """PHI-free batch ledger for operator-run legacy backfills (CLI)."""
        return jsonify({"batches": list_import_batches(g.db)})

    # ── G-13 / G-22: PHI-free TCO/ROI model and board dashboard ────────────────

    @app.get("/api/admin/finance/assumptions")
    @require_roles("admin")
    def admin_finance_assumptions():
        return jsonify(assumption_catalog())

    @app.post("/api/admin/finance/tco-preview")
    @require_roles("admin")
    def admin_finance_tco_preview():
        body = request.get_json(silent=True) or {}
        try:
            return jsonify(compute_tco_roi(body.get("assumptions") or body))
        except FinanceError as exc:
            return jsonify({"error": exc.code, "message": str(exc)}), exc.status

    @app.post("/api/admin/finance/tco-scenarios")
    @require_roles("admin")
    def admin_finance_save_scenario():
        body = request.get_json(silent=True) or {}
        try:
            saved = save_tco_scenario(
                g.db,
                label=str(body.get("label") or ""),
                assumptions=body.get("assumptions"),
                created_by=g.user["username"],
                region_code=active_region_code(g.db),
            )
        except FinanceError as exc:
            return jsonify({"error": exc.code, "message": str(exc)}), exc.status
        g.db.commit()
        return jsonify({"ok": True, "scenario": saved}), 201

    @app.get("/api/admin/finance/tco-scenarios")
    @require_roles("admin")
    def admin_finance_list_scenarios():
        return jsonify({"scenarios": list_tco_scenarios(g.db), "phi_free": True})

    @app.get("/api/admin/finance/tco-scenarios/<scenario_uid>")
    @require_roles("admin")
    def admin_finance_get_scenario(scenario_uid: str):
        scenario = get_tco_scenario(g.db, scenario_uid)
        if not scenario:
            return jsonify({"error": "not_found"}), 404
        return jsonify(scenario)

    @app.get("/api/admin/finance/tco-scenarios.csv")
    @require_roles("admin")
    def admin_finance_scenarios_csv():
        body = tco_scenarios_csv(list_tco_scenarios(g.db))
        return Response(
            body,
            mimetype="text/csv",
            headers={"Content-Disposition": "attachment; filename=khai-tco-scenarios.csv"},
        )

    @app.get("/api/admin/board/dashboard")
    @require_roles("admin")
    def admin_board_dashboard():
        return jsonify(compute_board_dashboard(g.db, cfg))

    # ── G-22: business-contact-only institutional relationship CRM ─────────────

    @app.get("/api/admin/crm/catalog")
    @require_roles("admin")
    def admin_crm_catalog():
        from .institutional_crm import ACCOUNT_TYPES, CRM_NOTICE, PROGRAMME_STAGES

        return jsonify({
            "account_types": sorted(ACCOUNT_TYPES),
            "programme_stages": sorted(PROGRAMME_STAGES),
            "phi_free": True,
            "notice": CRM_NOTICE,
        })

    @app.get("/api/admin/crm/accounts")
    @require_roles("admin")
    def admin_crm_accounts():
        return jsonify({"accounts": list_accounts(g.db), "phi_free": True})

    @app.post("/api/admin/crm/accounts")
    @require_roles("admin")
    def admin_crm_create_account():
        body = request.get_json(silent=True) or {}
        try:
            account = create_account(
                g.db,
                name=str(body.get("name") or ""),
                account_type=str(body.get("account_type") or ""),
                parent_uid=str(body.get("parent_uid") or ""),
                country_code=str(body.get("country_code") or ""),
                owner_team=str(body.get("owner_team") or ""),
                notes=str(body.get("notes") or ""),
                created_by=g.user["username"],
                region_code=active_region_code(g.db),
            )
        except CRMError as exc:
            return jsonify({"error": exc.code, "message": str(exc)}), exc.status
        g.db.commit()
        return jsonify({"ok": True, "account": account}), 201

    @app.get("/api/admin/crm/accounts/<account_uid>")
    @require_roles("admin")
    def admin_crm_get_account(account_uid: str):
        account = get_account(g.db, account_uid)
        if not account:
            return jsonify({"error": "not_found"}), 404
        from .institutional_crm import _account_summary

        return jsonify(_account_summary(g.db, account))

    @app.patch("/api/admin/crm/accounts/<account_uid>")
    @require_roles("admin")
    def admin_crm_update_account(account_uid: str):
        body = request.get_json(silent=True) or {}
        try:
            result = update_account(
                g.db,
                account_uid=account_uid,
                owner_team=body.get("owner_team"),
                notes=body.get("notes"),
                parent_uid=body.get("parent_uid"),
                updated_by=g.user["username"],
                region_code=active_region_code(g.db),
            )
        except CRMError as exc:
            return jsonify({"error": exc.code, "message": str(exc)}), exc.status
        g.db.commit()
        return jsonify({"ok": True, "account": result})

    @app.get("/api/admin/crm/programmes")
    @require_roles("admin")
    def admin_crm_programmes():
        return jsonify({"programmes": list_programmes(g.db, account_uid=request.args.get("account_uid", ""))})

    @app.post("/api/admin/crm/programmes")
    @require_roles("admin")
    def admin_crm_create_programme():
        body = request.get_json(silent=True) or {}
        try:
            prog = create_programme(
                g.db,
                account_uid=str(body.get("account_uid") or ""),
                name=str(body.get("name") or ""),
                stage=str(body.get("stage") or ""),
                owner=str(body.get("owner") or ""),
                notes=str(body.get("notes") or ""),
                created_by=g.user["username"],
                region_code=active_region_code(g.db),
            )
        except CRMError as exc:
            return jsonify({"error": exc.code, "message": str(exc)}), exc.status
        g.db.commit()
        return jsonify({"ok": True, "programme": prog}), 201

    @app.patch("/api/admin/crm/programmes/<programme_uid>/stage")
    @require_roles("admin")
    def admin_crm_programme_stage(programme_uid: str):
        body = request.get_json(silent=True) or {}
        try:
            result = update_programme_stage(
                g.db,
                programme_uid=programme_uid,
                stage=str(body.get("stage") or ""),
                note=str(body.get("note") or ""),
                updated_by=g.user["username"],
                region_code=active_region_code(g.db),
            )
        except CRMError as exc:
            return jsonify({"error": exc.code, "message": str(exc)}), exc.status
        g.db.commit()
        return jsonify({"ok": True, "programme": result})

    @app.post("/api/admin/crm/accounts/<account_uid>/links")
    @require_roles("admin")
    def admin_crm_link_lead(account_uid: str):
        body = request.get_json(silent=True) or {}
        try:
            result = link_lead(
                g.db,
                account_uid=account_uid,
                lead_uid=str(body.get("lead_uid") or ""),
                linked_by=g.user["username"],
                region_code=active_region_code(g.db),
            )
        except CRMError as exc:
            return jsonify({"error": exc.code, "message": str(exc)}), exc.status
        g.db.commit()
        return jsonify({"ok": True, "link": result})

    @app.get("/api/admin/crm/hierarchy")
    @require_roles("admin")
    def admin_crm_hierarchy():
        return jsonify(crm_hierarchy_report(g.db))

    @app.get("/api/admin/crm/accounts.csv")
    @require_roles("admin")
    def admin_crm_accounts_csv():
        return Response(
            crm_accounts_csv(g.db),
            mimetype="text/csv",
            headers={"Content-Disposition": "attachment; filename=khai-institutional-accounts.csv"},
        )

    # ── G-14 / G-23: onboarding checklist, air-gap manifest, training records ───

    @app.get("/api/training/curriculum")
    @require_roles("admin", "clinician", "pharmacist", "coordinator", "radiologist_mdt")
    def staff_training_curriculum():
        """Return the signed-in staff member's role-based curriculum (no answer keys)."""
        return jsonify(get_role_curriculum(g.user["role"]))

    @app.get("/api/admin/onboarding/checklist")
    @require_roles("admin")
    def admin_onboarding_checklist():
        return jsonify(get_onboarding_checklist(g.db))

    @app.post("/api/admin/onboarding/steps/<step_id>/confirm")
    @require_roles("admin")
    def admin_onboarding_confirm_step(step_id: str):
        body = request.get_json(silent=True) or {}
        try:
            result = confirm_onboarding_step(
                g.db,
                step_id=step_id,
                confirmed_by=g.user["username"],
                evidence_ref=str(body.get("evidence_ref") or ""),
                note=str(body.get("note") or ""),
                region_code=active_region_code(g.db),
            )
        except OnboardingError as exc:
            return jsonify({"error": exc.code, "message": str(exc)}), exc.status
        g.db.commit()
        return jsonify({"ok": True, "step": result})

    @app.get("/api/admin/onboarding/summary")
    @require_roles("admin")
    def admin_onboarding_summary():
        return jsonify(onboarding_summary(g.db))

    @app.get("/api/admin/installer/manifest")
    @require_roles("admin")
    def admin_installer_manifest():
        return jsonify(build_installer_manifest())

    @app.get("/api/admin/training/curricula")
    @require_roles("admin")
    def admin_training_curricula():
        return jsonify(curriculum_catalog())

    @app.get("/api/admin/training/refreshers")
    @require_roles("admin")
    def admin_training_refreshers():
        return jsonify(refresher_report(g.db))

    @app.get("/api/admin/training/records")
    @require_roles("admin")
    def admin_training_records():
        return jsonify({"records": list_training_records(g.db, username=request.args.get("username", ""))})

    @app.post("/api/admin/training/assessments")
    @require_roles("admin")
    def admin_training_assessments():
        body = request.get_json(silent=True) or {}
        try:
            record = record_competency_assessment(
                g.db,
                username=str(body.get("username") or ""),
                role=str(body.get("role") or ""),
                answers=body.get("answers") or {},
                evidence_ref=str(body.get("evidence_ref") or ""),
                recorded_by=g.user["username"],
                region_code=active_region_code(g.db),
            )
        except OnboardingError as exc:
            return jsonify({"error": exc.code, "message": str(exc)}), exc.status
        g.db.commit()
        return jsonify({"ok": True, "record": record}), 201

    @app.get("/api/admin/training/records/<record_uid>")
    @require_roles("admin")
    def admin_training_record(record_uid: str):
        record = get_training_record(g.db, record_uid)
        if not record:
            return jsonify({"error": "not_found"}), 404
        return jsonify(record)

    @app.get("/api/admin/training/records.csv")
    @require_roles("admin")
    def admin_training_records_csv():
        return Response(
            training_records_csv(g.db),
            mimetype="text/csv",
            headers={"Content-Disposition": "attachment; filename=khai-training-records.csv"},
        )

    @app.get("/api/admin/procurement/matrix")
    @require_roles("admin")
    def admin_procurement_matrix():
        """G-21: PHI-free requirement→evidence matrix derived from live readiness."""
        return jsonify(build_procurement_matrix(g.db, cfg))

    @app.get("/api/admin/procurement/matrix.csv")
    @require_roles("admin")
    def admin_procurement_matrix_csv():
        matrix = build_procurement_matrix(g.db, cfg)
        return Response(
            procurement_matrix_csv(matrix),
            mimetype="text/csv",
            headers={"Content-Disposition": "attachment; filename=khai-rfp-evidence-matrix.csv"},
        )

    @app.get("/api/admin/procurement/jurisdictions")
    @require_roles("admin")
    def admin_jurisdictions():
        """G-26: list draft regional compliance packs (not legal advice)."""
        return jsonify(list_jurisdiction_packs())

    @app.get("/api/admin/procurement/jurisdictions/<region_code>/csv")
    @require_roles("admin")
    def admin_jurisdiction_csv(region_code: str):
        try:
            pack = build_jurisdiction_pack(region_code, g.db, cfg)
        except KeyError:
            return jsonify({"error": "unknown_jurisdiction"}), 404
        return Response(
            jurisdiction_pack_csv(pack),
            mimetype="text/csv",
            headers={"Content-Disposition": f"attachment; filename=khai-{pack['region_code']}-compliance-map.csv"},
        )

    @app.get("/api/admin/procurement/jurisdictions/<region_code>")
    @require_roles("admin")
    def admin_jurisdiction_pack(region_code: str):
        try:
            return jsonify(build_jurisdiction_pack(region_code, g.db, cfg))
        except KeyError:
            return jsonify({"error": "unknown_jurisdiction"}), 404

    @app.get("/api/admin/procurement/counsel-review")
    @require_roles("admin")
    def admin_counsel_review_summary():
        """PHI-free summary of named human counsel/DPO review records for drafts."""
        return jsonify(counsel_review_summary(g.db))

    @app.post("/api/admin/procurement/counsel-review")
    @require_roles("admin")
    def admin_record_counsel_review():
        """Record a named human counsel/DPO review for one procurement/jurisdiction scope."""
        body = request.get_json(silent=True) or {}
        try:
            result = record_counsel_review(
                g.db, payload=body,
                actor=g.user["username"], role=g.user["role"],
                region_code=active_region_code(g.db),
            )
        except CounselReviewError as exc:
            return jsonify({"error": exc.code, "message": str(exc)}), exc.status
        g.db.commit()
        return jsonify(result), 201

    @app.get("/api/admin/accessibility/acr-draft")
    @require_roles("admin")
    def admin_acr_draft():
        """N-03: PHI-free draft ACR/VPAT worksheet (not a conformance claim)."""
        return jsonify(build_acr_draft(g.db, cfg))

    @app.get("/api/admin/accessibility/acr-draft.csv")
    @require_roles("admin")
    def admin_acr_draft_csv():
        draft = build_acr_draft(g.db, cfg)
        return Response(
            acr_draft_csv(draft),
            mimetype="text/csv",
            headers={"Content-Disposition": "attachment; filename=khai-acr-vpat-draft.csv"},
        )

    # ── G-24: named human contribution-to-asset attribution ──────────────────
    @app.get("/api/admin/governance/attributions")
    @require_roles("admin", "coordinator", "clinician", "pharmacist")
    def admin_list_attributions():
        return jsonify(list_attributions(
            g.db,
            asset_type=request.args.get("asset_type", ""),
            asset_id=request.args.get("asset_id", ""),
            limit=request.args.get("limit", 50),
        ))

    @app.get("/api/admin/governance/attributions/summary")
    @require_roles("admin", "coordinator", "clinician", "pharmacist")
    def admin_attributions_summary():
        return jsonify(attribution_summary(g.db))

    @app.post("/api/admin/governance/attributions")
    @require_roles("admin", "coordinator", "clinician", "pharmacist")
    def admin_record_attribution():
        body = request.get_json(silent=True) or {}
        try:
            result = record_attribution(
                g.db, payload=body,
                actor=g.user["username"], role=g.user["role"],
                region_code=active_region_code(g.db),
            )
        except AttributionError as exc:
            return jsonify({"error": exc.code, "message": str(exc)}), exc.status
        g.db.commit()
        return jsonify(result), 201

    # ── G-25: approval-gated incentive workflow (bookkeeping only) ───────────
    @app.get("/api/admin/governance/incentives/requests")
    @require_roles("admin", "coordinator")
    def admin_incentive_requests():
        return jsonify(list_approval_requests(g.db, limit=request.args.get("limit", 50)))

    @app.get("/api/admin/governance/incentives/summary")
    @require_roles("admin", "coordinator")
    def admin_incentive_summary():
        return jsonify(incentive_workflow_summary(g.db))

    @app.post("/api/admin/governance/incentives/requests")
    @require_roles("admin", "coordinator")
    def admin_create_incentive_request():
        body = request.get_json(silent=True) or {}
        try:
            result = create_approval_request(
                g.db, payload=body,
                actor=g.user["username"], role=g.user["role"],
                region_code=active_region_code(g.db),
            )
        except IncentiveWorkflowError as exc:
            return jsonify({"error": exc.code, "message": str(exc)}), exc.status
        g.db.commit()
        return jsonify(result), 201

    @app.post("/api/admin/governance/incentives/requests/<request_uid>/review")
    @require_roles("admin")
    def admin_review_incentive_request(request_uid):
        body = request.get_json(silent=True) or {}
        try:
            result = review_approval_request(
                g.db, uid=request_uid, payload=body,
                actor=g.user["username"], role=g.user["role"],
                region_code=active_region_code(g.db),
            )
        except IncentiveWorkflowError as exc:
            return jsonify({"error": exc.code, "message": str(exc)}), exc.status
        g.db.commit()
        return jsonify(result)

    @app.post("/api/admin/governance/incentives/requests/<request_uid>/disbursement")
    @require_roles("admin")
    def admin_record_incentive_disbursement(request_uid):
        body = request.get_json(silent=True) or {}
        try:
            result = record_disbursement(
                g.db, uid=request_uid, payload=body,
                actor=g.user["username"], role=g.user["role"],
                region_code=active_region_code(g.db),
            )
        except IncentiveWorkflowError as exc:
            return jsonify({"error": exc.code, "message": str(exc)}), exc.status
        g.db.commit()
        return jsonify(result)

    # ── N-07: local-only PHI-free aggregate federated benchmarking ───────────
    @app.get("/api/admin/benchmark/submissions")
    @require_roles("admin")
    def admin_benchmark_submissions():
        return jsonify(list_submissions(g.db, period=request.args.get("period", "")))

    @app.get("/api/admin/benchmark/summary")
    @require_roles("admin")
    def admin_benchmark_summary():
        return jsonify(benchmark_summary(g.db))

    @app.post("/api/admin/benchmark/submissions")
    @require_roles("admin")
    def admin_prepare_benchmark_submission():
        body = request.get_json(silent=True) or {}
        try:
            result = prepare_submission(
                g.db, payload=body,
                actor=g.user["username"], role=g.user["role"],
                region_code=active_region_code(g.db),
            )
        except BenchmarkError as exc:
            return jsonify({"error": exc.code, "message": str(exc)}), exc.status
        g.db.commit()
        return jsonify(result), 201

    @app.post("/api/admin/benchmark/combine")
    @require_roles("admin")
    def admin_combine_benchmark_submissions():
        body = request.get_json(silent=True) or {}
        submissions = body.get("submissions")
        if not isinstance(submissions, list):
            return jsonify({"error": "bad_request", "message": "submissions must be a list"}), 400
        try:
            return jsonify(combine_submissions(submissions, k_threshold=body.get("k_threshold", 5)))
        except BenchmarkError as exc:
            return jsonify({"error": exc.code, "message": str(exc)}), exc.status

    @app.get("/api/admin/readiness")
    @require_roles("admin")
    def admin_readiness():
        return jsonify(compute_buyer_readiness(g.db, cfg))

    @app.get("/api/admin/control-evidence-map")
    @require_roles("admin")
    def admin_control_evidence_map():
        readiness = compute_buyer_readiness(g.db, cfg)
        return jsonify(readiness["control_evidence_map"])

    @app.post("/api/sales/demo-request")
    @limiter.limit("8 per hour")
    def sales_demo_request():
        body = request.get_json(silent=True) or {}
        try:
            lead = create_demo_lead(g.db, body, source=str(body.get("source") or "web"))
        except ValueError as exc:
            return jsonify({"error": "invalid_lead", "message": str(exc)}), 400
        g.db.commit()
        return jsonify({"ok": True, "lead": lead}), 201

    @app.get("/api/sales/leads")
    @require_roles("admin", "coordinator")
    def sales_leads_list():
        status = (request.args.get("status") or "").strip().lower()
        try:
            leads = list_sales_leads(g.db, status=status)
        except ValueError as exc:
            return jsonify({"error": "invalid_status", "message": str(exc)}), 400
        return jsonify({"leads": leads, "count": len(leads)})

    @app.get("/api/sales/leads.csv")
    @require_roles("admin", "coordinator")
    def sales_leads_csv_export():
        leads = list_sales_leads(g.db, status="")
        body = sales_leads_csv(leads)
        return Response(
            body,
            mimetype="text/csv",
            headers={"Content-Disposition": "attachment; filename=khai-sales-leads.csv"},
        )

    @app.post("/api/sales/leads/<lead_uid>/status")
    @require_roles("admin", "coordinator")
    def sales_lead_status(lead_uid: str):
        body = request.get_json(silent=True) or {}
        try:
            res = update_sales_lead_status(
                g.db,
                lead_uid,
                body.get("status") or "",
                actor=g.user["username"],
                role=g.user["role"],
                region_code=active_region_code(g.db),
                note=body.get("note") or "",
            )
        except KeyError:
            return jsonify({"error": "not_found", "message": "Lead not found"}), 404
        except ValueError as exc:
            return jsonify({"error": "invalid_status", "message": str(exc)}), 400
        g.db.commit()
        return jsonify({"ok": True, **res})

    @app.get("/api/sales/leads/<lead_uid>/proposal.pdf")
    @require_roles("admin", "coordinator")
    def sales_lead_proposal_pdf(lead_uid: str):
        row = g.db.execute("SELECT * FROM sales_leads WHERE lead_uid = ?", (lead_uid,)).fetchone()
        if not row:
            return jsonify({"error": "not_found", "message": "Lead not found"}), 404
        lead = dict(row)
        lead["interests"] = json.loads(lead.pop("interests_json", "[]") or "[]")
        quote = recommend_b2b_package(lead)
        pdf_bytes = generate_b2b_proposal_pdf(lead, quote)
        return Response(
            pdf_bytes,
            mimetype="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="khai-proposal-{lead_uid}.pdf"'},
        )

    @app.get("/api/ops/resource-model")
    @require_roles()
    def ops_resource_model():
        return jsonify(compute_hospital_resource_model(g.db))

    @app.get("/fhir/metadata")
    def fhir_capability_statement():
        """Public, PHI-free draft CapabilityStatement listing implemented surfaces only."""
        return jsonify(build_capability_statement())

    @app.post("/fhir/Bundle")
    @require_roles("admin", "coordinator", "clinician")
    def fhir_ingest():
        bundle = request.get_json(silent=True) or {}
        reg = active_region_code(g.db)
        try:
            res = ingest_fhir_bundle(g.db, bundle, actor=g.user["username"], role=g.user["role"], region_code=reg)
        except ValueError as exc:
            return jsonify({"error": "invalid_fhir_bundle", "message": str(exc)}), 400
        agent_res = run_all_agents_for_patient(g.db, g.crypto, res["code"], actor=g.user["username"], role=g.user["role"], region_code=reg)
        g.db.commit()
        res["agents"] = agent_res
        return jsonify(res), 201

    @app.get("/fhir/Patient/<code>/$everything")
    @require_roles()
    def fhir_everything(code: str):
        code = code.upper()
        try:
            bundle = build_fhir_everything(g.db, code)
        except KeyError:
            return jsonify({"error": "not_found"}), 404
        append_audit(
            g.db,
            actor=g.user["username"],
            role=g.user["role"],
            action="fhir_everything_exported",
            resource_type="patient",
            resource_id=code,
            region_code=active_region_code(g.db),
            detail={"total_resources": bundle["total"]},
        )
        g.db.commit()
        return jsonify(bundle)

    # ── ABDM / ABHA Health Information Provider adapter ───────────────────────

    @app.get("/api/abdm/status")
    @require_roles()
    def abdm_status():
        return jsonify(adapter_status(g.db, cfg))

    @app.get("/api/abdm/conformance")
    @require_roles("admin", "coordinator", "clinician")
    def abdm_conformance():
        return jsonify(run_conformance())

    @app.get("/api/abdm/care-contexts/<code>")
    @require_roles()
    def abdm_care_contexts(code: str):
        code = code.upper()
        if not g.db.execute("SELECT 1 FROM patients WHERE code = ?", (code,)).fetchone():
            return jsonify({"error": "not_found"}), 404
        contexts = sync_care_contexts(g.db, code)
        g.db.commit()
        return jsonify({"code": code, "count": len(contexts), "care_contexts": contexts})

    @app.post("/api/abdm/patients/<code>/link-abha")
    @require_roles("coordinator", "admin")
    def abdm_link_abha(code: str):
        body = request.get_json(silent=True) or {}
        abha = body.get("abha") or body.get("abha_address") or body.get("abhaNumber") or ""
        try:
            result = link_patient_abha(
                g.db,
                g.crypto,
                code=code.upper(),
                abha=str(abha),
                actor=g.user["username"],
                role=g.user["role"],
                region_code=active_region_code(g.db),
            )
        except AbdmError as exc:
            return abdm_error(exc)
        g.db.commit()
        return jsonify(result), 201

    @app.post("/api/abdm/patients/<code>/care-contexts/link")
    @require_roles("coordinator", "clinician", "admin")
    def abdm_link_care_contexts(code: str):
        code = code.upper()
        if not g.db.execute("SELECT 1 FROM patients WHERE code = ?", (code,)).fetchone():
            return jsonify({"error": "not_found"}), 404
        body = request.get_json(silent=True) or {}
        raw = body.get("care_context_ids") or body.get("careContexts") or []
        if isinstance(raw, str):
            raw = [raw]
        ids = []
        for item in raw:
            if isinstance(item, str):
                ids.append(item)
            elif isinstance(item, dict):
                ref = item.get("care_context_id") or item.get("careContextReference") or item.get("referenceNumber")
                if ref:
                    ids.append(str(ref))
        linked = link_care_contexts(
            g.db,
            code=code,
            care_context_ids=ids,
            actor=g.user["username"],
            role=g.user["role"],
            region_code=active_region_code(g.db),
        )
        g.db.commit()
        return jsonify({"code": code, "count": len(linked), "linked": linked})

    @app.post("/api/abdm/hip/on-discover")
    @require_abdm_callback
    def abdm_on_discover():
        payload = request.get_json(silent=True) or {}
        if not payload:
            return jsonify({"error": "invalid_payload", "message": "A JSON body is required"}), 400
        result = handle_discover(
            g.db, g.crypto, payload,
            actor=g.user["username"], role=g.user["role"],
            region_code=active_region_code(g.db),
        )
        g.db.commit()
        return jsonify(result)

    @app.post("/api/abdm/hip/on-init")
    @require_abdm_callback
    def abdm_on_init():
        payload = request.get_json(silent=True) or {}
        if not payload:
            return jsonify({"error": "invalid_payload", "message": "A JSON body is required"}), 400
        result = handle_consent_init(
            g.db, g.crypto, payload,
            actor=g.user["username"], role=g.user["role"],
            region_code=active_region_code(g.db),
        )
        g.db.commit()
        return jsonify(result)

    @app.post("/api/abdm/hip/on-request")
    @require_abdm_callback
    def abdm_on_request():
        payload = request.get_json(silent=True) or {}
        if not payload:
            return jsonify({"error": "invalid_payload", "message": "A JSON body is required"}), 400
        try:
            result = handle_data_request(
                g.db, g.crypto, payload,
                actor=g.user["username"], role=g.user["role"],
                region_code=active_region_code(g.db),
            )
        except AbdmError as exc:
            g.db.rollback()
            return abdm_error(exc)
        g.db.commit()
        return jsonify(result)

    @app.post("/api/abdm/hip/on-notify")
    @require_abdm_callback
    def abdm_on_notify():
        payload = request.get_json(silent=True) or {}
        if not payload:
            return jsonify({"error": "invalid_payload", "message": "A JSON body is required"}), 400
        result = handle_consent_notify(
            g.db, g.crypto, payload,
            actor=g.user["username"], role=g.user["role"],
            region_code=active_region_code(g.db),
        )
        g.db.commit()
        return jsonify(result)

    @app.get("/api/abdm/outbox")
    @require_roles("admin", "coordinator")
    def abdm_outbox():
        status = (request.args.get("status") or "").strip() or None
        try:
            limit = int(request.args.get("limit", "100"))
        except ValueError:
            limit = 100
        return jsonify({"messages": list_outbox(g.db, status=status, limit=limit)})

    @app.post("/api/abdm/outbox/<message_id>/mark-sent")
    @require_roles("admin", "coordinator")
    def abdm_outbox_mark_sent(message_id: str):
        body = request.get_json(silent=True) or {}
        try:
            result = mark_outbox_sent(
                g.db,
                message_id,
                success=bool(body.get("success", True)),
                error=str(body.get("error") or ""),
            )
        except AbdmError as exc:
            return abdm_error(exc)
        g.db.commit()
        return jsonify(result)

    @app.post("/api/devices/register")
    @require_roles("coordinator", "admin")
    def register_sync_device():
        body = request.get_json(silent=True) or {}
        code = (body.get("code") or "").strip().upper()
        device_id = (body.get("device_id") or "").strip()
        label = (body.get("label") or "Mobile Device").strip()
        if not g.db.execute("SELECT 1 FROM patients WHERE code = ?", (code,)).fetchone():
            return jsonify({"error": "not_found", "message": "Patient not found"}), 404
        if len(device_id) < 8:
            return jsonify({"error": "invalid_device_id"}), 400
        raw_token = f"khai-dev-{uuid.uuid4().hex}"
        token_id = f"DEVTOK-{uuid.uuid4().hex[:6].upper()}"
        ts = now_iso()
        g.db.execute(
            """INSERT INTO sync_devices (token_digest, token_id, code, device_id, label, consent_version, consent_at, active, created_at)
               VALUES (?, ?, ?, ?, ?, '2.0', ?, 1, ?)""",
            (sha256_hex(raw_token), token_id, code, device_id, label, ts, ts),
        )
        append_audit(
            g.db,
            actor=g.user["username"],
            role=g.user["role"],
            action="sync_device_registered",
            resource_type="sync_device",
            resource_id=token_id,
            region_code=active_region_code(g.db),
            detail={"code": code, "device_id": device_id},
        )
        g.db.commit()
        return jsonify({"ok": True, "token_id": token_id, "bearer_token": raw_token}), 201

    @app.post("/api/sync")
    def mobile_sync_v2():
        device = authenticate_sync_device(g.db)
        if device is None:
            return jsonify({"error": "unauthorized", "message": "Valid device bearer token required"}), 401
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"error": "invalid_json"}), 400
        reg = active_region_code(g.db)
        try:
            res = ingest_khai_sync_v2(g.db, g.crypto, payload, device, reg)
        except PermissionError as exc:
            return jsonify({"error": "forbidden", "message": str(exc)}), 403
        except ValueError as exc:
            return jsonify({"error": "bad_request", "message": str(exc)}), 400
        agent_res = run_all_agents_for_patient(g.db, g.crypto, res["code"], actor=device["token_id"], role="patient_device", region_code=reg)
        g.db.commit()
        res["agents"] = agent_res
        return jsonify(res)

    # ── Audit Trail ───────────────────────────────────────────────────────────

    @app.get("/api/audit")
    @require_roles("admin", "coordinator", "clinician")
    def get_audit():
        rows = [dict(r) for r in g.db.execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT 60").fetchall()]
        return jsonify({"audit": rows})

    @app.get("/api/audit/verify")
    @require_roles()
    def verify_audit():
        return jsonify(verify_audit_chain(g.db))

    # ── Clinical Governance: Intended Use & Oversight Evidence ────────────────

    @app.get("/api/governance/intended-use")
    @require_roles()
    def governance_intended_use():
        return jsonify(get_intended_use_register())

    @app.get("/api/governance/oversight-evidence")
    @require_roles("admin", "coordinator", "clinician")
    def governance_oversight_evidence():
        return jsonify(compute_governance_evidence(g.db))

    @app.get("/api/governance/human-factors")
    @require_roles("admin", "coordinator", "clinician")
    def governance_human_factors():
        return jsonify(compute_human_factors_telemetry(g.db))

    @app.get("/api/governance/decision-conflicts/<proposal_uid>")
    @require_roles("admin", "coordinator")
    def governance_decision_conflicts(proposal_uid: str):
        """G-05: COI disclosures and logged engagements for a proposal's reviewer.

        Agenda evidence only. No patient code, proposal evidence, or rationale is
        returned, and no automated recusal or conflict determination is made.
        """
        row = g.db.execute(
            "SELECT proposal_uid, decided_by, decision, decided_at FROM agent_proposals WHERE proposal_uid = ?",
            (proposal_uid,),
        ).fetchone()
        if not row:
            return jsonify({"error": "not_found", "message": "Proposal not found"}), 404
        reviewer = str(request.args.get("reviewer") or row["decided_by"] or "").strip()
        return jsonify(
            {
                "proposal_uid": row["proposal_uid"],
                "decision": row["decision"],
                "decided_at": row["decided_at"],
                "conflict_context": compute_decision_conflict_context(g.db, reviewer),
            }
        )

    # -- G-01/G-02/G-03/G-05: human-run governance committee records (non-clinical) --

    def _gov_read(fn, *args, **kwargs):
        try:
            return jsonify(fn(g.db, *args, **kwargs))
        except GovernanceError as exc:
            return jsonify({"error": exc.code, "message": str(exc)}), exc.status

    def _gov_write(fn, *args, success_status=200, **kwargs):
        try:
            result = fn(
                g.db, *args, actor=g.user["username"], role=g.user["role"],
                region_code=active_region_code(g.db), **kwargs,
            )
        except GovernanceError as exc:
            g.db.rollback()
            return jsonify({"error": exc.code, "message": str(exc)}), exc.status
        g.db.commit()
        return jsonify(result), success_status

    @app.get("/api/governance/committee/summary")
    @require_roles()
    def gov_committee_summary():
        return _gov_read(committee_summary)

    @app.get("/api/governance/committee")
    @require_roles()
    def gov_committee_list():
        return _gov_read(list_committees)

    @app.post("/api/governance/committee")
    @require_roles("admin", "coordinator")
    def gov_committee_create():
        return _gov_write(create_committee, payload=request.get_json(silent=True) or {}, success_status=201)

    @app.get("/api/governance/committee/evidence-export")
    @app.get("/api/governance/committee/evidence-export.csv")
    @require_roles()
    def gov_committee_evidence_export():
        committee_uid = (request.args.get("committee_uid") or "").strip()
        try:
            limit = int(request.args.get("limit", "100"))
        except ValueError:
            limit = 100
        evidence = list_decision_evidence(g.db, committee_uid=committee_uid, limit=limit)
        as_csv = request.path.endswith(".csv") or (request.args.get("format") or "").lower() == "csv"
        if as_csv:
            return Response(
                decision_evidence_csv(evidence),
                mimetype="text/csv",
                headers={"Content-Disposition": "attachment; filename=khai-governance-decision-evidence.csv"},
            )
        return jsonify(evidence)

    @app.get("/api/governance/committees/<committee_uid>")
    @require_roles()
    def gov_committee_detail(committee_uid: str):
        return _gov_read(get_committee_detail, committee_uid)

    @app.post("/api/governance/committees/<committee_uid>/charters")
    @require_roles("admin", "coordinator")
    def gov_charter_create(committee_uid: str):
        return _gov_write(
            create_charter, committee_uid=committee_uid, payload=request.get_json(silent=True) or {}, success_status=201
        )

    @app.post("/api/governance/committee/charters/<charter_uid>/ratify")
    @require_roles("admin")
    def gov_charter_ratify(charter_uid: str):
        return _gov_write(ratify_charter, charter_uid=charter_uid, payload=request.get_json(silent=True) or {})

    @app.post("/api/governance/committees/<committee_uid>/members")
    @require_roles("admin", "coordinator")
    def gov_member_add(committee_uid: str):
        return _gov_write(
            add_member, committee_uid=committee_uid, payload=request.get_json(silent=True) or {}, success_status=201
        )

    @app.post("/api/governance/committee/members/<member_uid>/end")
    @require_roles("admin", "coordinator")
    def gov_member_end(member_uid: str):
        return _gov_write(end_member, member_uid=member_uid, payload=request.get_json(silent=True) or {})

    @app.post("/api/governance/committees/<committee_uid>/meetings")
    @require_roles("admin", "coordinator")
    def gov_meeting_create(committee_uid: str):
        return _gov_write(
            create_meeting, committee_uid=committee_uid, payload=request.get_json(silent=True) or {}, success_status=201
        )

    @app.post("/api/governance/committee/meetings/<meeting_uid>/open")
    @require_roles("admin", "coordinator")
    def gov_meeting_open(meeting_uid: str):
        return _gov_write(
            transition_meeting, meeting_uid=meeting_uid, action_kind="open", payload=request.get_json(silent=True) or {}
        )

    @app.post("/api/governance/committee/meetings/<meeting_uid>/close")
    @require_roles("admin", "coordinator")
    def gov_meeting_close(meeting_uid: str):
        return _gov_write(
            transition_meeting, meeting_uid=meeting_uid, action_kind="close", payload=request.get_json(silent=True) or {}
        )

    @app.post("/api/governance/committee/meetings/<meeting_uid>/minutes")
    @require_roles("admin", "coordinator")
    def gov_minutes_save(meeting_uid: str):
        return _gov_write(save_minutes, meeting_uid=meeting_uid, payload=request.get_json(silent=True) or {})

    @app.post("/api/governance/committees/<committee_uid>/agenda-items")
    @require_roles("admin", "coordinator")
    def gov_agenda_item_create(committee_uid: str):
        return _gov_write(
            create_agenda_item, committee_uid=committee_uid, payload=request.get_json(silent=True) or {}, success_status=201
        )

    @app.get("/api/governance/committee/agenda-items/<agenda_item_uid>")
    @require_roles()
    def gov_agenda_item_detail(agenda_item_uid: str):
        return _gov_read(get_agenda_item_detail, agenda_item_uid)

    @app.post("/api/governance/committee/agenda-items/<agenda_item_uid>/positions")
    @require_roles()
    def gov_position_record(agenda_item_uid: str):
        return _gov_write(
            record_position, agenda_item_uid=agenda_item_uid, payload=request.get_json(silent=True) or {}, success_status=201
        )

    @app.post("/api/governance/committee/agenda-items/<agenda_item_uid>/coi-links")
    @require_roles("admin", "coordinator")
    def gov_coi_link_create(agenda_item_uid: str):
        return _gov_write(
            link_coi_to_agenda, agenda_item_uid=agenda_item_uid, payload=request.get_json(silent=True) or {}, success_status=201
        )

    @app.get("/api/governance/committee/agenda-items/<agenda_item_uid>/conflicts")
    @require_roles("admin", "coordinator")
    def gov_agenda_conflicts(agenda_item_uid: str):
        return _gov_read(agenda_conflict_context, agenda_item_uid)

    @app.post("/api/governance/committee/coi-links/<link_uid>/recusal")
    @require_roles()
    def gov_recusal_record(link_uid: str):
        return _gov_write(record_recusal_decision, link_uid=link_uid, payload=request.get_json(silent=True) or {})

    @app.post("/api/governance/committee/agenda-items/<agenda_item_uid>/decisions")
    @require_roles("admin", "coordinator")
    def gov_decision_record(agenda_item_uid: str):
        return _gov_write(
            record_decision, agenda_item_uid=agenda_item_uid, payload=request.get_json(silent=True) or {}, success_status=201
        )

    @app.post("/api/governance/committee/decisions/<decision_uid>/independent-review")
    @require_roles()
    def gov_independent_review_record(decision_uid: str):
        return _gov_write(
            record_independent_review, decision_uid=decision_uid, payload=request.get_json(silent=True) or {}, success_status=201
        )

    @app.get("/api/governance/committee/decisions/<decision_uid>/evidence")
    @app.get("/api/governance/committee/decisions/<decision_uid>/evidence.csv")
    @require_roles()
    def gov_decision_evidence(decision_uid: str):
        try:
            ev = get_decision_evidence(g.db, decision_uid)
        except GovernanceError as exc:
            return jsonify({"error": exc.code, "message": str(exc)}), exc.status
        if request.path.endswith(".csv") or (request.args.get("format") or "").lower() == "csv":
            wrapped = {"decisions": [ev]}
            return Response(
                decision_evidence_csv(wrapped),
                mimetype="text/csv",
                headers={"Content-Disposition": "attachment; filename=khai-decision-evidence.csv"},
            )
        return jsonify(ev)

    @app.post("/api/governance/committee/decisions/<decision_uid>/reconsideration-requests")
    @require_roles()
    def gov_reconsideration_request(decision_uid: str):
        return _gov_write(
            request_reconsideration, decision_uid=decision_uid, payload=request.get_json(silent=True) or {}, success_status=201
        )

    @app.post("/api/governance/committee/reconsideration-requests/<request_uid>/review")
    @require_roles("admin", "coordinator")
    def gov_reconsideration_review(request_uid: str):
        return _gov_write(review_reconsideration, request_uid=request_uid, payload=request.get_json(silent=True) or {})

    @app.get("/api/governance/intended-use/revisions")
    @require_roles()
    def gov_iu_revisions_list():
        return _gov_read(get_intended_use_revisions_view)

    @app.post("/api/governance/intended-use/revisions")
    @require_roles("admin", "coordinator")
    def gov_iu_revision_create():
        return _gov_write(
            create_intended_use_revision, payload=request.get_json(silent=True) or {}, success_status=201
        )

    # ── N-05 Shadow mode / observe-only sandbox ───────────────────────────────

    @app.get("/api/shadow/status")
    @require_roles("admin", "coordinator", "clinician")
    def shadow_status():
        evidence = compute_shadow_evidence(cfg["SHADOW_DB_PATH"], cfg)
        evidence["allowed_post_paths"] = sorted(SHADOW_ALLOWED_POST_PATHS)
        evidence["allowed_prefixes"] = list(SHADOW_ALLOWED_PREFIXES)
        return jsonify(evidence)

    @app.post("/api/shadow/sweep")
    @require_roles("admin", "coordinator")
    def shadow_sweep():
        try:
            result = run_shadow_sweep(
                source_db_path=cfg["DB_PATH"],
                shadow_db_path=cfg["SHADOW_DB_PATH"],
                actor=g.user["username"],
                role=g.user["role"],
                region_code=active_region_code(g.db),
            )
        except ShadowError as exc:
            return jsonify({"error": exc.code, "message": str(exc)}), exc.status
        return jsonify({"ok": True, "shadow": result})

    @app.get("/api/shadow/proposals")
    @require_roles("admin", "coordinator", "clinician")
    def shadow_proposals():
        status = (request.args.get("status") or "").strip()
        try:
            limit = int(request.args.get("limit", "100"))
        except ValueError:
            limit = 100
        return jsonify(
            {
                "proposals": list_shadow_proposals(cfg["SHADOW_DB_PATH"], limit=limit, status=status),
                "mode": "observe_only_sandbox",
                "clinical_actions": 0,
            }
        )

    @app.post("/api/shadow/proposals/<proposal_uid>/review")
    @require_roles("admin", "coordinator", "clinician")
    def shadow_proposal_review(proposal_uid: str):
        body = request.get_json(silent=True) or {}
        try:
            result = review_shadow_proposal(
                cfg["SHADOW_DB_PATH"],
                proposal_uid,
                decision=(body.get("decision") or "").strip(),
                rationale=body.get("rationale") or "",
                reviewer_role=g.user["role"],
                actor=g.user["username"],
            )
        except ShadowError as exc:
            return jsonify({"error": exc.code, "message": str(exc)}), exc.status
        return jsonify(result)

    @app.get("/api/shadow/audit/verify")
    @require_roles("admin", "coordinator", "clinician")
    def shadow_audit_verify():
        from .shadow import connect_shadow_db

        conn = connect_shadow_db(cfg["SHADOW_DB_PATH"])
        try:
            return jsonify(verify_shadow_audit_chain(conn))
        finally:
            conn.close()

    # ── Sustainability, Retention & Offline-Sync Health ───────────────────────

    @app.get("/api/admin/sustainability")
    @require_roles("admin")
    def sustainability_report():
        return jsonify(compute_sustainability_report(g.db))

    @app.post("/api/admin/sustainability/retention")
    @require_roles("admin")
    def sustainability_retention():
        body = request.get_json(silent=True) or {}
        days = body.get("days")
        hl7_days = body.get("hl7_days")
        dry_run = body.get("dry_run", True) is not False
        try:
            res = run_retention(
                g.db,
                actor=g.user["username"],
                role=g.user["role"],
                region_code=active_region_code(g.db),
                days=int(days) if days is not None else None,
                hl7_days=int(hl7_days) if hl7_days is not None else None,
                dry_run=dry_run,
            )
        except (TypeError, ValueError):
            return jsonify({"error": "invalid_retention_days", "message": "days and hl7_days must be integers"}), 400
        return jsonify({"ok": True, "retention": res})

    # ── Monetisation Plans, Licensing & Invoice Ledger ────────────────────────

    @app.get("/api/billing/workspace")
    @require_roles()
    def billing_workspace():
        reg = (request.args.get("region") or active_region_code(g.db)).strip().upper()
        annual = request.args.get("annual", "0") in ("1", "true", "True")
        return jsonify(get_billing_workspace(g.db, reg, annual=annual))

    @app.post("/api/billing/subscribe")
    @require_roles("admin")
    def billing_subscribe():
        body = request.get_json(silent=True) or {}
        plan_code = body.get("plan_code") or ""
        cycle = body.get("billing_cycle") or "monthly"
        reg = (body.get("region_code") or active_region_code(g.db)).strip().upper()
        addons = body.get("addons") or []
        try:
            res = switch_subscription(
                g.db,
                plan_code=plan_code,
                billing_cycle=cycle,
                region_code=reg,
                addons=addons,
                actor=g.user["username"],
                role=g.user["role"],
            )
        except ValueError as exc:
            return jsonify({"error": "invalid_plan", "message": str(exc)}), 400
        g.db.commit()
        return jsonify({"ok": True, **res})

    @app.post("/api/billing/invoices/<invoice_uid>/mark-paid")
    @require_roles("admin")
    def billing_mark_paid(invoice_uid: str):
        row = g.db.execute("SELECT * FROM invoices WHERE invoice_uid = ?", (invoice_uid,)).fetchone()
        if not row:
            return jsonify({"error": "not_found"}), 404
        ts = now_iso()
        g.db.execute("UPDATE invoices SET status = 'paid', paid_at = ? WHERE invoice_uid = ?", (ts, invoice_uid))
        append_audit(
            g.db,
            actor=g.user["username"],
            role=g.user["role"],
            action="invoice_marked_paid",
            resource_type="invoice",
            resource_id=invoice_uid,
            region_code=active_region_code(g.db),
            detail={"amount": row["amount"], "currency": row["currency"]},
        )
        g.db.commit()
        return jsonify({"ok": True, "invoice_uid": invoice_uid, "status": "paid"})

    @app.post("/api/billing/webhooks/payment")
    def billing_payment_webhook():
        sig = request.headers.get("X-Khai-Signature", "")
        raw_body = request.get_data()
        try:
            normalized = normalize_provider_webhook(raw_body, request.headers, cfg)
            res = process_payment_webhook(
                g.db, raw_body, sig, cfg["PAYMENT_WEBHOOK_SECRET"], normalized=normalized
            )
        except PermissionError as exc:
            return jsonify({"error": "invalid_signature", "message": str(exc)}), 401
        except KeyError as exc:
            return jsonify({"error": "not_found", "message": str(exc)}), 404
        except (ValueError, json.JSONDecodeError, UnicodeDecodeError) as exc:
            return jsonify({"error": "bad_request", "message": str(exc)}), 400
        g.db.commit()
        return jsonify(res)

    @app.get("/api/admin/billing/reconcile/<order_uid>")
    @require_roles("admin")
    def admin_billing_reconcile(order_uid: str):
        """Read-only gateway status comparison; never settles an invoice."""
        row = g.db.execute("SELECT * FROM consumer_orders WHERE order_uid = ?", (order_uid,)).fetchone()
        if not row:
            return jsonify({"error": "not_found"}), 404
        try:
            result = reconcile_gateway_order(cfg, dict(row))
        except ValueError as exc:
            return jsonify({"error": "reconcile_unavailable", "message": str(exc)}), 400
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            return jsonify({"error": "gateway_unreachable", "message": str(exc)}), 502
        inv = g.db.execute(
            "SELECT status, paid_at FROM invoices WHERE invoice_uid = ?", (row["invoice_uid"],)
        ).fetchone()
        result["local_invoice_status"] = inv["status"] if inv else "unknown"
        return jsonify(result)

    # ── Public Consumer & Self-Serve Storefront ───────────────────────────────

    def _require_order_access_token(row) -> tuple[str, int] | None:
        """Require the 256-bit capability token issued at checkout (constant-time compare)."""
        columns = row.keys() if hasattr(row, "keys") else ()
        expected = str(row["order_access_token"] or "") if "order_access_token" in columns else ""
        body = request.get_json(silent=True) if request.is_json else None
        # Header only on GETs so capability tokens never enter URLs/access logs;
        # JSON body fallback is permitted for POST confirm-sandbox clients.
        supplied = (
            request.headers.get("X-Order-Access-Token")
            or (body.get("access_token") if isinstance(body, dict) and request.method == "POST" else None)
            or ""
        )
        if not expected or not isinstance(supplied, str) or not hmac.compare_digest(expected, supplied):
            return jsonify({"error": "not_found", "message": "Order not found"}), 404
        return None

    @app.get("/api/store/catalog")
    @limiter.limit("60 per minute")
    def public_store_catalog():
        reg = (request.args.get("region") or active_region_code(g.db)).strip().upper()
        annual = request.args.get("annual", "0") in ("1", "true", "True")
        return jsonify(get_public_store_catalog(reg, annual=annual))

    @app.post("/api/store/checkout")
    @limiter.limit("30 per minute")
    def public_store_checkout():
        body = request.get_json(silent=True) or {}
        try:
            order = create_consumer_checkout(
                g.db,
                cfg,
                buyer_name=body.get("buyer_name") or "",
                buyer_email=body.get("buyer_email") or "",
                plan_code=body.get("plan_code") or "",
                billing_cycle=body.get("billing_cycle") or "monthly",
                region_code=body.get("region_code") or active_region_code(g.db),
                payment_method=body.get("payment_method") or "stripe_card",
                accepted_terms=bool(body.get("accepted_terms")),
                addons=body.get("addons") or [],
            )
        except ValueError as exc:
            return jsonify({"error": "invalid_checkout", "message": str(exc)}), 400
        g.db.commit()
        return jsonify({"ok": True, "order": order}), 201

    @app.post("/api/store/checkout/<order_uid>/confirm-sandbox")
    @limiter.limit("20 per minute")
    def public_store_confirm_sandbox(order_uid: str):
        order = g.db.execute("SELECT * FROM consumer_orders WHERE order_uid = ?", (order_uid,)).fetchone()
        if not order:
            return jsonify({"error": "not_found", "message": "Order not found"}), 404
        denied = _require_order_access_token(order)
        if denied is not None:
            return denied
        if order["provider_mode"] != "sandbox":
            return jsonify({"error": "not_sandbox", "message": "Live gateway orders must settle via payment webhook"}), 400
        if order["status"] == "active":
            return jsonify({"ok": True, "order": attach_portal_provision_details(g.db, dict(order))})
        hook_payload = json.dumps(
            {
                "event_id": f"sandbox_{order['order_uid']}",
                "provider": order["payment_method"],
                "event_type": "payment.succeeded",
                "invoice_uid": order["invoice_uid"],
            }
        ).encode("utf-8")
        sig = sign_webhook_payload(hook_payload, cfg["PAYMENT_WEBHOOK_SECRET"])
        process_payment_webhook(g.db, hook_payload, sig, cfg["PAYMENT_WEBHOOK_SECRET"])
        g.db.commit()
        updated = dict(g.db.execute("SELECT * FROM consumer_orders WHERE order_uid = ?", (order_uid,)).fetchone())
        return jsonify({"ok": True, "order": attach_portal_provision_details(g.db, updated)})

    @app.get("/api/store/orders/<order_uid>")
    @limiter.limit("60 per minute")
    def public_store_order_status(order_uid: str):
        row = g.db.execute("SELECT * FROM consumer_orders WHERE order_uid = ?", (order_uid,)).fetchone()
        if not row:
            return jsonify({"error": "not_found"}), 404
        denied = _require_order_access_token(row)
        if denied is not None:
            return denied
        data = dict(row)
        # Redact credentials on subsequent polling reads; shown at activation time and in setup export.
        if data.get("device_sync_token"):
            data["device_sync_token_masked"] = data["device_sync_token"][:12] + "..." + data["device_sync_token"][-4:]
            data.pop("device_sync_token", None)
        data.pop("order_access_token", None)
        return jsonify({"order": data})

    @app.get("/api/store/orders/<order_uid>/receipt.pdf")
    @limiter.limit("60 per minute")
    def public_store_receipt_pdf(order_uid: str):
        row = g.db.execute("SELECT * FROM consumer_orders WHERE order_uid = ?", (order_uid,)).fetchone()
        if not row:
            return jsonify({"error": "not_found"}), 404
        denied = _require_order_access_token(row)
        if denied is not None:
            return denied
        pdf_bytes = generate_purchase_receipt_pdf(dict(row))
        return Response(
            pdf_bytes,
            mimetype="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="khai-receipt-{order_uid}.pdf"'},
        )

    return app
