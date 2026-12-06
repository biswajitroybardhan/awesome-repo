# 90-Day Hospital Pilot Playbook & Clinical ROI Framework

Owner: **Biswajit Roy Bardhan / KHAI**

## 1. Scope of One Proving Pilot (Land & Expand)

Rather than attempting multi-country rollout on day one, launch **one** outpatient chronic-care clinic or post-discharge ward:
- **Cohort:** 50–200 cardiometabolic / post-discharge patients.
- **Named Site Owners:** 1 Physician Champion (`clinician`), 1 Care Coordinator (`coordinator`), 1 Dispensing Pharmacist (`pharmacist`), 1 IT/Integration Lead (`admin`).
- **Baseline:** Weeks 1–2 capture baseline missed-medication rate, follow-up no-show rate, and clinician chart-review minutes.

## 2. Success Metrics Measured Live via `GET /api/pilot/metrics`

| KPI | Target | Measured How |
| --- | --- | --- |
| Weekly Record Completeness | **≥ 70%** | `day_records` with food + medicine + reading |
| Median Time to Critical Review | **≤ 12 hours** | `review_tasks` `resolved_at - created_at` |
| Med Discrepancy Resolution Rate | **≥ 90%** | `med_discrepancies` resolved before next visit |
| Remote Follow-Ups Without Travel | **Tracked** | `followups` completed via `internet_hospital_video` |
| Clinician Override Rate | **< 35%** | `agent_proposals` rejected/edited vs total decided |

## 3. Illustrative Unit Economics (Clinic / Hospital Justification)

- **`CLINIC_PRO` (\$299/mo, up to 2,500 patients):** Costs ~\$0.12–\$1.50 per active patient/month while automating between-visit adherence checks, QR pharmacy handover reconciliation, and 1-page clinician briefs.
- **`HOSPITAL_ENTERPRISE` (\$1,490/mo + \$3,500 `HL7_PACS_ONBOARDING`):** Plugs into existing brownfield HL7 v2 (`ADT`/`ORU`/`ORM`) + Orthanc/DICOMweb PACS without ripping out the hospital's legacy HIS/EMR.
