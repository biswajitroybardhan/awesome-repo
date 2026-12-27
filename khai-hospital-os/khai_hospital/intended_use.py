"""Intended-use register for KHAI Hospital OS (decision-support only).

This is a versioned, inspectable statement of what each function is for.
It is not a certification, regulatory clearance, or endorsement claim.
"""

from __future__ import annotations

from typing import Any

INTENDED_USE_VERSION = "2026-12-23.v1"

# Each entry is a human-reviewable intended-use statement. These describe the
# software boundary only; local clinical governance must review before use.
INTENDED_USE_REGISTER: list[dict[str, Any]] = [
    {
        "function_id": "triage_deterioration_alerts",
        "name": "Triage & deterioration decision support",
        "intended_use": "Surface rule-based vital/lab/NEWS2/sepsis screening prompts for clinician review.",
        "not_intended_for": "Autonomous diagnosis, prescribing, triage disposition, or emergency dispatch.",
        "human_oversight": "Clinician review required before any clinical action; proposals can be accepted/edited/rejected.",
        "inputs": ["Observations (vitals/labs)", "NEWS2 parameters", "configured rules"],
        "outputs": ["Prioritized review tasks", "Evidence-linked proposals"],
        "evidence": ["Audit log", "Proposal decision record", "Override-rate metric"],
    },
    {
        "function_id": "medication_safety_loop",
        "name": "Closed-loop medication coordination",
        "intended_use": "Track order/dispense/admin/verification checkpoints and flag discrepancies for pharmacist/clinician review.",
        "not_intended_for": "Autonomous prescribing, dispensing, refill approval, or medication administration.",
        "human_oversight": "Prescriber signs orders; pharmacist/clinician verifies discrepancies and administrations.",
        "inputs": ["Medication orders", "Dispense/admin records", "Schedule rules"],
        "outputs": ["Discrepancy tasks", "Adherence alerts", "Review proposals"],
        "evidence": ["Audit log", "Medication records", "Task resolution notes"],
    },
    {
        "function_id": "diagnostic_mdt_workflow",
        "name": "Diagnostic/MDT workflow coordination",
        "intended_use": "Organize imaging/lab study metadata, pre-read drafts, and MDT case packets for specialist sign-off.",
        "not_intended_for": "Autonomous image interpretation, diagnosis, or report finalization.",
        "human_oversight": "Radiologist/MDT specialist signs off before clinical use; AI/pre-read outputs are drafts only.",
        "inputs": ["Study metadata", "Structured findings fields", "Clinician-entered context"],
        "outputs": ["Draft study records", "MDT packets", "Review tasks"],
        "evidence": ["Sign-off record", "Audit log", "MDT decision notes"],
    },
    {
        "function_id": "patient_flow_capacity",
        "name": "Bed/capacity operational decision support",
        "intended_use": "Show bed/flow state and generate capacity escalation prompts for coordinator review.",
        "not_intended_for": "Autonomous admission/discharge/transfer decisions.",
        "human_oversight": "Coordinator/clinical staff confirm assignments, discharges, and escalations.",
        "inputs": ["Bed/ward status", "Patient placement records", "Operational rules"],
        "outputs": ["Board views", "Capacity tasks/proposals"],
        "evidence": ["Audit log", "Flow event history"],
    },
    {
        "function_id": "patient_engagement",
        "name": "Patient portal engagement (consent-scoped)",
        "intended_use": "Allow patients/caregivers to view scoped records and submit requests/check-ins for human review.",
        "not_intended_for": "Autonomous diagnosis, prescribing, refill dispensing, or appointment booking.",
        "human_oversight": "Staff review/confirm requests; appointment booking requires explicit patient confirmation of a staff-suggested slot.",
        "inputs": ["Consent scope", "Portal submissions", "Clinician-approved content"],
        "outputs": ["Review inbox items", "Patient-visible summaries"],
        "evidence": ["Audit log", "Consent records", "Request resolution notes"],
    },
]


def get_intended_use_register() -> dict[str, Any]:
    return {
        "version": INTENDED_USE_VERSION,
        "status": "draft_for_clinical_governance_review",
        "notice": (
            "Decision-support only. Functions require human review/sign-off. "
            "This register is not regulatory clearance, certification, or an endorsement claim."
        ),
        "functions": INTENDED_USE_REGISTER,
    }
