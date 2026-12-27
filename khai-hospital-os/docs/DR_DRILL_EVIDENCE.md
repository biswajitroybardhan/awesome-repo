# G-20: RPO / RTO Targets & Recorded Restore Drill Evidence

> **Scope and honesty notice:** This is **in-product recovery-drill evidence** for an operator-run, single-site SQLite appliance. It is **not** high availability, replication, automatic failover, a tested production RTO commitment, or independent assurance/certification. The operator must set recovery objectives appropriate to their site and execute drills on a documented schedule (e.g. quarterly or per risk). No real target is assumed or invented by the software.

## What shipped

| Component | Purpose |
| --- | --- |
| `khai_hospital/dr_readiness.py` | Evaluates operator-declared RPO/RTO targets against the latest drill report; runs a staged restore drill (`run_restore_drill`) into an isolated DB target with `PRAGMA integrity_check`, SHA-256 hash-chain verification, SHA-256 backup fingerprint, and an appended `dr_restore_drill_completed` audit entry in the drill artifact. |
| `khai_hospital/cli.py` | `drill-restore` and `dr-readiness` CLI commands. |
| `khai_hospital/config.py`, `.env.example` | `KHAI_DR_RPO_MINUTES`, `KHAI_DR_RTO_MINUTES`, `KHAI_DR_DRILL_REPORT_PATH`. |
| `khai_hospital/sales.py` | `/api/admin/readiness` (admin-only) includes four DR checks (`dr_targets_configured`, `dr_restore_drill_recorded`, `dr_rpo_met`, `dr_rto_met`), `dr_readiness` summary, and the `ha_dr` entry in `evidence_gaps`. The gap becomes `evidenced` only when all four checks pass. |
| `tests/test_hospital_os.py` | `DrRestoreEvidenceTests` covers drill verification, source immutability, audit chain, invalid-input refusal, readiness transition, RBAC, and no secret leakage. |

## Operator procedure

1. Declare recovery objectives in the deployment environment (minutes; positive integers):

   ```bash
   export KHAI_DR_RPO_MINUTES=60
   export KHAI_DR_RTO_MINUTES=30
   export KHAI_DR_DRILL_REPORT_PATH=/secure/backups/dr_drill_report.json
   ```

   Before any drill, `/api/admin/readiness` honestly reports `ha_dr: not_yet_evidenced` and `python -m khai_hospital.cli dr-readiness` exits `2`.

2. Take a WAL-consistent backup from the live system (or from a staging copy of it):

   ```bash
   python -m khai_hospital.cli backup-db --output /secure/backups/khai-YYYYMMDD.db
   ```

3. Run the staged restore drill into a **separate** database file (never the live `KHAI_DB_PATH`):

   ```bash
   python -m khai_hospital.cli drill-restore \
     --source /secure/backups/khai-YYYYMMDD.db \
     --target /secure/drill/khai_drill.db \
     --report /secure/backups/dr_drill_report.json \
     --backup-created-at 2026-12-23T09:00:00Z
   ```

   - `--backup-created-at` is optional. When supplied, measured RPO uses the operator-provided timestamp from the backup scheduler log (`rpo_basis: operator_supplied_backup_created_at`); otherwise it falls back to the backup file's mtime (`rpo_basis: backup_file_mtime`). The basis is recorded in the report and the readiness detail so no approximation is presented as a measured scheduler log.
   - Measured restore time (`measured_rto_minutes`) is wall-clock minutes for the staged restore + verification step only; it is rounded to whole minutes and is **not** an end-to-end service-recovery measurement (which must include restart, smoke checks, and failover of dependent infrastructure).
   - The drill opens the backup read-only, refuses non-SQLite files and identical source/target paths, restores via a unique staging file, and atomically replaces the isolated target. The source backup is never modified.

4. Evaluate the evidence:

   ```bash
   python -m khai_hospital.cli dr-readiness
   ```

   Exit `0` means the recorded drill meets the configured targets; exit `2` means not yet evidenced. `/api/admin/readiness` (admin-only, `GET`) exposes the same checks plus `dr_readiness.targets` and `dr_readiness.latest_drill` (filenames, hashes, timestamps, measured values — no secrets and no PHI).

## Report contents (`khai_restore_drill_report_v1`)

`ok`, `kind`, `app_name`, `app_version`, `started_at`, `completed_at`, `source_backup_name`, `source_backup_sha256`, `target_db_name`, `integrity_check`, `audit_chain_valid`, `audit_chain_entries`, `table_count`, `measured_rto_minutes`, `measured_rpo_minutes`, `rpo_basis`, `rpo_target_minutes`, `rto_target_minutes`, `report_path`, and `limits`.

The report is operator-managed local evidence; keep it with the drill log/sign-off record. It contains no patient data.

## Remaining gaps (still not evidenced)

- Real HA / replication / automated failover, load-tested RTO, and PITR.
- End-to-end service recovery including TLS/reverse proxy, artifact storage, and dependent HIS/EMR/LIS/PACS interfaces.
- Independent VAPT / SOC 2 / ISO 27001 assurance and named operational owners for RPO/RTO and drill conduct (`S-05` in `docs/CAPABILITY_GAP_REGISTER.md`).

Buyer-facing truth remains `/api/admin/readiness` and `evidence_gaps`, not marketing copy.
