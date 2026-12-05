"""Global regional compliance, interoperability rail, and localization profiles.

Models the hospital automation requirements across China, Singapore, Australia,
India, the European Union, and the United States so one clinical core adapts
cleanly to local health-system rails without rewriting core workflows.
"""

from __future__ import annotations

from typing import Any

REGIONS: dict[str, dict[str, Any]] = {
    "CN": {
        "code": "CN",
        "name": "China",
        "native_name": "中国",
        "privacy_framework": "PIPL (Personal Information Protection Law) & Data Security Law",
        "data_residency": "Mainland China on-premise or sovereign VPC required",
        "health_rails": [
            "Hospital Information System (HIS) HL7 v2 ORU/ORM/ADT bridge",
            "National Health Commission Smart Hospital 84-Scenario Taxonomy",
            "Internet Hospital (互联网医院) remote follow-up & e-prescription channel",
            "ICD-10-CN + DICOMweb PACS/RIS middleware",
        ],
        "sa_md_authority": "NMPA (National Medical Products Administration)",
        "primary_languages": ["zh-CN", "en"],
        "identity_system": "Resident/Hospital MPI Hash (consent-gated)",
        "fhir_profile": "CN-Core / FHIR R4 Bridge",
        "closed_loop_focus": "Inpatient/outpatient barcode closed-loop medication, multi-agent MDT & imaging triage, internet-hospital chronic follow-up",
    },
    "SG": {
        "code": "SG",
        "name": "Singapore",
        "native_name": "Singapore",
        "privacy_framework": "PDPA (Personal Data Protection Act) & Healthcare Services Act (HCSA)",
        "data_residency": "Singapore region / hospital cluster VPC",
        "health_rails": [
            "NEHR-compatible FHIR R4 $everything summary export",
            "HSA SaMD human-oversight & clinical evaluation log",
            "Closed-loop pharmacy dispense & barcode handover verification",
            "DICOMweb radiology & digital pathology AI second-reader queue",
        ],
        "sa_md_authority": "HSA (Health Sciences Authority)",
        "primary_languages": ["en", "zh-SG", "ms", "ta"],
        "identity_system": "Cluster MRN Pseudonymous Token (NRIC never stored in plaintext)",
        "fhir_profile": "SG Core / FHIR R4",
        "closed_loop_focus": "Cross-cluster chronic-care visibility, radiology second-reader SLA, closed-loop medication reconciliation",
    },
    "AU": {
        "code": "AU",
        "name": "Australia",
        "native_name": "Australia",
        "privacy_framework": "Privacy Act 1988 (Australian Privacy Principles) & My Health Records Act",
        "data_residency": "Australian onshore hosting (Sydney/Melbourne)",
        "health_rails": [
            "AU Core FHIR R4 profile & My Health Record summary bundle",
            "eRx / National Prescription Delivery Service token reconciliation",
            "HL7 v2 brownfield bridge for state hospital PAS/EMR",
            "Telehealth rural/regional follow-up scheduling & escalation",
        ],
        "sa_md_authority": "TGA (Therapeutic Goods Administration)",
        "primary_languages": ["en-AU", "zh-CN", "ar", "hi"],
        "identity_system": "IHI Pseudonymous Adapter (consent-gated)",
        "fhir_profile": "AU Core FHIR R4",
        "closed_loop_focus": "Brownfield legacy hospital integration, electronic prescribing closed loop, rural/remote telehealth follow-up",
    },
    "IN": {
        "code": "IN",
        "name": "India",
        "native_name": "भारत",
        "privacy_framework": "DPDP Act 2023 (Consent Receipt & Erasure) + DISHA-aligned",
        "data_residency": "India onshore / district hospital server",
        "health_rails": [
            "ABDM / ABHA consent-gated pseudonymous identifier adapter",
            "Khai Tracker Android offline-first sync (khai-sync-v2)",
            "FHIR R4 NRCES-aligned Observation & Medication bundles",
            "Public-hospital coordinator triage & low-bandwidth follow-up",
        ],
        "sa_md_authority": "CDSCO (Medical Devices Rules 2017)",
        "primary_languages": ["en", "hi", "bn", "ta", "te"],
        "identity_system": "Participant Code + Consent-Gated ABHA Link",
        "fhir_profile": "NRCES / ABDM FHIR R4",
        "closed_loop_focus": "Offline-first patient capture, 1-page clinician brief, coordinator-led district chronic care",
    },
    "EU": {
        "code": "EU",
        "name": "European Union",
        "native_name": "European Union",
        "privacy_framework": "GDPR Art. 9 + EHDS + EU AI Act High-Risk Human Oversight Log",
        "data_residency": "EU/EEA sovereign data residency",
        "health_rails": [
            "European Health Data Space (EHDS) International Patient Summary (IPS)",
            "EU AI Act Art. 14 human-in-the-loop override & model-card audit",
            "SNOMED CT / LOINC / UCUM coded FHIR R4 export",
        ],
        "sa_md_authority": "EU MDR / Notified Body",
        "primary_languages": ["en", "fr", "de", "es", "pt"],
        "identity_system": "Hospital Pseudonym + Explicit GDPR Consent Receipt",
        "fhir_profile": "HL7 Europe / IPS FHIR R4",
        "closed_loop_focus": "Strict human-oversight auditability, portable IPS records, cross-border interoperability",
    },
    "US": {
        "code": "US",
        "name": "United States",
        "native_name": "United States",
        "privacy_framework": "HIPAA Privacy & Security Rules + 21st Century Cures Info Blocking",
        "data_residency": "US HIPAA-BAA compliant enclave",
        "health_rails": [
            "US Core / USCDI v3 FHIR R4 & SMART-ready resource shapes",
            "HL7 v2 ADT/ORU/ORM hospital interface engine bridge",
            "Immutable HIPAA access & disclosure hash-chained audit trail",
        ],
        "sa_md_authority": "FDA (CDRH / 21st Century Cures CDS boundaries)",
        "primary_languages": ["en", "es", "zh-CN"],
        "identity_system": "Enterprise MPI Token (HIPAA Minimum Necessary)",
        "fhir_profile": "US Core FHIR R4",
        "closed_loop_focus": "Non-device CDS transparency, closed-loop medication safety, HL7 v2 to FHIR modernization",
    },
}


def get_region(code: str) -> dict[str, Any]:
    return REGIONS.get((code or "SG").upper(), REGIONS["SG"])


def list_regions() -> list[dict[str, Any]]:
    return list(REGIONS.values())
