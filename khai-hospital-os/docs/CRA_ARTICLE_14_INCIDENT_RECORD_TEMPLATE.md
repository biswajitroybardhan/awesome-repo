# CRA Article 14 Incident Record Template (Baseline)

**Status:** internal template (not legal advice, not an incident notification).  
Use for deployments where KHAI is supplied as a product with digital elements and CRA Article 14 may apply. Confirm role/scope with legal counsel and the deployment contract.

## Safety / privacy

- **No PHI / no patient data** in this record, tickets, screenshots, logs attached here, or regulator correspondence drafts.
- Use synthetic data for reproduction. Do not access/exfiltrate/modify real records.
- Store the completed record in the operator's controlled incident system.

## Record

- **Case ID:**
- **Case type:** AEV (actively exploited vulnerability) / Severe incident (product security) / Other security issue
- **Product:** KHAI Hospital OS
- **Product version / commit:**
- **SBOM ref / hash:** (attach `sbom --output ...` artefact; note if incomplete)
- **Image digest / package hash (if any):**
- **Deployment mode:** on-prem / hybrid / SaaS
- **Affected sites/environments:** (no PHI)
- **Detection time (UTC):**
- **Awareness time (UTC):** (reasonable certainty after initial assessment)
- **Reported by / intake channel:**
- **Confirmed or suspected exploitation:** confirmed / suspected / unknown
- **Suspected unlawful/malicious cause (severe incident):** yes / no / unknown
- **Impact / severity summary:** (availability/authenticity/integrity/confidentiality of sensitive or important data/functions; malicious code risk; user impact)
- **Affected component / versions:**
- **Member States / territories where product made available (if known):**
- **Containment / mitigation / corrective actions taken:** (config, isolation, rollback, patch, user guidance)
- **User/customer notification required?:** yes/no; timestamp; channel; machine-readable where appropriate
- **CRA SRP / CSIRT / ENISA notification required?:** yes/no; role responsible (manufacturer/importer/distributor/steward/operator)
- **24h early warning submitted:** timestamp (UTC) / reference / not required (reason)
- **72h notification submitted:** timestamp (UTC) / reference / not required (reason)
- **Intermediate report(s) requested/submitted:** timestamp(s) / reference(s)
- **Final report submitted:** timestamp (UTC) / reference / not required (reason)
  - AEV final report due: within 14 days after corrective/mitigating measure is available.
  - Severe incident final report due: within 1 month after 72h incident notification.
- **Corrective/mitigating measure available:** date/time (UTC) / version / advisory
- **Root cause / threat / malicious-actor info (where available):**
- **NIS2/GDPR/sector coordination notes:** (contract/regulator-dependent; do not assume one notice satisfies all)
- **Evidence retained (no PHI):** logs, hashes, SBOM, backup/restore verification, test evidence, release record
- **Closure / follow-up owner:**