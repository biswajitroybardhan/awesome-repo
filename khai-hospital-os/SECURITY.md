# Security Policy

KHAI Hospital OS is healthcare software. **Do not include patient data, PHI, secrets, or real credentials in vulnerability reports.** Use synthetic data only. Do not access, exfiltrate, or modify real records, and do not degrade availability of a live clinical system.

## Reporting a vulnerability (coordinated disclosure)

- **Preferred channel:** the monitored contact published in [`/.well-known/security.txt`](http://127.0.0.1:8080/.well-known/security.txt) on a running deployment (configured via `KHAI_SECURITY_CONTACT`).
- **If no monitored contact is configured yet:** open a private maintainer contact through the repository owner (Biswajit Roy Bardhan / KHAI) and include the word `SECURITY` in the subject. Do not file public issues for exploitable vulnerabilities.
- **What to include:** affected version/commit, deployment mode (on-prem/SaaS/hybrid), reproduction steps on a non-production instance, impact assessment, and any suggested fix. Please avoid attachments containing real patient data.

## Operator handling / CRA readiness (baseline)

For deployments where KHAI is supplied as software/a product with digital elements, operators/maintainers should follow [`docs/SECURITY_VULNERABILITY_DISCLOSURE_AND_CRA_READINESS.md`](docs/SECURITY_VULNERABILITY_DISCLOSURE_AND_CRA_READINESS.md):

- acknowledge receipt and triage on a non-production instance;
- keep an evidence record with no PHI;
- for EU CRA Article 14 reportable cases (actively exploited vulnerability / severe incident impacting product security), issue an **initial notification within 24 hours** of becoming aware, with follow-ups per CRA/NIS2/GDPR obligations as applicable to the role (manufacturer/importer/distributor/operator) and contract;
- publish a fix, mitigation, or rollback path; record affected versions and SBOM reference.

**No certification claim:** this policy is an operational baseline, not a declaration of CRA conformity, CE marking, NIS2 compliance, or third-party security assurance.

## Supported versions / patches

Support periods and security patch SLAs must be declared per deployment contract/release record. Before production, generate a release SBOM:

```bash
python -m khai_hospital.cli sbom --output dist/khai-hospital-os-sbom.cdx.json
```

Also retain backup/restore evidence (`python -m khai_hospital.cli backup-db` / `restore-db`) and the audit-chain verification.
