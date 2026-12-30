# Security Policy

KHAI Hospital OS is healthcare software. **Do not include patient data, PHI, secrets, or real credentials in vulnerability reports.** Use synthetic data only. Do not access, exfiltrate, or modify real records, and do not degrade availability of a live clinical system.

## Reporting a vulnerability (coordinated disclosure)

- **Preferred channel:** the monitored contact published at `/.well-known/security.txt` on a running deployment (also `/security.txt`), configured via `KHAI_SECURITY_CONTACT`.
- **If no monitored contact is configured yet:** open a private maintainer contact through the repository owner (Biswajit Roy Bardhan / KHAI) and include the word `SECURITY` in the subject. Do not file public issues for exploitable vulnerabilities.
- **What to include:** affected version/commit, deployment mode (on-prem/SaaS/hybrid), reproduction steps on a non-production instance, impact assessment, and any suggested fix. Please avoid attachments containing real patient data.
- **Scope / safety:** test only on systems you are authorised to test and on non-production data. No PHI/real patient data, no denial-of-service, no social engineering, no physical access, and no third-party systems.

## Operator handling / CRA readiness (baseline)

For deployments where KHAI is supplied as software/a product with digital elements, operators/maintainers should follow [`docs/SECURITY_VULNERABILITY_DISCLOSURE_AND_CRA_READINESS.md`](docs/SECURITY_VULNERABILITY_DISCLOSURE_AND_CRA_READINESS.md):

- acknowledge receipt and triage on a non-production instance;
- keep an evidence record with no PHI;
- for EU CRA Article 14 reportable cases, act on the applicable timeline (manufacturer role, contract-dependent): **early warning within 24 hours** of awareness (active exploitation / severe incident), **notification within 72 hours**, and a **final report** (AEV: within 14 days after a corrective/mitigating measure is available; severe incident: within 1 month after the 72-hour notification), via the CRA Single Reporting Platform / designated CSIRT as applicable;
- inform impacted users where appropriate and provide risk-mitigation/corrective measures (per Art. 14(8));
- publish a fix, mitigation, or rollback path; record affected versions and SBOM reference.

This is not a retrospective-reporting instruction for exploitation known before 11 Sep 2026, and it is not legal advice. Confirm CRA/NIS2/GDPR role and scope per deployment contract.

**No certification claim:** this policy is an operational baseline, not a declaration of CRA conformity, CE marking, NIS2 compliance, or third-party security assurance.

## Implemented in-product hardening

See [`docs/SECURITY_HARDENING.md`](docs/SECURITY_HARDENING.md) for the current control baseline (scrypt password hashing with legacy PBKDF2 upgrade, scope-bound staff JWTs, per-IP/per-account login throttling and failed-login audit, password-rotation session revocation, append-only audit triggers, bounded request size, production demo-seed refusal, and native signed payment webhooks). These are in-product controls, not independent assurance.

## Supported versions / patches

Support periods and security patch SLAs must be declared per deployment contract/release record. Before production, generate a release SBOM:

```bash
python -m khai_hospital.cli sbom --output dist/khai-hospital-os-sbom.cdx.json
```

Also retain backup/restore evidence (`python -m khai_hospital.cli backup-db` / `restore-db`) and the audit-chain verification.
