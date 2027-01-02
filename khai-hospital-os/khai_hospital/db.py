"""SQLite WAL database layer for KHAI Hospital OS."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def connect(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path, timeout=15, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=15000")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA temp_store=MEMORY")
    return conn


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS site_config (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    display_name TEXT NOT NULL,
    role TEXT NOT NULL,
    department TEXT NOT NULL DEFAULT 'General Medicine',
    password_hash TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    identity_provider TEXT NOT NULL DEFAULT 'local',
    external_id_hash TEXT NOT NULL DEFAULT '',
    idp_groups_json TEXT NOT NULL DEFAULT '[]',
    token_version INTEGER NOT NULL DEFAULT 1,
    idp_deprovisioned_at TEXT
);

CREATE TABLE IF NOT EXISTS service_identities (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    token_digest TEXT NOT NULL UNIQUE,
    scopes_json TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    created_by TEXT NOT NULL,
    last_used_at TEXT,
    use_count INTEGER NOT NULL DEFAULT 0,
    revoked_at TEXT,
    site_codes_json TEXT NOT NULL DEFAULT '[]'
);

-- G-16 org/chain -> site -> ward hierarchy and explicit site scopes
CREATE TABLE IF NOT EXISTS tenant_orgs (
    org_code TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    org_type TEXT NOT NULL DEFAULT 'hospital_chain',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tenant_sites (
    site_code TEXT PRIMARY KEY,
    org_code TEXT NOT NULL REFERENCES tenant_orgs(org_code),
    name TEXT NOT NULL,
    region_code TEXT NOT NULL DEFAULT 'SG',
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tenant_site_wards (
    site_code TEXT NOT NULL REFERENCES tenant_sites(site_code),
    ward TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (site_code, ward)
);

CREATE TABLE IF NOT EXISTS user_site_scopes (
    username TEXT NOT NULL REFERENCES users(username) ON DELETE CASCADE,
    site_code TEXT NOT NULL REFERENCES tenant_sites(site_code),
    created_at TEXT NOT NULL,
    PRIMARY KEY (username, site_code)
);

CREATE TABLE IF NOT EXISTS patients (
    code TEXT PRIMARY KEY,
    age_band TEXT NOT NULL,
    sex TEXT NOT NULL DEFAULT 'unknown',
    ward_or_clinic TEXT NOT NULL DEFAULT 'Outpatient Chronic Care',
    region_code TEXT NOT NULL DEFAULT 'SG',
    conditions_json TEXT NOT NULL DEFAULT '[]',
    assigned_clinician TEXT,
    risk_tier TEXT NOT NULL DEFAULT 'standard',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS identity_links (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL REFERENCES patients(code) ON DELETE CASCADE,
    system_type TEXT NOT NULL,
    external_id_enc BLOB NOT NULL,
    external_id_last4 TEXT NOT NULL,
    consent_id INTEGER,
    active INTEGER NOT NULL DEFAULT 1,
    linked_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    revoked_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_identity_code ON identity_links(code);

CREATE TABLE IF NOT EXISTS consents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL REFERENCES patients(code) ON DELETE CASCADE,
    region_code TEXT NOT NULL,
    purpose TEXT NOT NULL,
    consent_version TEXT NOT NULL,
    language TEXT NOT NULL DEFAULT 'en',
    status TEXT NOT NULL DEFAULT 'active',
    granted_at TEXT NOT NULL,
    revoked_at TEXT,
    recorded_by TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_consents_code ON consents(code);

CREATE TABLE IF NOT EXISTS sync_devices (
    token_digest TEXT PRIMARY KEY,
    token_id TEXT NOT NULL UNIQUE,
    code TEXT NOT NULL REFERENCES patients(code) ON DELETE CASCADE,
    device_id TEXT NOT NULL,
    label TEXT NOT NULL,
    consent_version TEXT NOT NULL,
    consent_at TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS day_records (
    code TEXT NOT NULL REFERENCES patients(code) ON DELETE CASCADE,
    date TEXT NOT NULL,
    device_id TEXT NOT NULL,
    payload_enc BLOB NOT NULL,
    completeness TEXT NOT NULL DEFAULT 'partial',
    updated_at TEXT NOT NULL,
    PRIMARY KEY (code, date)
);
CREATE INDEX IF NOT EXISTS idx_days_updated ON day_records(updated_at);

CREATE TABLE IF NOT EXISTS observations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL REFERENCES patients(code) ON DELETE CASCADE,
    source TEXT NOT NULL,
    loinc_code TEXT NOT NULL,
    display TEXT NOT NULL,
    value_num REAL,
    value_text TEXT,
    unit TEXT NOT NULL DEFAULT '',
    interpretation TEXT NOT NULL DEFAULT 'N',
    observed_at TEXT NOT NULL,
    raw_ref TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_obs_code_at ON observations(code, observed_at);

CREATE TABLE IF NOT EXISTS ews_assessments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL REFERENCES patients(code) ON DELETE CASCADE,
    news2_score INTEGER NOT NULL,
    risk_level TEXT NOT NULL,
    sepsis_concern INTEGER NOT NULL DEFAULT 0,
    parameters_json TEXT NOT NULL DEFAULT '{}',
    assessed_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ews_code_at ON ews_assessments(code, assessed_at);

CREATE TABLE IF NOT EXISTS beds (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ward TEXT NOT NULL,
    bed_label TEXT NOT NULL,
    bed_type TEXT NOT NULL DEFAULT 'inpatient',
    status TEXT NOT NULL DEFAULT 'available',
    patient_code TEXT REFERENCES patients(code) ON DELETE SET NULL,
    occupied_since TEXT,
    expected_discharge TEXT,
    discharge_barrier TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL,
    UNIQUE(ward, bed_label)
);
CREATE INDEX IF NOT EXISTS idx_beds_status ON beds(status);
CREATE INDEX IF NOT EXISTS idx_beds_patient ON beds(patient_code);

CREATE TABLE IF NOT EXISTS diagnostic_studies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    study_uid TEXT NOT NULL UNIQUE,
    code TEXT NOT NULL REFERENCES patients(code) ON DELETE CASCADE,
    modality TEXT NOT NULL,
    study_type TEXT NOT NULL,
    department TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'ordered',
    priority TEXT NOT NULL DEFAULT 'routine',
    ordered_at TEXT NOT NULL,
    acquired_at TEXT,
    ai_preread_json TEXT NOT NULL DEFAULT '{}',
    clinician_report TEXT NOT NULL DEFAULT '',
    signed_by TEXT,
    signed_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_studies_code ON diagnostic_studies(code);

CREATE TABLE IF NOT EXISTS mdt_cases (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    case_uid TEXT NOT NULL UNIQUE,
    code TEXT NOT NULL REFERENCES patients(code) ON DELETE CASCADE,
    title TEXT NOT NULL,
    departments_json TEXT NOT NULL,
    summary_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'assembled',
    chair_clinician TEXT,
    decision_note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    decided_at TEXT
);

CREATE TABLE IF NOT EXISTS med_orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_uid TEXT NOT NULL UNIQUE,
    code TEXT NOT NULL REFERENCES patients(code) ON DELETE CASCADE,
    medication_name TEXT NOT NULL,
    rxnorm_or_code TEXT NOT NULL DEFAULT '',
    dose TEXT NOT NULL,
    frequency TEXT NOT NULL,
    prescriber TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    prescribed_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_orders_code ON med_orders(code);

CREATE TABLE IF NOT EXISTS med_admin_plans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_uid TEXT NOT NULL UNIQUE REFERENCES med_orders(order_uid) ON DELETE CASCADE,
    code TEXT NOT NULL REFERENCES patients(code) ON DELETE CASCADE,
    route TEXT NOT NULL DEFAULT 'oral',
    food_relation TEXT NOT NULL DEFAULT 'unspecified',
    dose_amount TEXT NOT NULL DEFAULT '',
    dose_unit TEXT NOT NULL DEFAULT '',
    frequency_code TEXT NOT NULL DEFAULT 'CUSTOM',
    times_json TEXT NOT NULL DEFAULT '[]',
    window_before_min INTEGER NOT NULL DEFAULT 60,
    window_after_min INTEGER NOT NULL DEFAULT 60,
    duration_days INTEGER,
    days_supply INTEGER,
    high_alert INTEGER NOT NULL DEFAULT 0,
    instruction_text TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'active',
    needs_review INTEGER NOT NULL DEFAULT 0,
    review_note TEXT NOT NULL DEFAULT '',
    created_by TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_admin_plans_code ON med_admin_plans(code);

CREATE TABLE IF NOT EXISTS med_dose_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_uid TEXT NOT NULL REFERENCES med_orders(order_uid) ON DELETE CASCADE,
    code TEXT NOT NULL REFERENCES patients(code) ON DELETE CASCADE,
    scheduled_at TEXT NOT NULL,
    window_start TEXT NOT NULL,
    window_end TEXT NOT NULL,
    slot_label TEXT NOT NULL DEFAULT '',
    food_relation TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'scheduled',
    taken_at TEXT,
    confirmed_by TEXT,
    confirmed_role TEXT,
    confirmation_method TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    UNIQUE(order_uid, scheduled_at)
);
CREATE INDEX IF NOT EXISTS idx_dose_events_code_at ON med_dose_events(code, scheduled_at);
CREATE INDEX IF NOT EXISTS idx_dose_events_status ON med_dose_events(status, window_end);
CREATE INDEX IF NOT EXISTS idx_dose_events_order ON med_dose_events(order_uid, scheduled_at);

CREATE TABLE IF NOT EXISTS med_dispenses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dispense_uid TEXT NOT NULL UNIQUE,
    order_uid TEXT NOT NULL REFERENCES med_orders(order_uid) ON DELETE CASCADE,
    code TEXT NOT NULL REFERENCES patients(code) ON DELETE CASCADE,
    qr_token TEXT NOT NULL,
    quantity TEXT NOT NULL,
    pharmacist TEXT NOT NULL,
    dispensed_at TEXT NOT NULL,
    handover_confirmed INTEGER NOT NULL DEFAULT 0,
    handover_at TEXT,
    handover_by TEXT
);
CREATE INDEX IF NOT EXISTS idx_dispenses_code ON med_dispenses(code);

CREATE TABLE IF NOT EXISTS med_discrepancies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL REFERENCES patients(code) ON DELETE CASCADE,
    order_uid TEXT,
    medication_name TEXT NOT NULL,
    discrepancy_type TEXT NOT NULL,
    severity TEXT NOT NULL DEFAULT 'medium',
    detail TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',
    owner_role TEXT NOT NULL DEFAULT 'pharmacist',
    resolution_note TEXT NOT NULL DEFAULT '',
    resolved_by TEXT,
    created_at TEXT NOT NULL,
    resolved_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_disc_status ON med_discrepancies(status);

CREATE TABLE IF NOT EXISTS agent_proposals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    proposal_uid TEXT NOT NULL UNIQUE,
    code TEXT NOT NULL REFERENCES patients(code) ON DELETE CASCADE,
    agent_name TEXT NOT NULL,
    rule_version TEXT NOT NULL,
    category TEXT NOT NULL,
    priority TEXT NOT NULL,
    title TEXT NOT NULL,
    rationale TEXT NOT NULL,
    evidence_json TEXT NOT NULL,
    confidence_note TEXT NOT NULL,
    requires_human_signoff INTEGER NOT NULL DEFAULT 1,
    decision TEXT NOT NULL DEFAULT 'pending',
    decision_note TEXT NOT NULL DEFAULT '',
    decided_by TEXT,
    decided_at TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_prop_code ON agent_proposals(code);

CREATE TABLE IF NOT EXISTS review_tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_uid TEXT NOT NULL UNIQUE,
    code TEXT NOT NULL REFERENCES patients(code) ON DELETE CASCADE,
    task_type TEXT NOT NULL,
    owner_role TEXT NOT NULL,
    priority TEXT NOT NULL,
    title TEXT NOT NULL,
    detail TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',
    sla_due_at TEXT NOT NULL,
    assigned_to TEXT,
    resolved_by TEXT,
    resolution_note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    resolved_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_tasks_status ON review_tasks(status);

CREATE TABLE IF NOT EXISTS followups (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    followup_uid TEXT NOT NULL UNIQUE,
    code TEXT NOT NULL REFERENCES patients(code) ON DELETE CASCADE,
    channel TEXT NOT NULL,
    followup_type TEXT NOT NULL,
    scheduled_for TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'scheduled',
    clinician TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    messages_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    completed_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_followups_code ON followups(code);

-- ── Patient portal & engagement (additive, consent-scoped) ──────────────────
CREATE TABLE IF NOT EXISTS patient_portal_tokens (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    token_uid TEXT NOT NULL UNIQUE,
    code TEXT NOT NULL REFERENCES patients(code) ON DELETE CASCADE,
    token_digest TEXT NOT NULL UNIQUE,
    pin_hash TEXT NOT NULL,
    label TEXT NOT NULL DEFAULT 'Patient portal',
    status TEXT NOT NULL DEFAULT 'active',
    expires_at TEXT NOT NULL,
    last_used_at TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    revoked_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_portal_tokens_code ON patient_portal_tokens(code, status);

CREATE TABLE IF NOT EXISTS patient_portal_login_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    token_uid TEXT NOT NULL,
    success INTEGER NOT NULL DEFAULT 0,
    ip_hash TEXT NOT NULL DEFAULT '',
    attempted_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_portal_login_token_time ON patient_portal_login_events(token_uid, attempted_at);

CREATE TABLE IF NOT EXISTS patient_checkins (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    checkin_uid TEXT NOT NULL UNIQUE,
    code TEXT NOT NULL REFERENCES patients(code) ON DELETE CASCADE,
    symptoms_json TEXT NOT NULL DEFAULT '[]',
    severity INTEGER NOT NULL DEFAULT 2,
    temperature_c REAL,
    spo2 INTEGER,
    systolic INTEGER,
    diastolic INTEGER,
    notes TEXT NOT NULL DEFAULT '',
    urgency TEXT NOT NULL DEFAULT 'medium',
    emergency INTEGER NOT NULL DEFAULT 0,
    response_text TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'new',
    task_uid TEXT,
    created_at TEXT NOT NULL,
    reviewed_by TEXT,
    reviewed_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_checkins_code_at ON patient_checkins(code, created_at);

CREATE TABLE IF NOT EXISTS patient_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    request_uid TEXT NOT NULL UNIQUE,
    code TEXT NOT NULL REFERENCES patients(code) ON DELETE CASCADE,
    request_type TEXT NOT NULL,
    order_uid TEXT,
    status TEXT NOT NULL DEFAULT 'submitted',
    requested_for TEXT,
    preferred_window TEXT NOT NULL DEFAULT 'any',
    mode TEXT NOT NULL DEFAULT 'in_person',
    reason TEXT NOT NULL DEFAULT '',
    resolution_note TEXT NOT NULL DEFAULT '',
    task_uid TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_patient_requests_code ON patient_requests(code, created_at);
CREATE INDEX IF NOT EXISTS idx_patient_requests_status ON patient_requests(status, request_type);

-- Meal-photo review uploads (local disk only; no third-party sending, no auto estimates)
CREATE TABLE IF NOT EXISTS nutrition_analyses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    analysis_uid TEXT NOT NULL UNIQUE,
    code TEXT NOT NULL REFERENCES patients(code) ON DELETE CASCADE,
    scope TEXT NOT NULL DEFAULT 'portal',
    status TEXT NOT NULL DEFAULT 'stored_pending_review',
    provider TEXT NOT NULL DEFAULT 'none',
    mime_type TEXT NOT NULL DEFAULT '',
    image_path TEXT NOT NULL DEFAULT '',
    image_sha256 TEXT NOT NULL DEFAULT '',
    original_filename TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    locale TEXT NOT NULL DEFAULT 'en',
    consent_ack INTEGER NOT NULL DEFAULT 0,
    consent_ack_at TEXT,
    disclaimer_version TEXT NOT NULL DEFAULT '',
    result_json TEXT NOT NULL DEFAULT '{}',
    review_note TEXT NOT NULL DEFAULT '',
    reviewed_by TEXT,
    reviewed_at TEXT,
    created_by TEXT NOT NULL DEFAULT '',
    created_role TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_nutrition_code_at ON nutrition_analyses(code, created_at);
CREATE INDEX IF NOT EXISTS idx_nutrition_status_at ON nutrition_analyses(status, created_at);

-- ── Bedside toolkit & clinical learning (additive, staff-only) ──────────────
CREATE TABLE IF NOT EXISTS clinical_toolkit_usage (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL,
    tool_code TEXT NOT NULL,
    result_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_toolkit_usage_user ON clinical_toolkit_usage(username, created_at);

CREATE TABLE IF NOT EXISTS clinical_learning_answers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL,
    case_id TEXT NOT NULL,
    answer_date TEXT NOT NULL,
    selected_index INTEGER NOT NULL,
    correct INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    UNIQUE (username, case_id)
);
CREATE INDEX IF NOT EXISTS idx_learning_answers_date ON clinical_learning_answers(answer_date);

CREATE TABLE IF NOT EXISTS clinical_learning_progress (
    username TEXT PRIMARY KEY,
    current_streak INTEGER NOT NULL DEFAULT 0,
    longest_streak INTEGER NOT NULL DEFAULT 0,
    total_correct INTEGER NOT NULL DEFAULT 0,
    total_answered INTEGER NOT NULL DEFAULT 0,
    last_answered_date TEXT,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS clinical_ecg_attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL,
    rhythm_code TEXT NOT NULL,
    selected_code TEXT NOT NULL,
    correct INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ecg_attempts_user ON clinical_ecg_attempts(username, created_at);

CREATE TABLE IF NOT EXISTS hl7_inbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    message_control_id TEXT NOT NULL,
    message_type TEXT NOT NULL,
    sending_app TEXT NOT NULL,
    code TEXT,
    status TEXT NOT NULL,
    summary TEXT NOT NULL,
    raw_enc BLOB NOT NULL,
    received_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL,
    actor TEXT NOT NULL,
    role TEXT NOT NULL,
    action TEXT NOT NULL,
    resource_type TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    region_code TEXT NOT NULL,
    detail_json TEXT NOT NULL,
    prev_hash TEXT NOT NULL,
    entry_hash TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_audit_at ON audit_log(at);

CREATE TABLE IF NOT EXISTS subscriptions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sub_uid TEXT NOT NULL UNIQUE,
    plan_code TEXT NOT NULL,
    billing_cycle TEXT NOT NULL DEFAULT 'monthly',
    currency TEXT NOT NULL DEFAULT 'USD',
    monthly_amount REAL NOT NULL DEFAULT 0,
    addons_json TEXT NOT NULL DEFAULT '[]',
    region_code TEXT NOT NULL DEFAULT 'SG',
    status TEXT NOT NULL DEFAULT 'active',
    active INTEGER NOT NULL DEFAULT 1,
    started_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS invoices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_uid TEXT NOT NULL UNIQUE,
    sub_uid TEXT NOT NULL,
    plan_code TEXT NOT NULL,
    billing_cycle TEXT NOT NULL,
    currency TEXT NOT NULL,
    amount REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'issued_po',
    line_items_json TEXT NOT NULL DEFAULT '[]',
    issued_by TEXT NOT NULL,
    issued_at TEXT NOT NULL,
    paid_at TEXT
);

CREATE TABLE IF NOT EXISTS payment_events (
    event_id TEXT PRIMARY KEY,
    provider TEXT NOT NULL,
    invoice_uid TEXT NOT NULL,
    status TEXT NOT NULL,
    amount REAL NOT NULL,
    currency TEXT NOT NULL,
    received_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS consumer_orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_uid TEXT NOT NULL UNIQUE,
    invoice_uid TEXT NOT NULL UNIQUE,
    buyer_name TEXT NOT NULL,
    buyer_email TEXT NOT NULL,
    audience TEXT NOT NULL DEFAULT 'consumer',
    plan_code TEXT NOT NULL,
    billing_cycle TEXT NOT NULL,
    region_code TEXT NOT NULL,
    currency TEXT NOT NULL,
    subtotal REAL NOT NULL,
    tax_amount REAL NOT NULL DEFAULT 0,
    total_amount REAL NOT NULL,
    payment_method TEXT NOT NULL,
    provider_mode TEXT NOT NULL DEFAULT 'sandbox',
    provider_session_id TEXT NOT NULL DEFAULT '',
    checkout_url TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending_payment',
    license_key TEXT NOT NULL DEFAULT '',
    participant_code TEXT NOT NULL DEFAULT '',
    device_sync_token TEXT NOT NULL DEFAULT '',
    order_access_token TEXT NOT NULL DEFAULT '',
    accepted_terms_at TEXT NOT NULL,
    created_at TEXT NOT NULL,
    paid_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_consumer_orders_email ON consumer_orders(buyer_email);

CREATE TABLE IF NOT EXISTS sales_leads (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lead_uid TEXT NOT NULL UNIQUE,
    organization TEXT NOT NULL,
    contact_name TEXT NOT NULL,
    contact_email TEXT NOT NULL,
    contact_phone TEXT NOT NULL DEFAULT '',
    country TEXT NOT NULL DEFAULT '',
    role_title TEXT NOT NULL DEFAULT '',
    bed_count INTEGER,
    current_system TEXT NOT NULL DEFAULT '',
    timeline TEXT NOT NULL DEFAULT '',
    interests_json TEXT NOT NULL DEFAULT '[]',
    message TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'web',
    status TEXT NOT NULL DEFAULT 'new',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sales_leads_status ON sales_leads(status, created_at);
CREATE INDEX IF NOT EXISTS idx_sales_leads_email ON sales_leads(contact_email);

CREATE TABLE IF NOT EXISTS patient_caregivers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    caregiver_uid TEXT NOT NULL UNIQUE,
    code TEXT NOT NULL REFERENCES patients(code) ON DELETE CASCADE,
    caregiver_name TEXT NOT NULL,
    relationship TEXT NOT NULL DEFAULT 'Family',
    consent_scopes_json TEXT NOT NULL DEFAULT '[]',
    token_digest TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL DEFAULT 'active',
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT,
    revoked_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_caregivers_code ON patient_caregivers(code, status);

CREATE TABLE IF NOT EXISTS patient_credits (
    code TEXT PRIMARY KEY REFERENCES patients(code) ON DELETE CASCADE,
    teleconsult_credits INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS consumer_portal_provisions (
    order_uid TEXT PRIMARY KEY,
    code TEXT NOT NULL,
    portal_token_uid TEXT NOT NULL,
    portal_access_code TEXT NOT NULL,
    portal_pin TEXT NOT NULL,
    teleconsult_credits INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

-- ── ABDM / ABHA HIP adapter (additive, reference implementation) ─────────────
CREATE TABLE IF NOT EXISTS abdm_patient_links (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL REFERENCES patients(code) ON DELETE CASCADE,
    abha_address_hash TEXT NOT NULL UNIQUE,
    abha_address_enc BLOB NOT NULL,
    abha_address_masked TEXT NOT NULL,
    abha_number_enc BLOB,
    abha_number_last4 TEXT,
    link_status TEXT NOT NULL DEFAULT 'linked',
    consent_id INTEGER,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_abdm_links_code ON abdm_patient_links(code);

CREATE TABLE IF NOT EXISTS abdm_care_contexts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    care_context_id TEXT NOT NULL UNIQUE,
    code TEXT NOT NULL REFERENCES patients(code) ON DELETE CASCADE,
    reference TEXT NOT NULL,
    display TEXT NOT NULL,
    cc_type TEXT NOT NULL DEFAULT 'OPConsultation',
    hi_types_json TEXT NOT NULL DEFAULT '[]',
    occurred_at TEXT,
    linked INTEGER NOT NULL DEFAULT 0,
    linked_at TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_abdm_cc_code ON abdm_care_contexts(code);

CREATE TABLE IF NOT EXISTS abdm_consents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    consent_id TEXT NOT NULL UNIQUE,
    code TEXT NOT NULL REFERENCES patients(code) ON DELETE CASCADE,
    status TEXT NOT NULL DEFAULT 'GRANTED',
    purpose_code TEXT NOT NULL DEFAULT 'CAREMGT',
    purpose_text TEXT NOT NULL DEFAULT 'Care Management',
    hi_types_json TEXT NOT NULL DEFAULT '[]',
    date_from TEXT,
    date_to TEXT,
    expiry_at TEXT,
    access_mode TEXT NOT NULL DEFAULT 'VIEW',
    consent_manager TEXT NOT NULL DEFAULT 'ABDM-HIE-CM',
    signature TEXT NOT NULL DEFAULT '',
    signature_status TEXT NOT NULL DEFAULT 'unverified',
    granted_at TEXT NOT NULL,
    revoked_at TEXT,
    raw_enc BLOB
);
CREATE INDEX IF NOT EXISTS idx_abdm_consents_code ON abdm_consents(code);

CREATE TABLE IF NOT EXISTS abdm_transactions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    transaction_id TEXT NOT NULL UNIQUE,
    request_id TEXT NOT NULL DEFAULT '',
    action TEXT NOT NULL,
    direction TEXT NOT NULL DEFAULT 'inbound',
    status TEXT NOT NULL DEFAULT 'received',
    consent_id TEXT,
    code TEXT,
    summary TEXT NOT NULL DEFAULT '',
    payload_enc BLOB,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_abdm_tx_created ON abdm_transactions(created_at);

CREATE TABLE IF NOT EXISTS abdm_data_transfers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    transfer_id TEXT NOT NULL UNIQUE,
    transaction_id TEXT NOT NULL,
    consent_id TEXT NOT NULL,
    code TEXT NOT NULL REFERENCES patients(code) ON DELETE CASCADE,
    care_context_id TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'prepared',
    checksum TEXT NOT NULL,
    resource_count INTEGER NOT NULL DEFAULT 0,
    sender_public_key TEXT NOT NULL DEFAULT '',
    sender_nonce TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    pushed_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_abdm_transfer_tx ON abdm_data_transfers(transaction_id);

CREATE TABLE IF NOT EXISTS abdm_outbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    message_id TEXT NOT NULL UNIQUE,
    transaction_id TEXT NOT NULL DEFAULT '',
    endpoint TEXT NOT NULL,
    action TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued',
    attempts INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    sent_at TEXT,
    last_error TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_abdm_outbox_status ON abdm_outbox(status, created_at);

-- Drug reference (imported datasets: WHO EML, DrugBank subsets, MedIndia mappings, etc.)
CREATE TABLE IF NOT EXISTS drug_import_batches (
    batch_id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    source_version TEXT NOT NULL DEFAULT '',
    license_note TEXT NOT NULL DEFAULT '',
    file_name TEXT NOT NULL DEFAULT '',
    file_sha256 TEXT NOT NULL DEFAULT '',
    row_count INTEGER NOT NULL DEFAULT 0,
    inserted_count INTEGER NOT NULL DEFAULT 0,
    skipped_count INTEGER NOT NULL DEFAULT 0,
    error_count INTEGER NOT NULL DEFAULT 0,
    imported_by TEXT NOT NULL DEFAULT 'system',
    imported_at TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS drug_master (
    drug_id TEXT PRIMARY KEY,
    canonical_name TEXT NOT NULL,
    drug_type TEXT NOT NULL DEFAULT 'reference',
    status TEXT NOT NULL DEFAULT 'active',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS drug_identifiers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    drug_id TEXT NOT NULL,
    system TEXT NOT NULL,
    value TEXT NOT NULL,
    is_primary INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY(drug_id) REFERENCES drug_master(drug_id)
);

CREATE TABLE IF NOT EXISTS drug_names (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    drug_id TEXT NOT NULL,
    name TEXT NOT NULL,
    name_type TEXT NOT NULL DEFAULT 'synonym',
    language TEXT NOT NULL DEFAULT 'en',
    country TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT '',
    FOREIGN KEY(drug_id) REFERENCES drug_master(drug_id)
);

CREATE TABLE IF NOT EXISTS drug_formulary_flags (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    drug_id TEXT NOT NULL,
    list_name TEXT NOT NULL,
    list_version TEXT NOT NULL DEFAULT '',
    formulation_note TEXT NOT NULL DEFAULT '',
    section TEXT NOT NULL DEFAULT '',
    source_url TEXT NOT NULL DEFAULT '',
    batch_id TEXT,
    imported_at TEXT NOT NULL,
    FOREIGN KEY(drug_id) REFERENCES drug_master(drug_id),
    FOREIGN KEY(batch_id) REFERENCES drug_import_batches(batch_id)
);

CREATE TABLE IF NOT EXISTS drug_external_refs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    drug_id TEXT NOT NULL,
    source TEXT NOT NULL,
    source_id_or_url TEXT NOT NULL DEFAULT '',
    license_note TEXT NOT NULL DEFAULT '',
    fetched_at TEXT NOT NULL,
    raw_hash TEXT NOT NULL DEFAULT '',
    batch_id TEXT,
    FOREIGN KEY(drug_id) REFERENCES drug_master(drug_id),
    FOREIGN KEY(batch_id) REFERENCES drug_import_batches(batch_id)
);

CREATE INDEX IF NOT EXISTS idx_drug_names_name ON drug_names(name);
CREATE INDEX IF NOT EXISTS idx_drug_names_drug ON drug_names(drug_id);
CREATE INDEX IF NOT EXISTS idx_drug_identifiers_value ON drug_identifiers(system, value);
CREATE INDEX IF NOT EXISTS idx_drug_formulary_list ON drug_formulary_flags(list_name, list_version);

-- Medical test / procedure reference catalog (provenance-tracked). Reference only.
CREATE TABLE IF NOT EXISTS reference_catalog_sources (
  source_id TEXT PRIMARY KEY,
  source_name TEXT NOT NULL,
  source_url TEXT NOT NULL,
  source_type TEXT NOT NULL DEFAULT 'reference', -- lab_tests|procedures|catalog|index
  description TEXT NOT NULL DEFAULT '',
  coverage_notes TEXT NOT NULL DEFAULT '',
  license_note TEXT NOT NULL DEFAULT '',
  access_note TEXT NOT NULL DEFAULT 'Link/reference metadata only; do not bulk-copy without rights.',
  metadata_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS reference_catalog_items (
  item_id TEXT PRIMARY KEY,
  source_id TEXT NOT NULL,
  item_type TEXT NOT NULL DEFAULT 'test', -- test|procedure|panel|specimen|category
  name TEXT NOT NULL,
  code_system TEXT NOT NULL DEFAULT '',
  code_value TEXT NOT NULL DEFAULT '',
  specimen_type TEXT NOT NULL DEFAULT '',
  category TEXT NOT NULL DEFAULT '',
  clinical_branch TEXT NOT NULL DEFAULT '',
  description TEXT NOT NULL DEFAULT '',
  source_url TEXT NOT NULL DEFAULT '',
  metadata_json TEXT NOT NULL DEFAULT '{}',
  imported_at TEXT NOT NULL,
  batch_id TEXT NOT NULL DEFAULT '',
  FOREIGN KEY (source_id) REFERENCES reference_catalog_sources(source_id)
);

CREATE INDEX IF NOT EXISTS idx_reference_items_source ON reference_catalog_items(source_id);
CREATE INDEX IF NOT EXISTS idx_reference_items_name ON reference_catalog_items(name);
CREATE INDEX IF NOT EXISTS idx_reference_items_code ON reference_catalog_items(code_system, code_value);

-- Stakeholder / medical representative hub (compliance-first)
CREATE TABLE IF NOT EXISTS stakeholder_profiles (
  profile_id TEXT PRIMARY KEY,
  kind TEXT NOT NULL, -- pharma_company|medical_representative|clinician|pharmacist|coordinator|admin|caregiver|other
  name TEXT NOT NULL,
  organization TEXT NOT NULL DEFAULT '',
  contact_email TEXT NOT NULL DEFAULT '',
  territory TEXT NOT NULL DEFAULT '',
  linked_username TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'active',
  notes TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  created_by TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS mr_engagements (
  engagement_id TEXT PRIMARY KEY,
  mr_profile_id TEXT NOT NULL DEFAULT '',
  company_name TEXT NOT NULL DEFAULT '',
  clinician_username TEXT NOT NULL DEFAULT '',
  requested_by TEXT NOT NULL,
  purpose TEXT NOT NULL, -- education|formulary_info|sample_logistics|adverse_event_info|product_query|training
  subject TEXT NOT NULL DEFAULT '',
  details TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'requested', -- requested|scheduled|completed|cancelled|declined
  scheduled_at TEXT NOT NULL DEFAULT '',
  outcome_notes TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS conflict_disclosures (
  disclosure_id TEXT PRIMARY KEY,
  username TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT '',
  company_name TEXT NOT NULL DEFAULT '',
  relationship_type TEXT NOT NULL, -- none|speaker_fee|advisory|research_grant|travel|meals|equity|employment|other
  description TEXT NOT NULL DEFAULT '',
  amount_range TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'active', -- active|expired|withdrawn
  disclosed_at TEXT NOT NULL,
  expires_at TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS incentive_programs (
  program_id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  stakeholder_kind TEXT NOT NULL DEFAULT 'all',
  metric TEXT NOT NULL, -- training_completed|education_session|query_resolved|portal_adoption|documentation_quality|adherence_followup|safety_report
  reward_description TEXT NOT NULL DEFAULT '',
  compliance_note TEXT NOT NULL DEFAULT 'No per-prescription or per-recommendation incentives. Disclosure required.',
  active INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL,
  created_by TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS incentive_events (
  event_id TEXT PRIMARY KEY,
  program_id TEXT NOT NULL DEFAULT '',
  username TEXT NOT NULL,
  stakeholder_kind TEXT NOT NULL DEFAULT '',
  metric TEXT NOT NULL,
  points INTEGER NOT NULL DEFAULT 0,
  note TEXT NOT NULL DEFAULT '',
  evidence_ref TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  created_by TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_stakeholder_profiles_kind ON stakeholder_profiles(kind, status);
CREATE INDEX IF NOT EXISTS idx_mr_engagements_status ON mr_engagements(status, created_at);
CREATE INDEX IF NOT EXISTS idx_conflict_disclosures_user ON conflict_disclosures(username, status);
CREATE INDEX IF NOT EXISTS idx_incentive_events_user ON incentive_events(username, created_at);
CREATE UNIQUE INDEX IF NOT EXISTS ux_drug_identifiers ON drug_identifiers(drug_id, system, value);
CREATE UNIQUE INDEX IF NOT EXISTS ux_drug_names ON drug_names(drug_id, name, name_type, source, country);

CREATE TABLE IF NOT EXISTS schema_migrations (
    version TEXT PRIMARY KEY,
    description TEXT NOT NULL,
    applied_at TEXT NOT NULL
);
"""


def _ensure_column(conn: sqlite3.Connection, table: str, column: str, ddl: str) -> None:
    cols = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if column not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {ddl}")


def _m_0001_initial_schema(_conn: sqlite3.Connection) -> None:
    # Baseline tables created by SCHEMA_SQL.
    return None


def _m_0002_med_orders_drug_ref(conn: sqlite3.Connection) -> None:
    _ensure_column(conn, "med_orders", "drug_id", "drug_id TEXT")
    _ensure_column(conn, "med_orders", "drug_system", "drug_system TEXT NOT NULL DEFAULT ''")
    _ensure_column(conn, "med_orders", "drug_code", "drug_code TEXT NOT NULL DEFAULT ''")


def _m_0003_caregiver_consent_scopes(conn: sqlite3.Connection) -> None:
    _ensure_column(conn, "patient_caregivers", "consent_scopes_json", "TEXT NOT NULL DEFAULT '[]'")
    _ensure_column(conn, "patient_caregivers", "updated_at", "TEXT")


def _m_0004_med_orders_draft_signoff(conn: sqlite3.Connection) -> None:
    _ensure_column(conn, "med_orders", "drafted_by", "drafted_by TEXT NOT NULL DEFAULT ''")
    _ensure_column(conn, "med_orders", "drafted_at", "drafted_at TEXT")
    _ensure_column(conn, "med_orders", "signed_by", "signed_by TEXT NOT NULL DEFAULT ''")
    _ensure_column(conn, "med_orders", "signed_at", "signed_at TEXT")
    _ensure_column(conn, "med_orders", "signoff_note", "signoff_note TEXT NOT NULL DEFAULT ''")


def _m_0005_patient_requests_booking_confirm(conn: sqlite3.Connection) -> None:
    _ensure_column(conn, "patient_requests", "suggested_for", "suggested_for TEXT NOT NULL DEFAULT ''")
    _ensure_column(conn, "patient_requests", "suggested_window", "suggested_window TEXT NOT NULL DEFAULT ''")
    _ensure_column(conn, "patient_requests", "confirmed_by_role", "confirmed_by_role TEXT NOT NULL DEFAULT ''")
    _ensure_column(conn, "patient_requests", "confirmed_at", "confirmed_at TEXT")
    _ensure_column(conn, "patient_requests", "followup_uid", "followup_uid TEXT NOT NULL DEFAULT ''")


def _m_0006_governance_oversight_evidence(conn: sqlite3.Connection) -> None:
    _ensure_column(conn, "agent_proposals", "review_rationale", "review_rationale TEXT NOT NULL DEFAULT ''")
    _ensure_column(conn, "agent_proposals", "review_basis", "review_basis TEXT NOT NULL DEFAULT ''")
    _ensure_column(conn, "agent_proposals", "reviewer_name", "reviewer_name TEXT NOT NULL DEFAULT ''")
    _ensure_column(conn, "agent_proposals", "reviewer_qualification", "reviewer_qualification TEXT NOT NULL DEFAULT ''")
    _ensure_column(conn, "agent_proposals", "override_reason", "override_reason TEXT NOT NULL DEFAULT ''")


def _m_0007_enterprise_identity_iga(conn: sqlite3.Connection) -> None:
    _ensure_column(conn, "users", "identity_provider", "identity_provider TEXT NOT NULL DEFAULT 'local'")
    _ensure_column(conn, "users", "external_id_hash", "external_id_hash TEXT NOT NULL DEFAULT ''")
    _ensure_column(conn, "users", "idp_groups_json", "idp_groups_json TEXT NOT NULL DEFAULT '[]'")
    _ensure_column(conn, "users", "token_version", "token_version INTEGER NOT NULL DEFAULT 1")
    _ensure_column(conn, "users", "idp_deprovisioned_at", "idp_deprovisioned_at TEXT")
    conn.execute(
        """CREATE UNIQUE INDEX IF NOT EXISTS ux_users_idp_external
           ON users(identity_provider, external_id_hash) WHERE external_id_hash != ''"""
    )


def _m_0008_multi_site_tenancy(conn: sqlite3.Connection) -> None:
    _ensure_column(conn, "patients", "site_code", "site_code TEXT NOT NULL DEFAULT ''")
    _ensure_column(conn, "service_identities", "site_codes_json", "site_codes_json TEXT NOT NULL DEFAULT '[]'")


def _m_0009_hot_query_indexes(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE INDEX IF NOT EXISTS idx_obs_loinc_code_at ON observations(loinc_code, code, observed_at DESC);
        CREATE INDEX IF NOT EXISTS idx_proposals_decision_code ON agent_proposals(decision, code);
        CREATE INDEX IF NOT EXISTS idx_review_tasks_status_prio ON review_tasks(status, priority, sla_due_at);
        CREATE INDEX IF NOT EXISTS idx_patients_site_ward ON patients(site_code, ward_or_clinic, risk_tier);
        CREATE INDEX IF NOT EXISTS idx_med_discrepancies_status ON med_discrepancies(status, code);
        CREATE INDEX IF NOT EXISTS idx_day_records_completeness ON day_records(completeness, code);
        """
    )


def _m_0010_pilot_baseline_snapshots(conn: sqlite3.Connection) -> None:
    """G-12: PHI-free, hash-digested baseline/endline pilot KPI snapshots."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS pilot_snapshots (
            snapshot_uid TEXT PRIMARY KEY,
            label TEXT NOT NULL,
            phase TEXT NOT NULL, -- baseline|endline|checkpoint
            scope TEXT NOT NULL DEFAULT 'appliance_wide',
            kpis_json TEXT NOT NULL,
            kpi_digest TEXT NOT NULL,
            note TEXT NOT NULL DEFAULT '',
            recorded_by TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_pilot_snapshots_phase ON pilot_snapshots(phase, created_at);
        """
    )


def _m_0011_continuity_outages(conn: sqlite3.Connection) -> None:
    """N-08: operator-declared outages and PHI-free paper-fallback markers."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS continuity_outages (
            outage_uid TEXT PRIMARY KEY,
            status TEXT NOT NULL DEFAULT 'active', -- active|resolved
            reason TEXT NOT NULL,
            site_code TEXT NOT NULL DEFAULT '',
            declared_by TEXT NOT NULL,
            started_at TEXT NOT NULL,
            resolved_at TEXT,
            resolved_by TEXT,
            resolution_note TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_continuity_outages_status ON continuity_outages(status, started_at);
        CREATE TABLE IF NOT EXISTS continuity_paper_markers (
            marker_uid TEXT PRIMARY KEY,
            outage_uid TEXT NOT NULL REFERENCES continuity_outages(outage_uid),
            category TEXT NOT NULL,
            site_code TEXT NOT NULL DEFAULT '',
            count INTEGER NOT NULL DEFAULT 1,
            note TEXT NOT NULL DEFAULT '',
            recorded_by TEXT NOT NULL,
            created_at TEXT NOT NULL,
            reconciliation_status TEXT NOT NULL DEFAULT 'pending',
            reconciled_by TEXT,
            reconciliation_note TEXT,
            reconciled_at TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_continuity_markers_outage ON continuity_paper_markers(outage_uid, reconciliation_status);
        """
    )


def _m_0012_legacy_import_batches(conn: sqlite3.Connection) -> None:
    """G-09: versioned, PHI-free audit ledger for legacy-EMR CSV backfills."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS legacy_import_batches (
            batch_uid TEXT PRIMARY KEY,
            mapping_version TEXT NOT NULL,
            source_label TEXT NOT NULL DEFAULT '',
            source_sha256 TEXT NOT NULL,
            phase TEXT NOT NULL,
            row_count INTEGER NOT NULL DEFAULT 0,
            inserted_patients INTEGER NOT NULL DEFAULT 0,
            inserted_observations INTEGER NOT NULL DEFAULT 0,
            skipped INTEGER NOT NULL DEFAULT 0,
            errors_json TEXT NOT NULL DEFAULT '[]',
            report_json TEXT NOT NULL DEFAULT '{}',
            operator TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_legacy_import_batches_version ON legacy_import_batches(mapping_version, created_at);
        """
    )


def _m_0013_tco_scenarios(conn: sqlite3.Connection) -> None:
    """G-13/G-22: PHI-free assumption-driven TCO/ROI scenario ledger."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS tco_scenarios (
            scenario_uid TEXT PRIMARY KEY,
            label TEXT NOT NULL,
            model_version TEXT NOT NULL,
            assumptions_json TEXT NOT NULL,
            summary_json TEXT NOT NULL,
            created_by TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_tco_scenarios_created ON tco_scenarios(created_at DESC);
        """
    )


def _m_0014_institutional_crm(conn: sqlite3.Connection) -> None:
    """G-22: business-contact-only institutional account hierarchy and programme stages."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS institutional_accounts (
            account_uid TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            account_type TEXT NOT NULL,
            parent_uid TEXT,
            country_code TEXT NOT NULL DEFAULT '',
            owner_team TEXT NOT NULL DEFAULT '',
            notes TEXT NOT NULL DEFAULT '',
            created_by TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (parent_uid) REFERENCES institutional_accounts(account_uid)
        );
        CREATE INDEX IF NOT EXISTS idx_institutional_accounts_parent ON institutional_accounts(parent_uid);
        CREATE INDEX IF NOT EXISTS idx_institutional_accounts_type ON institutional_accounts(account_type);

        CREATE TABLE IF NOT EXISTS institutional_programmes (
            programme_uid TEXT PRIMARY KEY,
            account_uid TEXT NOT NULL,
            name TEXT NOT NULL,
            stage TEXT NOT NULL,
            owner TEXT NOT NULL DEFAULT '',
            notes TEXT NOT NULL DEFAULT '',
            created_by TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (account_uid) REFERENCES institutional_accounts(account_uid)
        );
        CREATE INDEX IF NOT EXISTS idx_institutional_programmes_account ON institutional_programmes(account_uid, stage);

        CREATE TABLE IF NOT EXISTS institutional_lead_links (
            account_uid TEXT NOT NULL,
            lead_uid TEXT NOT NULL,
            linked_by TEXT NOT NULL,
            created_at TEXT NOT NULL,
            PRIMARY KEY (account_uid, lead_uid),
            FOREIGN KEY (account_uid) REFERENCES institutional_accounts(account_uid)
        );
        """
    )


def _m_0015_onboarding_training(conn: sqlite3.Connection) -> None:
    """G-14/G-23: manual onboarding sign-offs and PHI-free competency/training records."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS onboarding_step_confirmations (
            step_id TEXT PRIMARY KEY,
            confirmed_by TEXT NOT NULL,
            evidence_ref TEXT NOT NULL,
            note TEXT NOT NULL DEFAULT '',
            confirmed_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS training_records (
            record_uid TEXT PRIMARY KEY,
            certificate_uid TEXT NOT NULL UNIQUE,
            username TEXT NOT NULL,
            role TEXT NOT NULL,
            curriculum_code TEXT NOT NULL,
            score_pct REAL NOT NULL,
            competent INTEGER NOT NULL,
            evidence_ref TEXT NOT NULL,
            recorded_by TEXT NOT NULL,
            assessed_at TEXT NOT NULL,
            refresher_due_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_training_records_user ON training_records(username, assessed_at DESC);
        CREATE INDEX IF NOT EXISTS idx_training_records_due ON training_records(refresher_due_at);
        """
    )


def _m_0016_prescription_transcription(conn: sqlite3.Connection) -> None:
    """Manual prescription transcription workspace: local image + human verification only."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS prescription_review_records (
            record_uid TEXT PRIMARY KEY,
            code TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'intake_pending_transcription',
            image_path TEXT NOT NULL,
            image_sha256 TEXT NOT NULL,
            mime_type TEXT NOT NULL,
            original_filename TEXT NOT NULL DEFAULT '',
            authorisation_ack INTEGER NOT NULL DEFAULT 1,
            notes TEXT NOT NULL DEFAULT '',
            legibility TEXT NOT NULL DEFAULT '',
            transcription_json TEXT NOT NULL DEFAULT '{}',
            uncertainty_note TEXT NOT NULL DEFAULT '',
            transcribed_by TEXT,
            transcribed_at TEXT,
            verification_decision TEXT NOT NULL DEFAULT '',
            verification_note TEXT NOT NULL DEFAULT '',
            attestation INTEGER NOT NULL DEFAULT 0,
            verified_by TEXT,
            verified_at TEXT,
            order_created INTEGER NOT NULL DEFAULT 0,
            disclaimer_version TEXT NOT NULL,
            created_by TEXT NOT NULL,
            created_role TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_prescription_review_code
            ON prescription_review_records(code, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_prescription_review_status
            ON prescription_review_records(status, created_at DESC);
        """
    )


def _m_0017_counsel_review(conn: sqlite3.Connection) -> None:
    """G-21/G-26: named human legal counsel / DPO review records for buyer drafts."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS counsel_review_records (
            review_id TEXT PRIMARY KEY,
            scope TEXT NOT NULL,
            status TEXT NOT NULL,
            reviewer_name TEXT NOT NULL,
            reviewer_role TEXT NOT NULL,
            organization TEXT NOT NULL DEFAULT '',
            reviewed_at TEXT NOT NULL,
            scope_notes TEXT NOT NULL DEFAULT '',
            attestation INTEGER NOT NULL DEFAULT 1,
            created_by TEXT NOT NULL,
            created_role TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_counsel_review_scope
            ON counsel_review_records(scope, created_at DESC);
        """
    )


def _m_0018_contribution_attribution(conn: sqlite3.Connection) -> None:
    """G-24: named human attribution for authored rules/knowledge assets."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS contribution_attributions (
            attribution_uid TEXT PRIMARY KEY,
            asset_type TEXT NOT NULL,
            asset_id TEXT NOT NULL,
            contributor_name TEXT NOT NULL,
            contributor_role TEXT NOT NULL,
            contribution_kind TEXT NOT NULL,
            authored_at TEXT NOT NULL,
            statement TEXT NOT NULL DEFAULT '',
            attestation INTEGER NOT NULL DEFAULT 1,
            created_by TEXT NOT NULL,
            created_role TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_attribution_asset
            ON contribution_attributions(asset_type, asset_id, created_at DESC);
        """
    )


def _m_0019_incentive_approval_workflow(conn: sqlite3.Connection) -> None:
    """G-25: explicit human approval + segregated disbursement bookkeeping (no payouts)."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS incentive_approval_requests (
            request_uid TEXT PRIMARY KEY,
            event_id TEXT NOT NULL,
            program_id TEXT NOT NULL,
            username TEXT NOT NULL,
            points INTEGER NOT NULL DEFAULT 0,
            reward_description TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'pending_clinical_governance_review',
            compliance_note TEXT NOT NULL,
            requested_by TEXT NOT NULL,
            requested_at TEXT NOT NULL,
            reviewed_by TEXT,
            reviewed_role TEXT,
            review_decision TEXT NOT NULL DEFAULT '',
            review_note TEXT NOT NULL DEFAULT '',
            reviewed_at TEXT,
            disbursed_by TEXT,
            disbursed_at TEXT,
            disbursement_reference TEXT NOT NULL DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS idx_incentive_approval_status
            ON incentive_approval_requests(status, requested_at DESC);
        CREATE INDEX IF NOT EXISTS idx_incentive_approval_event
            ON incentive_approval_requests(event_id);
        """
    )


def _m_0020_federated_benchmark(conn: sqlite3.Connection) -> None:
    """N-07: local-only PHI-free aggregate benchmark submissions and combination."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS federated_benchmark_submissions (
            submission_uid TEXT PRIMARY KEY,
            site_code TEXT NOT NULL,
            period TEXT NOT NULL,
            metrics_sha256 TEXT NOT NULL,
            metrics_json TEXT NOT NULL,
            k_threshold INTEGER NOT NULL DEFAULT 5,
            submitted_by TEXT NOT NULL,
            submitted_role TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_federated_benchmark_site_period
            ON federated_benchmark_submissions(site_code, period, created_at DESC);
        """
    )


def _m_0021_governance_committee(conn: sqlite3.Connection) -> None:
    """G-01/G-02/G-03/G-05: human-run governance committee records (non-clinical)."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS governance_committees (
            committee_uid TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            purpose TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'active',
            created_by TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS governance_charters (
            charter_uid TEXT PRIMARY KEY,
            committee_uid TEXT NOT NULL,
            version INTEGER NOT NULL,
            charter_text TEXT NOT NULL,
            quorum_members INTEGER NOT NULL DEFAULT 3,
            independent_member_required INTEGER NOT NULL DEFAULT 1,
            status TEXT NOT NULL DEFAULT 'draft',
            ratified_by TEXT NOT NULL DEFAULT '',
            ratified_at TEXT NOT NULL DEFAULT '',
            ratification_basis TEXT NOT NULL DEFAULT '',
            attestation INTEGER NOT NULL DEFAULT 0,
            created_by TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE(committee_uid, version)
        );
        CREATE INDEX IF NOT EXISTS idx_gov_charter_committee
            ON governance_charters(committee_uid, version DESC);
        CREATE TABLE IF NOT EXISTS governance_members (
            member_uid TEXT PRIMARY KEY,
            committee_uid TEXT NOT NULL,
            username TEXT NOT NULL,
            member_role TEXT NOT NULL DEFAULT 'member',
            qualification TEXT NOT NULL DEFAULT '',
            is_independent INTEGER NOT NULL DEFAULT 0,
            independence_attested INTEGER NOT NULL DEFAULT 0,
            term_start TEXT NOT NULL DEFAULT '',
            term_end TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'active',
            appointed_by TEXT NOT NULL,
            attestation INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            ended_at TEXT NOT NULL DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS idx_gov_member_committee
            ON governance_members(committee_uid, status, username);
        CREATE TABLE IF NOT EXISTS governance_meetings (
            meeting_uid TEXT PRIMARY KEY,
            committee_uid TEXT NOT NULL,
            title TEXT NOT NULL,
            scheduled_at TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'scheduled',
            opened_by TEXT NOT NULL DEFAULT '',
            opened_at TEXT NOT NULL DEFAULT '',
            closed_by TEXT NOT NULL DEFAULT '',
            closed_at TEXT NOT NULL DEFAULT '',
            minutes_text TEXT NOT NULL DEFAULT '',
            minutes_status TEXT NOT NULL DEFAULT 'not_recorded',
            minutes_approved_by TEXT NOT NULL DEFAULT '',
            minutes_approved_at TEXT NOT NULL DEFAULT '',
            minutes_attestation INTEGER NOT NULL DEFAULT 0,
            created_by TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_gov_meeting_committee
            ON governance_meetings(committee_uid, status);
        CREATE TABLE IF NOT EXISTS governance_agenda_items (
            agenda_item_uid TEXT PRIMARY KEY,
            committee_uid TEXT NOT NULL,
            meeting_uid TEXT NOT NULL,
            item_number INTEGER NOT NULL DEFAULT 1,
            title TEXT NOT NULL,
            topic_kind TEXT NOT NULL DEFAULT 'other',
            proposal_uid TEXT NOT NULL DEFAULT '',
            intended_use_revision_uid TEXT NOT NULL DEFAULT '',
            summary TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'open',
            created_by TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_gov_agenda_meeting
            ON governance_agenda_items(meeting_uid, item_number);
        CREATE TABLE IF NOT EXISTS governance_positions (
            position_uid TEXT PRIMARY KEY,
            agenda_item_uid TEXT NOT NULL,
            username TEXT NOT NULL,
            position TEXT NOT NULL,
            statement TEXT NOT NULL,
            recorded_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_gov_position_item
            ON governance_positions(agenda_item_uid, username, recorded_at DESC);
        CREATE TABLE IF NOT EXISTS governance_agenda_coi_links (
            link_uid TEXT PRIMARY KEY,
            agenda_item_uid TEXT NOT NULL,
            subject_username TEXT NOT NULL,
            link_kind TEXT NOT NULL,
            disclosure_id TEXT NOT NULL DEFAULT '',
            engagement_id TEXT NOT NULL DEFAULT '',
            recusal_status TEXT NOT NULL DEFAULT 'under_review',
            decided_by TEXT NOT NULL DEFAULT '',
            decided_at TEXT NOT NULL DEFAULT '',
            rationale TEXT NOT NULL DEFAULT '',
            attestation INTEGER NOT NULL DEFAULT 1,
            created_by TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_gov_coi_item
            ON governance_agenda_coi_links(agenda_item_uid, recusal_status);
        CREATE TABLE IF NOT EXISTS governance_decisions (
            decision_uid TEXT PRIMARY KEY,
            agenda_item_uid TEXT NOT NULL,
            committee_uid TEXT NOT NULL,
            charter_uid TEXT NOT NULL,
            charter_version INTEGER NOT NULL,
            decision TEXT NOT NULL,
            rationale TEXT NOT NULL,
            basis TEXT NOT NULL,
            views_summary TEXT NOT NULL,
            minority_views TEXT NOT NULL DEFAULT '',
            decided_by TEXT NOT NULL,
            recorded_by TEXT NOT NULL,
            decided_at TEXT NOT NULL,
            quorum_present INTEGER NOT NULL,
            positions_considered INTEGER NOT NULL,
            support_count INTEGER NOT NULL DEFAULT 0,
            oppose_count INTEGER NOT NULL DEFAULT 0,
            abstain_count INTEGER NOT NULL DEFAULT 0,
            refusal_count INTEGER NOT NULL DEFAULT 0,
            coi_review_confirmed INTEGER NOT NULL DEFAULT 0,
            coi_review_note TEXT NOT NULL DEFAULT '',
            reconsideration_of TEXT NOT NULL DEFAULT '',
            reconsideration_request_uid TEXT NOT NULL DEFAULT '',
            superseded_by TEXT NOT NULL DEFAULT '',
            clinical_action_executed INTEGER NOT NULL DEFAULT 0,
            attestation INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_gov_decision_item
            ON governance_decisions(agenda_item_uid, created_at DESC);
        CREATE TABLE IF NOT EXISTS governance_independent_reviews (
            review_uid TEXT PRIMARY KEY,
            decision_uid TEXT NOT NULL,
            committee_uid TEXT NOT NULL,
            reviewer_username TEXT NOT NULL,
            reviewer_account_role TEXT NOT NULL DEFAULT '',
            member_role TEXT NOT NULL DEFAULT 'member',
            reviewer_qualification TEXT NOT NULL,
            review_date TEXT NOT NULL,
            cited_basis TEXT NOT NULL,
            review_rationale TEXT NOT NULL,
            review_outcome TEXT NOT NULL,
            override_rationale TEXT NOT NULL DEFAULT '',
            reviewer_conflict_review_required INTEGER NOT NULL DEFAULT 0,
            conflict_summary_json TEXT NOT NULL DEFAULT '{}',
            conflict_context_sha256 TEXT NOT NULL DEFAULT '',
            attestation INTEGER NOT NULL DEFAULT 0,
            recorded_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_gov_review_decision
            ON governance_independent_reviews(decision_uid, recorded_at DESC);
        CREATE TABLE IF NOT EXISTS governance_reconsideration_requests (
            request_uid TEXT PRIMARY KEY,
            decision_uid TEXT NOT NULL,
            agenda_item_uid TEXT NOT NULL,
            reason TEXT NOT NULL,
            new_evidence_basis TEXT NOT NULL,
            requested_by TEXT NOT NULL,
            requested_at TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            reviewed_by TEXT NOT NULL DEFAULT '',
            reviewed_at TEXT NOT NULL DEFAULT '',
            review_decision TEXT NOT NULL DEFAULT '',
            review_rationale TEXT NOT NULL DEFAULT '',
            consumed_by_decision_uid TEXT NOT NULL DEFAULT '',
            attestation INTEGER NOT NULL DEFAULT 0
        );
        CREATE INDEX IF NOT EXISTS idx_gov_recon_decision
            ON governance_reconsideration_requests(decision_uid, status);
        CREATE TABLE IF NOT EXISTS intended_use_revisions (
            revision_uid TEXT PRIMARY KEY,
            function_id TEXT NOT NULL,
            version_label TEXT NOT NULL,
            name TEXT NOT NULL,
            intended_use TEXT NOT NULL,
            not_intended_for TEXT NOT NULL,
            human_oversight TEXT NOT NULL,
            supersedes_version TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'draft',
            ratified_decision_uid TEXT NOT NULL DEFAULT '',
            ratified_by TEXT NOT NULL DEFAULT '',
            ratified_at TEXT NOT NULL DEFAULT '',
            attestation INTEGER NOT NULL DEFAULT 0,
            created_by TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_iu_revision_function
            ON intended_use_revisions(function_id, status);
        """
    )


def _m_0022_append_only_audit_triggers(_conn: sqlite3.Connection) -> None:
    """Enforce append-only audit_log at the SQLite layer (defense in depth)."""
    _conn.executescript(
        """
        CREATE TRIGGER IF NOT EXISTS trg_audit_log_no_update
        BEFORE UPDATE ON audit_log
        BEGIN
            SELECT RAISE(ABORT, 'audit_log is append-only');
        END;
        CREATE TRIGGER IF NOT EXISTS trg_audit_log_no_delete
        BEFORE DELETE ON audit_log
        BEGIN
            SELECT RAISE(ABORT, 'audit_log is append-only');
        END;
        """
    )


def _m_0023_consumer_order_access_token(conn: sqlite3.Connection) -> None:
    """Add a per-order capability token so public order reads/settlement are not guessable by ID."""
    cols = {str(r["name"]) for r in conn.execute("PRAGMA table_info(consumer_orders)").fetchall()}
    if "order_access_token" not in cols:
        conn.execute("ALTER TABLE consumer_orders ADD COLUMN order_access_token TEXT NOT NULL DEFAULT ''")


MIGRATIONS: list[tuple[str, str, object]] = [
    ("0001_initial_schema", "Baseline SQLite WAL tables and indexes", _m_0001_initial_schema),
    ("0002_med_orders_drug_ref", "Link medication orders to reference catalog", _m_0002_med_orders_drug_ref),
    ("0003_caregiver_consent_scopes", "Per-caregiver consent scopes JSON", _m_0003_caregiver_consent_scopes),
    ("0004_med_orders_draft_signoff", "Clinician draft and explicit sign-off tracking", _m_0004_med_orders_draft_signoff),
    ("0005_patient_requests_booking_confirm", "Explicit patient slot confirmation fields", _m_0005_patient_requests_booking_confirm),
    ("0006_governance_oversight_evidence", "Human-review rationale, basis, and override evidence", _m_0006_governance_oversight_evidence),
    ("0007_enterprise_identity_iga", "IdP provisioning hooks and token revocation version", _m_0007_enterprise_identity_iga),
    ("0008_multi_site_tenancy", "Org/chain/site row scoping columns", _m_0008_multi_site_tenancy),
    ("0009_hot_query_indexes", "Composite indexes for dashboard, EWS, and queue hot paths", _m_0009_hot_query_indexes),
    ("0010_pilot_baseline_snapshots", "PHI-free baseline/endline pilot KPI snapshots", _m_0010_pilot_baseline_snapshots),
    ("0011_continuity_outages", "Operator-declared outages and paper-fallback reconciliation markers", _m_0011_continuity_outages),
    ("0012_legacy_import_batches", "Versioned PHI-free legacy-EMR backfill batch ledger", _m_0012_legacy_import_batches),
    ("0013_tco_scenarios", "PHI-free assumption-driven TCO/ROI scenarios", _m_0013_tco_scenarios),
    ("0014_institutional_crm", "Business-contact-only institutional account hierarchy and programmes", _m_0014_institutional_crm),
    ("0015_onboarding_training", "Manual onboarding sign-offs and PHI-free competency/training records", _m_0015_onboarding_training),
    ("0016_prescription_transcription", "Manual human prescription transcription and independent verification (no OCR/orders)", _m_0016_prescription_transcription),
    ("0017_counsel_review", "Named human counsel/DPO review records for procurement/jurisdiction drafts", _m_0017_counsel_review),
    ("0018_contribution_attribution", "G-24 named human contribution-to-asset attribution", _m_0018_contribution_attribution),
    ("0019_incentive_approval_workflow", "G-25 human approval and segregated disbursement bookkeeping", _m_0019_incentive_approval_workflow),
    ("0020_federated_benchmark", "N-07 local-only PHI-free aggregate benchmark submissions", _m_0020_federated_benchmark),
    ("0021_governance_committee", "G-01/G-02/G-03/G-05 human governance committee records (non-clinical)", _m_0021_governance_committee),
    ("0022_append_only_audit_triggers", "SQLite triggers forbidding UPDATE/DELETE on append-only audit_log", _m_0022_append_only_audit_triggers),
    ("0023_consumer_order_access_token", "Per-order capability token for public storefront order endpoints", _m_0023_consumer_order_access_token),
]


def get_schema_status(conn: sqlite3.Connection) -> dict[str, object]:
    """Return applied schema migration versions and any pending migrations."""
    try:
        rows = conn.execute(
            "SELECT version, description, applied_at FROM schema_migrations ORDER BY version ASC"
        ).fetchall()
        applied = [dict(r) for r in rows]
    except sqlite3.OperationalError:
        applied = []
    applied_set = {item["version"] for item in applied}
    pending = [ver for ver, _, _ in MIGRATIONS if ver not in applied_set]
    return {
        "current_version": applied[-1]["version"] if applied else None,
        "applied_count": len(applied),
        "expected_count": len(MIGRATIONS),
        "pending_versions": pending,
        "applied": applied,
    }


def init_db(conn: sqlite3.Connection) -> None:
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(SCHEMA_SQL)
    applied = {
        r["version"]
        for r in conn.execute("SELECT version FROM schema_migrations").fetchall()
    }
    ts = now_iso()
    for version, description, fn in MIGRATIONS:
        if version not in applied:
            fn(conn)
            conn.execute(
                "INSERT OR IGNORE INTO schema_migrations (version, description, applied_at) VALUES (?, ?, ?)",
                (version, description, ts),
            )
    conn.commit()
    # Idempotent default hierarchy; imports are deferred to avoid module cycles.
    from .tenancy import ensure_default_tenancy

    ensure_default_tenancy(conn, "SG")
    conn.commit()
