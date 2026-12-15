# Drug reference catalog & Stakeholders/MR hub

Status: implemented as **reference / decision-support** workflows. Nothing here prescribes, diagnoses, refills, or books a clinical act autonomously. The clinician/pharmacist retains final authority.

## 1. Drug reference (WHO EML / EMLvet)

- Tables: `drug_master`, `drug_reference_sources`, `drug_source_aliases` (see `khai_hospital/db.py`).
- Import a rights-cleared CSV:
  ```powershell
  python -m khai_hospital.cli import-who-eml --file .\who_eml.csv --version 2025_24th --list-name WHO_EML --drug-type human
  python -m khai_hospital.cli import-who-eml --file .\who_emlvet.csv --version 2024_vet --list-name WHO_EMLvet --drug-type veterinary
  ```
  Column names are configurable (`--section-col`, `--name-col`, `--formulation-col`).
- Signed medication orders may optionally carry `drug_id`, `drug_system`, and `drug_code`. Free-text `medication_name` remains the fallback; the Command Center shows a provenance badge or “Unlinked ref” when no linked reference was selected.
- Search/meta helpers: `drug_reference_meta(conn)`, `search_drugs(conn, q=...)`.
- **Licensing:** import only files you are permitted to distribute/process. DrugBank, Drugs.com, and MedIndia content is **not** bulk-copied or scraped; use licensed exports and record the license/source version in the provenance row.

## 2. Medical test / procedure / nutrition reference catalog

- Tables: `reference_catalog_sources`, `reference_catalog_items` (plus import batch/provenance records).
- Metadata/links are seeded for MedlinePlus, MSD Manual Consumer Version, Wikipedia “List of medical tests”, Lab Test Menu, and nutrition references (USDA FoodData Central, Nutrola, FitScale crosswalk; McCance & Widdowson / FSANZ NUTTAB / CNF cross-reference; 4/4/9 kcal per g convention; Feb 2026 protein-cost ranking metadata).
- Seed and search:
  ```powershell
  python -m khai_hospital.cli seed-reference-catalog
  ```
  API (staff JWT): `GET /api/reference/catalog/meta`, `GET /api/reference/catalog?q=...`, `POST /api/reference/catalog/seed` (admin, audited).
- File-based USDA import (provide your own rights-cleared download):
  ```powershell
  python -m khai_hospital.cli import-usda-fooddata --file .\fdc.json --version 2026-02 --max-rows 1000
  ```
  `import_usda_fooddata()` accepts JSON or CSV and writes a provenance batch (source version, license note, importer, counts). No website scraping is performed.
- CPT/ICD/LOINC codes and third-party descriptions are stored as metadata/links, not bulk-copied licensed content. Verify dataset terms before production use.

## 3. Stakeholders & MR hub (compliance-first)

- Tables: `stakeholder_profiles`, `mr_engagements`, `conflict_disclosures`, `incentive_programs`, `incentive_events`.
- APIs (staff JWT; RBAC in parentheses):
  - `GET /api/stakeholders/workspace` (any staff)
  - `POST /api/stakeholders/profiles` (admin/coordinator)
  - `POST /api/stakeholders/engagements` (admin/coordinator/clinician/pharmacist)
  - `POST /api/stakeholders/engagements/<id>/status` (same roles)
  - `POST /api/stakeholders/disclosures` (any staff; non-admin may only disclose for self)
  - `POST /api/stakeholders/incentives/events` (admin/coordinator)
- Every mutation is written to the hash-chained `audit_log` and is visible in the Command Center **Stakeholders & MR Hub** tab.
- MR engagements replace ad-hoc follow-ups: purpose, subject, details, company, status, scheduled time, and outcome notes are recorded in the portal.

### Non-negotiable incentive guardrails

- Approved metrics are an explicit allowlist: `education_session`, `query_resolved`, `training_completed`, `disclosure_submitted`, `safety_report`, `adherence_followup`.
- Program, metric, stakeholder kind and points are **server-derived** from the stored program. Client-supplied `metric`, `points`, or `stakeholder_kind` are ignored; unknown/inactive/non-approved programs return HTTP 400.
- **No per-prescription, per-recommendation, or prescribing-volume kickbacks.** No such field, metric, or program is seeded, and the UI states this explicitly.
- Conflict-of-interest disclosures and audit logging provide transparency; legal/compliance review in each jurisdiction remains the operator’s responsibility.

## 4. Quality gate

From `khai-hospital-os/`:

```powershell
python -m compileall -q khai_hospital tests
python -m unittest discover -s tests -v
```

The suite includes focused tests for the stakeholder hub (RBAC, disclosures, compliant rewards, audit entries) and the reference catalog/USDA importer, plus the Playwright E2E check (zero console errors, no HTTP ≥ 400).
