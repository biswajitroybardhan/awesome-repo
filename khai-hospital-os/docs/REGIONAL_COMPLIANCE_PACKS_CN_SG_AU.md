# G-26 — Draft regional compliance packs: CN / SG / AU

**Owner:** Regional Clinical Lead + local counsel / privacy officer (all to be named)
**Status:** partial — frozen, PHI-free control-to-framework topic maps shipped; no jurisdiction-specific legal review, DPIA, regulatory filing, or certification exists.
**Authoritative statement:** `/api/admin/readiness` with `evidence_gaps`. These packs are **draft internal mapping aids only**.

> **Not legal advice / not certification:** nothing here determines controller/processor status, statutory applicability, cross-border transfer route, breach-notification duty, or conformity with any law or standard. Framework names are high-level descriptive labels; no clause-level opinion, penalty figure, or numeric threshold is asserted. Named local counsel, DPO/privacy officer and clinical governance owners must review current statutory text and site workflows before any buyer submission.

## Using the packs

```powershell
python -m khai_hospital.cli jurisdiction-pack --region ALL
python -m khai_hospital.cli jurisdiction-pack --region CN --format json --output cn-pack.json
python -m khai_hospital.cli jurisdiction-pack --region SG --format csv --output sg-map.csv
python -m khai_hospital.cli jurisdiction-pack --region AU --format csv --output au-map.csv
```

Admin endpoints:
- `GET /api/admin/procurement/jurisdictions` — list the three draft packs
- `GET /api/admin/procurement/jurisdictions/<CN|SG|AU>` — full pack with live readiness context
- `GET /api/admin/procurement/jurisdictions/<CN|SG|AU>/csv` — PHI-free topic CSV

Every pack reports `conformance_status: "unassessed_draft_mapping"` and never promotes `sso_scim`, `third_party_assurance`, `ha_dr`, `terminology_conformance`, or `accessibility_conformance`. Each pack carries a PHI-free build/config/schema fingerprint (`khai_hospital/fingerprints.py`) and a per-region **counsel/DPO review record**: `GET/POST /api/admin/procurement/counsel-review` with scope `jurisdiction-pack-v1:<CN|SG|AU>`. `independent_legal_review` is `false` until a named human reviewer records an attested `reviewed_no_changes` or `reviewed_with_changes` outcome for that exact region — changing the review status does **not** alter `conformance_status`, which remains an unassessed draft mapping.

## Framework coverage and important corrections

| Region | Frameworks mapped | Honest boundary |
|---|---|---|
| **CN** | PIPL, DSL/CSL, CAC cross-border data rules | Health data treated as sensitive personal information; CAC transfer route, localisation, important-data determination and MLPS 2.0 filing are buyer/operator/legal work. Local-only browser architecture is not a CAC filing. |
| **SG** | PDPA (as amended), HCSA context, NEHR context | **Correction to internal gap register wording:** `HISO 10029.1:2023` is *New Zealand* Ministry of Health hospital information-security guidance, **not a Singapore statute or standard**. It is included as an AU/NZ procurement cross-reference only, never as a SG legal requirement. NEHR is not connected. |
| **AU** | Privacy Act 1988 / APPs, My Health Record context, HISO 10029.1:2023 cross-reference | KHAI is **not** My Health Record connected, ADHA-conformant, or accredited. APP entity status, DPA terms and notifiable-data-breach evaluation require AU counsel/privacy officer. |

## Cross-cutting in-repo controls (all three packs)

- **Privacy by design:** business-contact-only sales/institutional CRM, PHI-free board/pilot/CRM/procurement exports, consent scopes, Fernet field encryption, minimum-necessary access, no PHI resale or advertising.
- **Clinical safety:** no autonomous prescribe/dispense/refill/diagnose/booking; read-only shadow mode (`mode=ro` + `PRAGMA query_only=ON`), SHA-256 sweep checks, isolated human-review proposal queue, explicit patient slot confirmation.
- **Browser posture:** `style-src 'self'`, `connect-src 'self'`, no inline scripts/styles or external browser fetches, no third-party image transfer.
- **Auditability:** append-only SHA-256 hash-chained audit, RBAC deny-by-default, retention CLI, CRA Art. 14 incident record template, security disclosure policy and `security.txt`.
- **Unresolved readiness gaps (all regions):** `sso_scim`, `third_party_assurance`, `ha_dr`, `terminology_conformance` remain `not_yet_evidenced`; `site_tenancy` is evidenced with the "not cryptographic tenant isolation" caveat.

## Regions-specific external work before any submission

### CN
1. Named CN local counsel + DPO review of current PIPL/DSL/CAC text and buyer/operator roles.
2. Cross-border transfer route determination / filing and hosting/localisation decision; MLPS 2.0 and important-data classification if applicable.
3. Separate consent wording and UX for health data; clinician-reviewed zh-CN clinical safety copy (`S-06`).
4. 30–60 days shadow-mode acceptance/override data and named clinical governance sign-off; independent VAPT/assurance.

### SG
1. Executed DPA and buyer PDPA legal-basis / breach-notification review by SG counsel.
2. Independent VAPT and assurance report (`third_party_assurance`); live OIDC/SAML + MFA + SCIM 2.0 (`sso_scim`).
3. Operator-declared RPO/RTO plus passing staged restore drill (`ha_dr`).
4. HISO 10029.1:2023 gap review only if pursuing NZ / AU-NZ hospital buyers.

### AU
1. AU local counsel / privacy officer review of APP entity roles, DPA and breach evaluation.
2. My Health Record / ADHA onboarding and conformance only if the buyer requires national-record integration.
3. Independent VAPT / SOC 2 Type II or ISO 27001, live SSO/SCIM, operator DR drill.
4. ACR/VPAT with assistive-tech testing and clinician-reviewed AU clinical terminology (`S-06`).

## Gate before sending a pack to a buyer

Attach the matching `/api/admin/readiness` JSON, remove or label every `external_not_yet_evidenced` item honestly, and obtain written sign-off from named local counsel, the privacy/DPO owner, and clinical governance. Until then these packs are internal preparation material only.
