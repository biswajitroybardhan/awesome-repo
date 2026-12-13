# Bedside Clinical Toolkit & Learning

`khai_hospital/clinical_toolkit.py` adds a staff-only clinical reference, emergency
playbook, ECG and learning surface to KHAI Hospital OS. It is deliberately
**decision support and education**, never diagnosis, prescribing, or a replacement
for local protocols.

The toolkit exists because bedside arithmetic, emergency recall and ECG
recognition are common sources of avoidable error, especially on understaffed
wards. It gives clinicians, pharmacists, radiologists, coordinators, and
administrators one place to run a validated calculation, read a short
stewardship/recognition card, rehearse an emergency sequence, practise an ECG
rhythm, and keep a daily learning habit. It also gives a hospital a clear,
monetisable staff-value feature that does not depend on selling or advertising
patient data.

## Safety posture

- Every calculator declares its formula, accepted input range, result unit,
  interpretation, severity band, and cautions.
- The toolkit does **not** store patient identities or patient-linked values.
  Calculator usage stores the username, tool code, result summary, and timestamp;
  the numeric inputs are discarded.
- Reference cards and emergency playbooks are general aids. They contain no
  patient-specific regimen and always tell the reader to follow local policy and
  senior review.
- The daily case stores only username, case ID, selected option, correctness, and
  streak counters. ECG drills store only username, rhythm code, selected code,
  correctness, and timestamp. Neither stores patient data.
- ECG drill tokens are signed server-side with the deployment `JWT_SECRET` using
  HMAC-SHA256, so a client cannot forge the correct answer or the option set.
  Tampered or truncated tokens return `400 invalid_drill`.
- The UI shows the safety notice on the tab and repeats it with every result.
- Nothing in the toolkit diagnoses, prescribes, books, orders, or changes a
  patient record. It is a read-only decision aid plus a staff learning tool.

## Calculators (47)

| Category | Calculators |
| --- | --- |
| Anthropometry | BMI, Mosteller BSA, Devine ideal body weight, adjusted body weight, Boer lean body weight |
| Renal function | CKD-EPI 2021 eGFR (race-free), Cockcroft-Gault creatinine clearance, FEna, KDIGO AKI stage, weight-indexed urine output |
| Risk scores | CURB-65, qSOFA, Wells DVT, Wells PE, HEART, NEWS2, Padua VTE, PERC rule |
| Neurology | Glasgow Coma Scale, NIHSS, ABCD2, Hunt-Hess |
| Electrolytes & acid-base | Anion gap (with optional albumin correction), corrected sodium, corrected calcium, serum osmolality, osmolal gap, free-water deficit, Adrogué-Madias sodium change |
| Fluids & burns | Holliday-Segar maintenance, Parkland burn estimate, Rule of Nines TBSA |
| Cardiac | Bazett QTc, mean arterial pressure, shock index |
| Respiratory | A-a oxygen gradient, PaO2/FiO2 ratio, ROX index |
| Haematology | Absolute neutrophil count, 4Ts for HIT |
| Sepsis & critical care | SOFA score |
| Trauma | Revised Trauma Score |
| Gastroenterology | Child-Pugh score, Glasgow-Blatchford score |
| Obstetrics | Bishop score |

The server validates every field: required/optional numbers, finite values,
min/max ranges, integer-only fields, and allowed select options. Invalid input
returns a safe `400`; an unknown calculator returns `404`.

## Emergency playbooks (16)

Each playbook is a structured, printable sequence with a trigger, immediate
actions, next steps, pitfalls and a source note. Local protocols, doses and senior
review always take priority.

| Category | Playbooks |
| --- | --- |
| Resuscitation & shock | Anaphylaxis |
| Metabolic emergencies | Hyperkalaemia with ECG changes, diabetic ketoacidosis, severe hypoglycaemia |
| Respiratory emergencies | Acute severe/life-threatening asthma, acute pulmonary embolism, tension pneumothorax, severe community-acquired pneumonia |
| Cardiac emergencies | STEMI, unstable tachycardia |
| Neurological emergencies | Convulsive status epilepticus, posterior-circulation stroke |
| Gastrointestinal bleeding | Acute upper GI bleeding |
| Toxicology | Opioid overdose |
| Obstetric emergencies | Eclampsia |
| Sepsis | Sepsis and septic shock |

## ECG rhythm library (38) and drills

The library covers sinus rhythms, narrow- and broad-complex tachycardias,
irregular rhythms, arrest rhythms, AV and bundle-branch block, ischaemia patterns,
inherited channelopathies and paced rhythms. Every rhythm carries rate, rhythm
description, P-wave and QRS description, axis, recognition features, common
causes, actions, cautions and a teaching point.

The **ECG lab** pairs the library with a server-graded recognition drill:

- `GET /api/toolkit/ecg/drill` returns a deterministic, attempt-rotating stem,
  four options, a signed `drill_id`, and the user's accuracy stats. Each new drill
  request moves to a different rhythm based on the user's attempt count.
- The correct answer and option set are encoded in a compact base64 payload and
  signed with HMAC-SHA256 using `JWT_SECRET`. The client cannot read the correct
  rhythm from the response and cannot mint a valid token.
- `POST /api/toolkit/ecg/drill/answer` verifies the signature, checks the chosen
  option is one of the offered options, records the attempt, and returns the
  explanation, features, cautions and updated accuracy.
- Attempts persist in `clinical_ecg_attempts` (username, rhythm code, selected
  code, correctness, timestamp). No patient data is stored.
- A tampered token returns `400 invalid_drill`; an option not in the offered set
  returns `400`.

## Reference library

Cards are grouped into:

- **Antibiotics & stewardship** — penicillins, cephalosporins, carbapenems,
  macrolides, fluoroquinolones, aminoglycosides, glycopeptides.
- **IV fluids & resuscitation** — DKA, sepsis, maintenance fluids, burns.
- **ECG recognition** — narrow- and broad-complex tachycardia, bradycardia,
  STEMI, hyperkalaemia.
- **Neuro localisation** — brainstem stroke, MCA stroke, spinal cord syndrome,
  delirium, seizure/status epilepticus.

Each card has a summary, practical points, cautions, and a source note. Local
antibiograms, formularies, and emergency protocols always take priority.

## Offline reference cache

The browser caches the reference collections in `localStorage` under
`khai_toolkit_cache_v1` after they load:

- calculator metadata and categories;
- reference cards;
- emergency playbooks;
- ECG rhythms.

The toolkit tab shows when the cache was saved. If a later request fails, the UI
falls back to the cached copy and labels it as offline reference content. This is a
graceful `localStorage` fallback, **not** a service worker or a full offline app.
Calculations, the daily case, and ECG drill grading always require a connection;
the UI says so explicitly. Nothing sensitive is cached because the toolkit never
loads patient data.

## Daily case, streaks, and leaderboard

- One deterministic case is selected per UTC date from a curated set of 33 cases
  spanning emergency, risk, renal, electrolyte, respiratory, ECG, neuro, gastro
  and obstetric topics.
- A user may answer each case once per day. A second attempt returns `409`.
- Correct answers and participation update current/longest streak, total correct,
  and total answered.
- The leaderboard is scoped to staff usernames and ordered by current streak,
  then total correct. It is visible only to authenticated staff.

## API

All endpoints require a staff JWT with one of `clinician`, `pharmacist`,
`radiologist_mdt`, `coordinator`, or `admin`, **and** the `clinical_toolkit`
entitlement.

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/toolkit/meta` | Safety notices, calculators, reference/playbook/ECG categories, counts, offline-cache posture |
| `GET` | `/api/toolkit/references?category=` | Reference cards, optionally filtered |
| `GET` | `/api/toolkit/playbooks?category=` | Emergency playbooks, optionally filtered |
| `GET` | `/api/toolkit/ecg/rhythms?category=` | ECG rhythm library, optionally filtered |
| `GET` | `/api/toolkit/ecg/drill` | Today's signed ECG drill plus accuracy stats |
| `POST` | `/api/toolkit/ecg/drill/answer` | Submit `{ "drill_id": "...", "selected": "<rhythm_code>" }` |
| `POST` | `/api/toolkit/calculators/<code>` | Run a calculator with `{ "inputs": { ... } }` |
| `GET` | `/api/toolkit/case-of-day` | Today's case, progress, answer (if already answered), leaderboard |
| `POST` | `/api/toolkit/case-of-day` | Submit `{ "selected_index": 0 }` (once per day) |

Example:

```bash
curl -s -X POST http://127.0.0.1:8080/api/toolkit/calculators/curb65 \
  -H "Authorization: Bearer $STAFF_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"inputs":{"confusion":true,"urea_mmol_l":9,"respiratory_rate":32,"systolic_bp":85,"diastolic_bp":55,"age":70}}'
```

## Entitlement and monetisation

`clinical_toolkit` is a paid clinical-value feature:

- `CONSUMER_FREE`, `CONSUMER_CARE_PRO`, `FAMILY_CARE_CIRCLE`: excluded.
- `COMMUNITY_OPEN`: excluded (keeps the free public pilot focused on core care).
- `CLINIC_PRO`, `HOSPITAL_ENTERPRISE`, `CLUSTER_NATIONAL`: included.

When the feature is not entitled, the API returns `402 entitlement_required` and
the UI shows the upgrade message. The same checks apply to every toolkit route,
including playbooks, ECG rhythms and ECG drills.

This creates a defensible upgrade reason for clinics and hospitals without
monetising patient data, advertising, or clinical decision-making itself. Safe
bundling options include ward-level training dashboards and CME-style completion
reporting built from the existing streak and ECG-accuracy data — still
username-only and never patient-linked.

## Tests

`tests/test_hospital_os.py::test_bedside_toolkit_calculators_daily_case_and_entitlement`
covers the original calculator/case/entitlement surface, and
`test_bedside_toolkit_playbooks_ecg_and_offline_meta` adds:

- expanded metadata counts and offline-cache posture;
- deterministic MAP, Rule of Nines and SOFA results;
- playbook structure, category filtering and source notes;
- ECG rhythm library structure and category filtering;
- signed ECG drill generation, option set, server-side grading and persistence;
- rejection of tampered drill tokens and unoffered options;
- unauthenticated rejection;
- `402` gating of every new route after switching to `COMMUNITY_OPEN`.

The strict-CSP Playwright flow runs a BMI calculation, exercises playbook and ECG
sub-views, answers an ECG drill, checks reference cards and the learning view,
verifies the offline-cache status, and asserts zero console errors.
