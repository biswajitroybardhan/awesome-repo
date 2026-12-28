# Synthetic conformance fixtures (N-09)

All files in this directory are **synthetic test data only**. They contain no real
patient data, no patient-derived payloads, and no PHI. Use them in CI or local
integration checks with `python tools/validate_conformance_fixtures.py`.

| File | Surface |
|---|---|
| `fhir_r4_bundle_sg.json` | FHIR R4 Bundle (`Patient`, `Consent`, `Observation` with LOINC/UCUM, `Provenance`), SG rail |
| `fhir_r4_bundle_in.json` | Same structure for IN / ABDM demo rail |
| `hl7v2_oru_synthetic.hl7` | HL7 v2.5 ORU^R01 message (UTF-8 / GB18030-safe ASCII) |
| `dicomweb_qido_synthetic.json` | DICOMweb QIDO-RS JSON study metadata |

Passing validation checks KHAI's **structural** fixture handling only. It is not
US Core STU 6.1 / SMART / ABDM / DICOM conformance certification, not a
terminology-server validation, and not evidence of clinical interoperability
with any production system.
