# G-09 — Versioned legacy-EMR mapping & backfill tool

**Owner:** Biswajit Roy Bardhan / KHAI
**Status:** operator-run CLI control (`khai_hospital/legacy_import.py`). Additive backfill of pseudonymous cohort codes and mapped numeric observations only; **not** certified EMR interoperability, terminology-server validation, or clinical validation.

## 1. Safety and privacy boundaries

- **Frozen mapping profile:** `legacy-emr-v1` only (no heuristic column guessing). Print with `python -m khai_hospital.cli legacy-map-preview`.
- **Minimum-necessary input:** CSV headers containing PHI-like tokens (`name`, `mrn`, `dob`, `birth`, `phone`, `email`, `address`, `nric`, `ic_no`, `aadhaar`, `passport`, `national_id`, `ssn`, `biometric`, `photo`, `diagnosis_text`, `clinical_note`) are rejected before parsing any row.
- **Dry-run by default:** `--execute` is required to write, and refuses if any row has a validation error, if `SHADOW_MODE=1`, or if an `N-08` continuity outage is active.
- **Additive, idempotent:** existing `patients` and `observations` are never overwritten; observation dedupe key is `(code, loinc_code, observed_at)` for `source='legacy_emr_backfill'`. Re-running the same file produces zero new rows.
- **Zero clinical actions:** no EWS assessment, agent sweep, proposal, order, booking, or review task is generated (`clinical_actions: 0`).
- **PHI-free reports and audit:** batch records (`legacy_import_batches`, migration `0012`) and `audit_log` entries contain only aggregate counts, error codes, mapping version, operator, and source-file SHA-256 — never participant codes or observation values.

## 2. `legacy-emr-v1` columns

| CSV column | Target | Rules |
|---|---|---|
| `participant_code` | `patients.code` | `^[A-Z0-9_-]{3,24}$`, uppercased |
| `observed_at` | `observations.observed_at` | `YYYY-MM-DD` or ISO-8601 UTC (`...Z`) |
| `loinc_code` | `observations.loinc_code` | `NNNNN-N`; display taken from `LOINC_MAP` where mapped |
| `value_num` | `observations.value_num` | finite numeric |
| `unit` | `observations.unit` | UCUM allowlist: `mm[Hg]`, `/min`, `mg/dL`, `kg`, `%`, `Cel`, `bpm` |
| `age_band` (optional) | `patients.age_band` | `0_9`, `10_19`, …, `60_69`, `70_plus`, `unknown` (default `40_49`) |
| `sex` (optional) | `patients.sex` | `male`, `female`, `other`, `unknown` (default `unknown`) |
| `ward_or_clinic` (optional) | `patients.ward_or_clinic` | non-PHI operational label, ≤120 chars |
| `region_code` (optional) | `patients.region_code` | default `SG` |

## 3. Operator procedure

```bash
python -m khai_hospital.cli legacy-map-preview
python -m khai_hospital.cli legacy-import --file legacy.csv --operator ops.alice --report dry_run.json
# review PHI-free dry-run counts and error codes
python -m khai_hospital.cli backup-db --output pre-backfill.db
python -m khai_hospital.cli legacy-import --file legacy.csv --operator ops.alice --execute --report applied.json
python -m khai_hospital.cli legacy-import-batches
```

In-app oversight: `GET /api/admin/legacy-import/mapping` and `GET /api/admin/legacy-import/batches` (admin only, PHI-free).

## 4. What remains external

- Site-specific legacy-EMR field dictionaries, consent verification for importing historical data, and named clinical/data-owner sign-off before `--execute`.
- Mapping of free-text diagnoses, medications, allergies, and imaging reports (deliberately excluded from v1).
- External LOINC/SNOMED/ICD terminology-server validation and certified HL7/FHIR profile conformance (`G-07/G-08/G-28`; `terminology_conformance` remains `not_yet_evidenced`).
