"""Bedside clinical toolkit: deterministic calculators, reference cards, and a daily case.

The toolkit is deliberately **decision support and education**, not prescribing or
diagnosis. Every calculator uses an explicit formula, validated numeric ranges, and
returns an interpretation that tells the clinician what to verify. Reference cards
carry cautions and source notes; they do not contain patient-specific regimens.

The daily case is an educational quiz for staff. It stores only a username, the
selected option, correctness, and streak counters. It never stores patient data.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import math
import sqlite3
from datetime import date, datetime, timedelta, timezone
from typing import Any

from .billing import check_entitlement
from .db import now_iso
from .security import append_audit

SAFETY_NOTICE = (
    "Clinical decision support only. Verify inputs, local protocols, allergies, renal function, "
    "pregnancy status and interaction risk before acting. This toolkit does not prescribe, "
    "diagnose, or replace clinical judgement."
)

LEARNING_NOTICE = (
    "Educational content for staff. Cases and reference cards are simplified learning aids, "
    "not patient-specific advice."
)

CATEGORY_LABELS: dict[str, str] = {
    "anthropometry": "Anthropometry",
    "renal": "Renal function",
    "risk": "Risk scores",
    "neuro": "Neurology",
    "electrolytes": "Electrolytes & acid-base",
    "fluids": "Fluids & burns",
    "cardiac": "Cardiac",
    "respiratory": "Respiratory",
    "hematology": "Haematology",
    "sepsis": "Sepsis & critical care",
    "trauma": "Trauma",
    "gastro": "Gastroenterology",
    "obstetric": "Obstetrics",
}

REFERENCE_CATEGORY_LABELS: dict[str, str] = {
    "antibiotics": "Antibiotics & stewardship",
    "fluids": "IV fluids & resuscitation",
    "ecg": "ECG recognition",
    "neuro": "Neuro localisation",
}

PLAYBOOK_CATEGORY_LABELS: dict[str, str] = {
    "resuscitation": "Resuscitation & shock",
    "metabolic": "Metabolic emergencies",
    "respiratory": "Respiratory emergencies",
    "cardiac": "Cardiac emergencies",
    "neuro": "Neurological emergencies",
    "gastro": "Gastrointestinal bleeding",
    "toxicology": "Toxicology",
    "obstetric": "Obstetric emergencies",
    "sepsis": "Sepsis",
}

ECG_CATEGORY_LABELS: dict[str, str] = {
    "sinus": "Sinus & atrial",
    "narrow_regular": "Narrow-complex regular",
    "narrow_irregular": "Narrow-complex irregular",
    "broad_regular": "Broad-complex regular",
    "broad_irregular": "Broad-complex irregular",
    "arrest": "Cardiac arrest",
    "block": "AV block & conduction",
    "ischaemia": "Ischaemia & electrolyte",
    "inherited": "Inherited & accessory pathways",
    "paced": "Paced rhythms",
}


class ToolkitError(Exception):
    """A safe, user-facing toolkit error."""

    def __init__(self, message: str, *, status: int = 400, code: str = "invalid_input"):
        super().__init__(message)
        self.status = status
        self.code = code


def require_toolkit_feature(conn: sqlite3.Connection, feature: str = "clinical_toolkit") -> None:
    allowed, reason = check_entitlement(conn, feature=feature)
    if not allowed:
        raise ToolkitError(reason, status=402, code="entitlement_required")


def _result(
    value: Any,
    unit: str,
    interpretation: str,
    severity: str,
    *,
    details: list[dict[str, Any]] | None = None,
    warnings: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "value": value,
        "unit": unit,
        "interpretation": interpretation,
        "severity": severity,
        "details": details or [],
        "warnings": warnings or [],
    }


def _yes_no(value: bool) -> str:
    return "Yes" if value else "No"


# ── Calculators ──────────────────────────────────────────────────────────────


def _calc_bmi(v: dict[str, Any]) -> dict[str, Any]:
    height_m = v["height_cm"] / 100.0
    bmi = v["weight_kg"] / (height_m * height_m)
    if bmi < 18.5:
        category, severity = "Underweight", "moderate"
    elif bmi < 25.0:
        category, severity = "Healthy range", "low"
    elif bmi < 30.0:
        category, severity = "Overweight", "moderate"
    else:
        category, severity = "Obesity", "high"
    return _result(
        round(bmi, 1),
        "kg/m²",
        f"{category}. Adult screening only; BMI does not distinguish muscle, fluid, pregnancy, or frailty.",
        severity,
        details=[{"label": "Category", "value": category}],
        warnings=[
            "Do not use adult BMI categories for children, pregnancy, or highly muscular patients.",
        ],
    )


def _calc_bsa(v: dict[str, Any]) -> dict[str, Any]:
    bsa = math.sqrt((v["height_cm"] * v["weight_kg"]) / 3600.0)
    return _result(
        round(bsa, 2),
        "m²",
        "Mosteller body surface area. Used for some drug dosing and index measurements; verify the protocol.",
        "low",
        details=[{"label": "Formula", "value": "sqrt(height cm × weight kg / 3600)"}],
    )


def _calc_egfr(v: dict[str, Any]) -> dict[str, Any]:
    female = v["sex"] == "female"
    kappa = 0.7 if female else 0.9
    alpha = -0.241 if female else -0.302
    ratio = v["creatinine_mg_dl"] / kappa
    egfr = (
        142.0
        * (min(ratio, 1.0) ** alpha)
        * (max(ratio, 1.0) ** -1.200)
        * (0.9938 ** v["age"])
        * (1.012 if female else 1.0)
    )
    if egfr >= 90:
        stage, severity = "G1 (normal or high)", "low"
    elif egfr >= 60:
        stage, severity = "G2 (mildly reduced)", "low"
    elif egfr >= 45:
        stage, severity = "G3a (mild-moderate reduction)", "moderate"
    elif egfr >= 30:
        stage, severity = "G3b (moderate-severe reduction)", "moderate"
    elif egfr >= 15:
        stage, severity = "G4 (severely reduced)", "high"
    else:
        stage, severity = "G5 (kidney failure)", "critical"
    return _result(
        round(egfr),
        "mL/min/1.73m²",
        f"CKD-EPI 2021 category {stage}. Recheck if the patient is unstable or creatinine is changing.",
        severity,
        details=[
            {"label": "CKD stage", "value": stage},
            {"label": "Equation", "value": "CKD-EPI 2021 (race-free)"},
        ],
        warnings=[
            "Not validated for acute kidney injury, pregnancy, extremes of body size, or children.",
            "Drug dosing may require Cockcroft-Gault creatinine clearance instead.",
        ],
    )


def _calc_cockcroft_gault(v: dict[str, Any]) -> dict[str, Any]:
    crcl = ((140 - v["age"]) * v["weight_kg"]) / (72.0 * v["creatinine_mg_dl"])
    if v["sex"] == "female":
        crcl *= 0.85
    if crcl >= 90:
        severity = "low"
    elif crcl >= 60:
        severity = "low"
    elif crcl >= 30:
        severity = "moderate"
    elif crcl >= 15:
        severity = "high"
    else:
        severity = "critical"
    return _result(
        round(crcl),
        "mL/min",
        "Estimated creatinine clearance for drug dosing. Confirm the weight used by the local protocol.",
        severity,
        details=[{"label": "Weight basis", "value": "Actual body weight entered"}],
        warnings=[
            "Cockcroft-Gault is an estimate; adjust for obesity, amputation, pregnancy, and unstable renal function.",
        ],
    )


def _calc_curb65(v: dict[str, Any]) -> dict[str, Any]:
    criteria = [
        ("Confusion", bool(v["confusion"])),
        ("Urea ≥ 7 mmol/L", v["urea_mmol_l"] >= 7.0),
        ("Respiratory rate ≥ 30/min", v["respiratory_rate"] >= 30),
        ("Systolic BP < 90 or diastolic BP ≤ 60", v["systolic_bp"] < 90 or v["diastolic_bp"] <= 60),
        ("Age ≥ 65", v["age"] >= 65),
    ]
    score = sum(1 for _label, met in criteria if met)
    if score <= 1:
        risk, severity = "Low risk", "low"
        interpretation = "Low 30-day mortality risk. Consider outpatient care with safety-netting per local pathway."
    elif score == 2:
        risk, severity = "Moderate risk", "moderate"
        interpretation = "Moderate risk. Consider short admission or closely supervised outpatient care."
    else:
        risk, severity = "High risk", "high"
        interpretation = "High risk. Admit and assess for intensive-care support."
    return _result(
        score,
        "points",
        f"CURB-65 {risk}. {interpretation}",
        severity,
        details=[{"label": label, "value": _yes_no(met)} for label, met in criteria] + [{"label": "Risk band", "value": risk}],
        warnings=["CURB-65 supports, but does not replace, a full clinical assessment and local pneumonia pathway."],
    )


def _calc_qsofa(v: dict[str, Any]) -> dict[str, Any]:
    criteria = [
        ("Respiratory rate ≥ 22/min", v["respiratory_rate"] >= 22),
        ("Systolic BP ≤ 100 mmHg", v["systolic_bp"] <= 100),
        ("Altered mentation", bool(v["altered_mentation"])),
    ]
    score = sum(1 for _label, met in criteria if met)
    severity = "high" if score >= 2 else "low"
    interpretation = (
        "qSOFA ≥ 2: higher risk of poor outcome in suspected infection. Escalate for urgent senior review and sepsis pathway."
        if score >= 2
        else "qSOFA < 2: does not rule out sepsis. Continue clinical assessment and use the local sepsis pathway."
    )
    return _result(
        score,
        "points",
        interpretation,
        severity,
        details=[{"label": label, "value": _yes_no(met)} for label, met in criteria],
        warnings=["qSOFA is not a standalone diagnostic test for sepsis and should not delay treatment."],
    )


def _calc_gcs(v: dict[str, Any]) -> dict[str, Any]:
    eye = int(v["eye"])
    verbal = int(v["verbal"])
    motor = int(v["motor"])
    total = eye + verbal + motor
    if total >= 13:
        severity, band = "low", "Mild"
    elif total >= 9:
        severity, band = "high", "Moderate"
    else:
        severity, band = "critical", "Severe"
    return _result(
        total,
        "/ 15",
        f"GCS {total}/15 ({band}). Reassess trends and consider airway protection if GCS ≤ 8.",
        severity,
        details=[
            {"label": "Eye (E)", "value": eye},
            {"label": "Verbal (V)", "value": verbal},
            {"label": "Motor (M)", "value": motor},
            {"label": "Band", "value": band},
        ],
        warnings=["Document the component scores, not only the total. Sedation and intubation limit interpretation."],
    )


def _calc_wells_dvt(v: dict[str, Any]) -> dict[str, Any]:
    criteria = [
        ("Active cancer", bool(v["active_cancer"]), 1),
        ("Paralysis, paresis, or recent cast", bool(v["paralysis"]), 1),
        ("Bedridden > 3 days or major surgery within 12 weeks", bool(v["bedridden"]), 1),
        ("Localised tenderness along deep veins", bool(v["tenderness"]), 1),
        ("Entire leg swollen", bool(v["leg_swollen"]), 1),
        ("Calf swelling ≥ 3 cm vs other leg", bool(v["calf_swelling"]), 1),
        ("Pitting oedema", bool(v["pitting_edema"]), 1),
        ("Collateral superficial veins", bool(v["collateral_veins"]), 1),
        ("Previous DVT", bool(v["previous_dvt"]), 1),
        ("Alternative diagnosis at least as likely", bool(v["alternative_diagnosis"]), -2),
    ]
    score = sum(weight for _label, met, weight in criteria if met)
    if score >= 3:
        risk, severity = "High probability", "high"
    elif score >= 1:
        risk, severity = "Moderate probability", "moderate"
    else:
        risk, severity = "Low probability", "low"
    return _result(
        score,
        "points",
        f"Wells DVT {risk}. Use with the local D-dimer/ultrasound pathway; do not treat on the score alone.",
        severity,
        details=[{"label": label, "value": f"{_yes_no(met)} ({weight:+d})"} for label, met, weight in criteria],
        warnings=["The score is for suspected DVT, not for screening asymptomatic patients."],
    )


def _calc_cha2ds2_vasc(v: dict[str, Any]) -> dict[str, Any]:
    age = int(v["age"])
    criteria = [
        ("Congestive heart failure", bool(v["heart_failure"]), 1),
        ("Hypertension", bool(v["hypertension"]), 1),
        ("Age ≥ 75", age >= 75, 2),
        ("Age 65–74", 65 <= age < 75, 1),
        ("Diabetes", bool(v["diabetes"]), 1),
        ("Stroke / TIA / thromboembolism", bool(v["stroke"]), 2),
        ("Vascular disease", bool(v["vascular_disease"]), 1),
        ("Female sex", bool(v["female"]), 1),
    ]
    score = sum(weight for _label, met, weight in criteria if met)
    if score == 0:
        severity = "low"
    elif score == 1:
        severity = "moderate"
    else:
        severity = "high"
    return _result(
        score,
        "points",
        "CHA2DS2-VASc stroke-risk score. Discuss anticoagulation using current guidelines and bleeding risk; this is not a prescription.",
        severity,
        details=[{"label": label, "value": f"{_yes_no(met)} ({weight:+d})"} for label, met, weight in criteria],
        warnings=[
            "Female sex alone should not be treated as an independent indication for anticoagulation.",
            "Use shared decision-making and reassess bleeding risk.",
        ],
    )


def _calc_has_bled(v: dict[str, Any]) -> dict[str, Any]:
    criteria = [
        ("Uncontrolled hypertension", bool(v["hypertension"])),
        ("Abnormal renal function", bool(v["renal"])),
        ("Abnormal liver function", bool(v["liver"])),
        ("Prior stroke", bool(v["stroke"])),
        ("Prior major bleeding or predisposition", bool(v["bleeding"])),
        ("Labile INR", bool(v["labile_inr"])),
        ("Age > 65", bool(v["elderly"])),
        ("Drugs predisposing to bleeding", bool(v["drugs"])),
        ("Alcohol excess", bool(v["alcohol"])),
    ]
    score = sum(1 for _label, met in criteria if met)
    severity = "high" if score >= 3 else "moderate" if score == 2 else "low"
    return _result(
        score,
        "points",
        "HAS-BLED bleeding-risk score. A high score prompts closer review and risk-factor correction, not automatic withholding of anticoagulation.",
        severity,
        details=[{"label": label, "value": _yes_no(met)} for label, met in criteria],
        warnings=["Do not use HAS-BLED alone to deny anticoagulation; address modifiable bleeding risks."],
    )


def _calc_anion_gap(v: dict[str, Any]) -> dict[str, Any]:
    gap = v["sodium"] - (v["chloride"] + v["bicarbonate"])
    albumin = v.get("albumin_g_dl")
    corrected = None
    if albumin is not None:
        corrected = gap + 2.5 * (4.0 - albumin)
    reference = corrected if corrected is not None else gap
    if reference > 12:
        severity, interpretation = "high", "High anion gap. Assess for lactic acidosis, ketosis, renal failure, or toxins using the clinical context."
    elif reference < 8:
        severity, interpretation = "moderate", "Low anion gap is uncommon; consider laboratory error, hypoalbuminaemia, or paraproteinaemia."
    else:
        severity, interpretation = "low", "Anion gap is within the usual reference range; interpret with the clinical picture and other acid-base data."
    details = [
        {"label": "Anion gap", "value": round(gap, 1)},
        {"label": "Albumin", "value": f"{albumin} g/dL" if albumin is not None else "not entered"},
    ]
    if corrected is not None:
        details.append({"label": "Albumin-corrected gap", "value": round(corrected, 1)})
    return _result(
        round(gap, 1),
        "mmol/L",
        interpretation,
        severity,
        details=details,
        warnings=[
            "The normal range varies by analyser. The correction formula is an approximation.",
        ],
    )


def _calc_corrected_sodium(v: dict[str, Any]) -> dict[str, Any]:
    corrected = v["sodium"] + 1.6 * ((v["glucose_mg_dl"] - 100.0) / 100.0)
    if corrected > 145:
        severity, label = "high", "Hypernatraemia"
    elif corrected < 135:
        severity, label = "moderate", "Hyponatraemia"
    else:
        severity, label = "low", "Within the usual range"
    return _result(
        round(corrected, 1),
        "mmol/L",
        f"Corrected sodium {round(corrected, 1)} mmol/L ({label}). Recheck after glucose changes and use the local correction policy.",
        severity,
        details=[
            {"label": "Measured sodium", "value": f"{v['sodium']} mmol/L"},
            {"label": "Glucose", "value": f"{v['glucose_mg_dl']} mg/dL"},
            {"label": "Formula", "value": "Na + 1.6 × ((glucose − 100) / 100)"},
        ],
        warnings=["Correction factors vary; do not use this as the sole basis for hypertonic saline or fluid decisions."],
    )


def _calc_corrected_calcium(v: dict[str, Any]) -> dict[str, Any]:
    corrected = v["calcium_mg_dl"] + 0.8 * (4.0 - v["albumin_g_dl"])
    if corrected > 10.2:
        severity, label = "high", "Hypercalcaemia"
    elif corrected < 8.6:
        severity, label = "moderate", "Hypocalcaemia"
    else:
        severity, label = "low", "Within the usual range"
    return _result(
        round(corrected, 2),
        "mg/dL",
        f"Albumin-corrected calcium {round(corrected, 2)} mg/dL ({label}). Confirm with ionised calcium when it matters.",
        severity,
        details=[
            {"label": "Measured calcium", "value": f"{v['calcium_mg_dl']} mg/dL"},
            {"label": "Albumin", "value": f"{v['albumin_g_dl']} g/dL"},
            {"label": "Formula", "value": "Ca + 0.8 × (4.0 − albumin)"},
        ],
        warnings=["The correction is an estimate; ionised calcium is preferred in critical illness."],
    )


def _calc_maintenance_fluids(v: dict[str, Any]) -> dict[str, Any]:
    weight = v["weight_kg"]
    hourly = 4 * min(weight, 10.0) + 2 * min(max(weight - 10.0, 0.0), 10.0) + 1 * max(weight - 20.0, 0.0)
    daily = hourly * 24
    return _result(
        round(hourly),
        "mL/hour",
        f"Holliday-Segar maintenance estimate: {round(hourly)} mL/hour ({round(daily)} mL/day).",
        "low",
        details=[
            {"label": "Daily volume", "value": f"{round(daily)} mL/day"},
            {"label": "Rule", "value": "4 mL/kg/h first 10 kg + 2 mL/kg/h next 10 kg + 1 mL/kg/h thereafter"},
        ],
        warnings=[
            "This is maintenance fluid, not resuscitation. Reduce or adjust in cardiac, renal, hepatic, and postoperative states.",
        ],
    )


def _calc_parkland(v: dict[str, Any]) -> dict[str, Any]:
    total = 4.0 * v["weight_kg"] * v["tbsa_percent"]
    first8 = total / 2.0
    rate8 = first8 / 8.0
    rate16 = (total - first8) / 16.0
    return _result(
        round(total),
        "mL / 24 hours",
        "Parkland estimate for adults with burns. Half in the first 8 hours from the burn time, remainder over 16 hours. Titrate to urine output.",
        "high",
        details=[
            {"label": "First 8 hours", "value": f"{round(first8)} mL ({round(rate8)} mL/hour)"},
            {"label": "Next 16 hours", "value": f"{round(total - first8)} mL ({round(rate16)} mL/hour)"},
            {"label": "TBSA entered", "value": f"{v['tbsa_percent']}%"},
        ],
        warnings=[
            "Parkland is a starting estimate, not a prescription. Children need a weight-based paediatric formula; electrical and inhalation injuries need specialist input.",
            "Avoid over-resuscitation; monitor urine output, haemodynamics, and electrolytes.",
        ],
    )


def _calc_ideal_body_weight(v: dict[str, Any]) -> dict[str, Any]:
    inches = v["height_cm"] / 2.54
    base = 50.0 if v["sex"] == "male" else 45.5
    ibw = base + 2.3 * max(0.0, inches - 60.0)
    return _result(
        round(ibw, 1),
        "kg",
        "Devine ideal body weight. Use only where the local dosing protocol specifies it.",
        "low",
        details=[{"label": "Formula", "value": "Devine (base + 2.3 kg per inch over 5 ft)"}],
        warnings=["Ideal body weight is not appropriate for all patients or all drugs; follow the local dosing reference."],
    )


def _calc_qtc(v: dict[str, Any]) -> dict[str, Any]:
    rr_seconds = 60.0 / v["heart_rate"]
    qtc = v["qt_ms"] / math.sqrt(rr_seconds)
    if qtc >= 500:
        severity, label = "high", "Markedly prolonged"
    elif qtc >= 450:
        severity, label = "moderate", "Borderline prolonged"
    else:
        severity, label = "low", "Within the usual range"
    return _result(
        round(qtc),
        "ms",
        f"Bazett QTc {round(qtc)} ms ({label}). Review QT-prolonging drugs and electrolytes; use a validated method for decisions.",
        severity,
        details=[
            {"label": "RR interval", "value": f"{round(rr_seconds, 2)} s"},
            {"label": "Formula", "value": "QT / sqrt(RR)"},
        ],
        warnings=["Bazett over-corrects at high heart rates. Use the local ECG protocol and repeat the ECG if borderline."],
    )


def _tbw_factor(sex: str, age: int | None = None) -> float:
    factor = 0.6 if sex == "male" else 0.5
    if age is not None and age >= 65:
        factor -= 0.05
    return factor


def _calc_adjusted_body_weight(v: dict[str, Any]) -> dict[str, Any]:
    female = v["sex"] == "female"
    inches = v["height_cm"] / 2.54
    ibw = (45.5 if female else 50.0) + 2.3 * max(0.0, inches - 60.0)
    actual = v["weight_kg"]
    if actual <= ibw:
        abw = actual
        note = "Actual weight is at or below ideal body weight; use actual weight for dosing."
    else:
        abw = ibw + 0.4 * (actual - ibw)
        note = "Adjusted body weight is used for selected weight-based drugs in obesity; confirm the local protocol."
    return _result(
        round(abw, 1),
        "kg",
        note,
        "low",
        details=[
            {"label": "Ideal body weight", "value": f"{round(ibw, 1)} kg"},
            {"label": "Actual weight", "value": f"{round(actual, 1)} kg"},
        ],
        warnings=["Not a universal dosing weight. Some drugs use actual, ideal or lean body weight instead."],
    )


def _calc_lean_body_weight(v: dict[str, Any]) -> dict[str, Any]:
    if v["sex"] == "female":
        lbw = 0.252 * v["weight_kg"] + 0.473 * v["height_cm"] - 48.3
    else:
        lbw = 0.407 * v["weight_kg"] + 0.267 * v["height_cm"] - 19.2
    lbw = max(0.1, lbw)
    return _result(
        round(lbw, 1),
        "kg",
        "Boer lean body weight estimate. Used for selected drug dosing and indexing; verify the protocol.",
        "low",
        details=[{"label": "Formula", "value": "Boer equation"}],
        warnings=["Lean body weight is an estimate and is unreliable at extreme body composition."],
    )


def _calc_fena(v: dict[str, Any]) -> dict[str, Any]:
    denominator = v["serum_sodium"] * v["urine_creatinine"]
    if denominator <= 0:
        raise ToolkitError("Serum sodium and urine creatinine must be greater than zero")
    fena = (v["urine_sodium"] * v["serum_creatinine"]) / denominator * 100.0
    if fena < 1.0:
        interpretation = "Below 1%: suggests a pre-renal picture, but diuretics, contrast and CKD can mislead."
        severity = "moderate"
    elif fena <= 2.0:
        interpretation = "1-2%: indeterminate. Interpret with volume status and the clinical context."
        severity = "moderate"
    else:
        interpretation = "Above 2%: suggests intrinsic renal injury, but diuretics and CKD can raise FEna."
        severity = "high"
    return _result(
        round(fena, 2),
        "%",
        interpretation,
        severity,
        details=[{"label": "Formula", "value": "(urine Na x serum Cr) / (serum Na x urine Cr) x 100"}],
        warnings=[
            "FEna is unreliable in CKD, diuretic use, contrast nephropathy and obstructive uropathy.",
            "Do not use FEna alone to decide fluid resuscitation.",
        ],
    )


def _calc_kdigo_aki(v: dict[str, Any]) -> dict[str, Any]:
    baseline = v["baseline_creatinine"]
    current = v["current_creatinine"]
    ratio = current / baseline if baseline > 0 else 0.0
    delta = current - baseline
    if ratio >= 3.0 or current >= 4.0:
        creat_stage = 3
    elif ratio >= 2.0:
        creat_stage = 2
    elif ratio >= 1.5 or delta >= 0.3:
        creat_stage = 1
    else:
        creat_stage = 0
    uo = v.get("urine_output_ml_kg_h")
    hours = v.get("oliguria_hours")
    uo_stage = 0
    uo_note = "Urine output criterion not applied."
    if uo is not None and hours is not None:
        if uo == 0 and hours >= 12:
            uo_stage = 3
        elif uo < 0.3 and hours >= 24:
            uo_stage = 3
        elif uo < 0.5 and hours >= 12:
            uo_stage = 2
        elif uo < 0.5 and hours >= 6:
            uo_stage = 1
        uo_note = f"Urine output criterion: stage {uo_stage}."
    stage = max(creat_stage, uo_stage)
    severity = ["low", "moderate", "high", "critical"][stage]
    return _result(
        stage,
        "KDIGO stage",
        f"KDIGO AKI stage {stage}. Recheck creatinine and urine output, review nephrotoxins and volume status.",
        severity,
        details=[
            {"label": "Creatinine criterion", "value": f"stage {creat_stage}"},
            {"label": "Urine output criterion", "value": f"stage {uo_stage}"},
            {"label": "Creatinine ratio", "value": f"{round(ratio, 2)}x baseline"},
        ],
        warnings=[uo_note, "Baseline creatinine is often unknown; use a recent stable value or the admission value."],
    )


def _calc_urine_output_rate(v: dict[str, Any]) -> dict[str, Any]:
    rate = v["total_ml"] / (v["weight_kg"] * v["hours"])
    if rate < 0.3:
        interpretation = "Below 0.3 mL/kg/h: severe oliguria. Assess perfusion, obstruction and nephrotoxins."
        severity = "critical"
    elif rate < 0.5:
        interpretation = "Below 0.5 mL/kg/h: oliguria. Review fluids, drugs and catheter patency."
        severity = "high"
    elif rate <= 2.0:
        interpretation = "0.5-2.0 mL/kg/h: broadly acceptable in most adults; interpret with the clinical picture."
        severity = "low"
    else:
        interpretation = "Above 2.0 mL/kg/h: high output. Consider diuresis, diabetes insipidus or post-obstructive diuresis."
        severity = "moderate"
    return _result(
        round(rate, 2),
        "mL/kg/hour",
        interpretation,
        severity,
        details=[{"label": "Formula", "value": "total mL / (weight kg x hours)"}],
        warnings=["Urine output must be measured over a known interval with a patent catheter or accurate collection."],
    )


def _calc_wells_pe(v: dict[str, Any]) -> dict[str, Any]:
    score = 0.0
    details = []
    for key, label, points in (
        ("dvt_signs", "Clinical signs of DVT", 3.0),
        ("pe_likely", "PE more likely than an alternative diagnosis", 3.0),
        ("hr_over_100", "Heart rate above 100/min", 1.5),
        ("immobilization", "Immobilisation or recent surgery", 1.5),
        ("prior_vte", "Previous DVT or PE", 1.5),
        ("hemoptysis", "Haemoptysis", 1.0),
        ("malignancy", "Active malignancy", 1.0),
    ):
        if v.get(key):
            score += points
            details.append({"label": label, "value": f"+{points:g}"})
    if score > 4:
        interpretation = "Above 4: PE likely. Proceed to definitive imaging per the local pathway."
        severity = "high"
    else:
        interpretation = "4 or less: PE unlikely. Consider D-dimer only when pretest probability is genuinely low."
        severity = "moderate"
    return _result(
        round(score, 1),
        "points",
        interpretation,
        severity,
        details=details,
        warnings=[
            "Wells is a pretest-probability aid, not a rule-out test.",
            "Do not apply the standard D-dimer pathway in pregnancy, anticoagulation or high clinical suspicion.",
        ],
    )


def _calc_heart_score(v: dict[str, Any]) -> dict[str, Any]:
    history = int(v["history"])
    ecg = int(v["ecg"])
    age = v["age"]
    age_points = 2 if age >= 65 else 1 if age >= 45 else 0
    risk = int(v["risk_factors"])
    troponin = int(v["troponin"])
    score = history + ecg + age_points + risk + troponin
    if score <= 3:
        interpretation = "0-3: low risk. Consider an accelerated discharge pathway if serial testing and follow-up are safe."
        severity = "low"
    elif score <= 6:
        interpretation = "4-6: intermediate risk. Observe, repeat troponin and complete ischaemia evaluation."
        severity = "moderate"
    else:
        interpretation = "7-10: high risk. Admit and pursue urgent cardiology assessment."
        severity = "high"
    return _result(
        score,
        "points",
        interpretation,
        severity,
        details=[
            {"label": "History", "value": history},
            {"label": "ECG", "value": ecg},
            {"label": "Age", "value": f"{age} years (+{age_points})"},
            {"label": "Risk factors", "value": risk},
            {"label": "Troponin", "value": troponin},
        ],
        warnings=["HEART was derived for undifferentiated chest pain in the emergency department; local pathways vary."],
    )


def _calc_news2(v: dict[str, Any]) -> dict[str, Any]:
    rr = v["respiratory_rate"]
    if rr <= 8:
        rr_pts = 3
    elif rr <= 11:
        rr_pts = 1
    elif rr <= 20:
        rr_pts = 0
    elif rr <= 24:
        rr_pts = 2
    else:
        rr_pts = 3

    spo2 = v["spo2"]
    if spo2 <= 91:
        spo2_pts = 3
    elif spo2 <= 93:
        spo2_pts = 2
    elif spo2 <= 95:
        spo2_pts = 1
    else:
        spo2_pts = 0

    oxygen_pts = 2 if v["oxygen"] == "oxygen" else 0

    sbp = v["systolic_bp"]
    if sbp <= 90:
        sbp_pts = 3
    elif sbp <= 100:
        sbp_pts = 2
    elif sbp <= 110:
        sbp_pts = 1
    elif sbp <= 219:
        sbp_pts = 0
    else:
        sbp_pts = 3

    pulse = v["pulse"]
    if pulse <= 40:
        pulse_pts = 3
    elif pulse <= 50:
        pulse_pts = 1
    elif pulse <= 90:
        pulse_pts = 0
    elif pulse <= 110:
        pulse_pts = 1
    elif pulse <= 130:
        pulse_pts = 2
    else:
        pulse_pts = 3

    consciousness_pts = 0 if v["consciousness"] == "alert" else 3

    temp = v["temperature"]
    if temp <= 35.0:
        temp_pts = 3
    elif temp <= 36.0:
        temp_pts = 1
    elif temp <= 38.0:
        temp_pts = 0
    elif temp <= 39.0:
        temp_pts = 1
    else:
        temp_pts = 2

    total = rr_pts + spo2_pts + oxygen_pts + sbp_pts + pulse_pts + consciousness_pts + temp_pts
    single_three = 3 in (rr_pts, spo2_pts, sbp_pts, pulse_pts, consciousness_pts, temp_pts)
    if total >= 7:
        interpretation = "7 or more: high risk. Start the emergency response and senior review immediately."
        severity = "critical"
    elif total >= 5 or single_three:
        interpretation = "Score 5-6 or any single parameter scoring 3: urgent senior review and escalation."
        severity = "high"
    else:
        interpretation = "Low-risk range. Continue routine monitoring and reassess if the clinical picture changes."
        severity = "low"
    return _result(
        total,
        "points",
        interpretation,
        severity,
        details=[
            {"label": "Respiratory rate", "value": rr_pts},
            {"label": "SpO2", "value": spo2_pts},
            {"label": "Supplemental oxygen", "value": oxygen_pts},
            {"label": "Systolic BP", "value": sbp_pts},
            {"label": "Pulse", "value": pulse_pts},
            {"label": "Consciousness", "value": consciousness_pts},
            {"label": "Temperature", "value": temp_pts},
        ],
        warnings=[
            "NEWS2 is a track-and-trigger aid, not a diagnosis. Any single 3 or a rising score needs action.",
            "Use the local modified scale for hypercapnic respiratory failure if applicable.",
        ],
    )


def _calc_padua_vte(v: dict[str, Any]) -> dict[str, Any]:
    score = 0
    details = []
    for key, label, points in (
        ("active_cancer", "Active cancer", 3),
        ("prior_vte", "Previous VTE", 3),
        ("reduced_mobility", "Reduced mobility", 3),
        ("thrombophilia", "Known thrombophilia", 3),
        ("recent_trauma_surgery", "Recent trauma or surgery", 2),
        ("age_over_70", "Age 70 or older", 1),
        ("heart_resp_failure", "Heart or respiratory failure", 1),
        ("acute_mi_stroke", "Acute myocardial infarction or stroke", 1),
        ("acute_infection", "Acute infection or rheumatological disorder", 1),
        ("bmi_over_30", "BMI 30 or above", 1),
        ("hormonal_treatment", "Ongoing hormonal treatment", 1),
    ):
        if v.get(key):
            score += points
            details.append({"label": label, "value": f"+{points}"})
    if score >= 4:
        interpretation = "4 or more: high VTE risk. Review pharmacological and mechanical prophylaxis."
        severity = "high"
    elif score >= 2:
        interpretation = "2-3: moderate VTE risk. Review prophylaxis against bleeding risk."
        severity = "moderate"
    else:
        interpretation = "0-1: low VTE risk. Encourage mobilisation and reassess if the clinical picture changes."
        severity = "low"
    return _result(
        score,
        "points",
        interpretation,
        severity,
        details=details,
        warnings=["Balance VTE risk against bleeding risk; dose-adjust prophylaxis for renal function and weight."],
    )


def _calc_child_pugh(v: dict[str, Any]) -> dict[str, Any]:
    bilirubin = int(v["bilirubin"])
    albumin = int(v["albumin"])
    inr = int(v["inr"])
    ascites = int(v["ascites"])
    encephalopathy = int(v["encephalopathy"])
    score = bilirubin + albumin + inr + ascites + encephalopathy
    if score <= 6:
        grade, severity = "A", "low"
        interpretation = "Child-Pugh A: compensated disease. Still reassess renal function, sodium and infection."
    elif score <= 9:
        grade, severity = "B", "high"
        interpretation = "Child-Pugh B: significant impairment. Review precipitants and medication doses."
    else:
        grade, severity = "C", "critical"
        interpretation = "Child-Pugh C: decompensated disease. Urgent specialist/hepatology input."
    return _result(
        score,
        "points",
        interpretation,
        severity,
        details=[{"label": "Child-Pugh grade", "value": grade}],
        warnings=["Child-Pugh uses subjective ascites and encephalopathy grading; it is not a transplant allocation score."],
    )


def _calc_4ts(v: dict[str, Any]) -> dict[str, Any]:
    score = int(v["thrombocytopenia"]) + int(v["timing"]) + int(v["thrombosis"]) + int(v["other_causes"])
    if score >= 6:
        interpretation = "6 or more: high probability of heparin-induced thrombocytopenia. Stop heparin and seek urgent haematology advice."
        severity = "critical"
    elif score >= 4:
        interpretation = "4-5: intermediate probability. Review heparin exposure and request HIT testing."
        severity = "high"
    else:
        interpretation = "3 or less: low probability. HIT is unlikely, but reconsider if the platelet count continues to fall."
        severity = "low"
    return _result(
        score,
        "points",
        interpretation,
        severity,
        details=[{"label": "4Ts total", "value": score}],
        warnings=[
            "Do not wait for laboratory confirmation before stopping heparin when HIT is strongly suspected.",
            "Platelet transfusion is generally avoided unless bleeding or a procedure requires it.",
        ],
    )


def _calc_perc(v: dict[str, Any]) -> dict[str, Any]:
    items = (
        ("age_over_50", "Age 50 or older"),
        ("hr_over_100", "Heart rate above 100/min"),
        ("spo2_under_95", "SpO2 below 95%"),
        ("unilateral_leg_swelling", "Unilateral leg swelling"),
        ("hemoptysis", "Haemoptysis"),
        ("recent_surgery_trauma", "Recent surgery or trauma"),
        ("prior_pe_dvt", "Previous PE or DVT"),
        ("estrogen_use", "Oestrogen use"),
    )
    positive = [label for key, label in items if v.get(key)]
    value = f"Positive ({len(positive)}/8)" if positive else "Negative (0/8)"
    if positive:
        interpretation = "PERC positive. PE cannot be excluded by the rule; proceed with the local diagnostic pathway."
        severity = "high"
    else:
        interpretation = "PERC negative. In a genuinely low pretest-probability patient, PE can be ruled out without D-dimer."
        severity = "low"
    return _result(
        value,
        "PERC",
        interpretation,
        severity,
        details=[{"label": "Positive criteria", "value": ", ".join(positive) if positive else "None"}],
        warnings=[
            "PERC is only for low pretest probability. Do not use it in pregnancy, unstable patients or high clinical suspicion.",
        ],
    )


def _calc_nihss(v: dict[str, Any]) -> dict[str, Any]:
    keys = (
        "consciousness",
        "questions",
        "commands",
        "gaze",
        "visual_fields",
        "facial_palsy",
        "left_arm",
        "right_arm",
        "left_leg",
        "right_leg",
        "ataxia",
        "sensory",
        "language",
        "dysarthria",
        "extinction",
    )
    total = sum(int(v[key]) for key in keys)
    if total == 0:
        interpretation = "No measurable deficit on this scale. If symptoms are present, document them separately."
        severity = "low"
    elif total <= 4:
        interpretation = "Minor stroke range. Still assess eligibility for reperfusion and the stroke unit pathway."
        severity = "moderate"
    elif total <= 15:
        interpretation = "Moderate stroke range. Urgent stroke-team review and reperfusion assessment."
        severity = "high"
    elif total <= 20:
        interpretation = "Moderate-severe stroke range. Urgent reperfusion and critical-care assessment."
        severity = "critical"
    else:
        interpretation = "Severe stroke range. Urgent reperfusion, airway and critical-care assessment."
        severity = "critical"
    return _result(
        total,
        "/ 42",
        interpretation,
        severity,
        details=[{"label": "NIHSS total", "value": total}],
        warnings=[
            "Score what the patient actually does. Untestable items are scored 0 except where the scale says otherwise.",
            "NIHSS under-weights posterior-circulation and small-vessel deficits.",
        ],
    )


def _calc_abcd2(v: dict[str, Any]) -> dict[str, Any]:
    clinical = int(v["clinical"])
    duration = int(v["duration"])
    score = (
        (1 if v.get("age_over_60") else 0)
        + (1 if v.get("bp_over_140_90") else 0)
        + clinical
        + duration
        + (1 if v.get("diabetes") else 0)
    )
    if score >= 6:
        interpretation = "6-7: high early stroke risk. Urgent specialist assessment and investigation."
        severity = "critical"
    elif score >= 4:
        interpretation = "4-5: moderate early stroke risk. Prompt specialist assessment."
        severity = "high"
    else:
        interpretation = "0-3: lower early stroke risk. Still complete the TIA/stroke workup."
        severity = "moderate"
    return _result(
        score,
        "points",
        interpretation,
        severity,
        details=[{"label": "ABCD2 total", "value": score}],
        warnings=["ABCD2 supports risk stratification but does not replace urgent TIA clinic assessment and imaging."],
    )


def _calc_hunt_hess(v: dict[str, Any]) -> dict[str, Any]:
    grade = int(v["grade"])
    labels = {
        1: "Asymptomatic or mild headache with slight nuchal rigidity",
        2: "Moderate to severe headache, nuchal rigidity, no focal deficit",
        3: "Drowsiness, confusion or mild focal deficit",
        4: "Stupor, moderate to severe hemiparesis",
        5: "Deep coma, decerebrate posturing",
    }
    severity = {1: "low", 2: "moderate", 3: "high", 4: "critical", 5: "critical"}[grade]
    return _result(
        grade,
        "Hunt-Hess grade",
        f"Grade {grade}: {labels[grade]}. Urgent neurosurgical/neurocritical care involvement.",
        severity,
        details=[{"label": "Description", "value": labels[grade]}],
        warnings=["Hunt-Hess is a clinical grading scale; it does not replace CT, lumbar puncture or angiography decisions."],
    )


def _calc_serum_osmolality(v: dict[str, Any]) -> dict[str, Any]:
    osmolality = 2 * v["sodium"] + v["glucose_mg_dl"] / 18.0 + v["bun_mg_dl"] / 2.8
    if osmolality < 275:
        interpretation = "Below 275 mOsm/kg: hypo-osmolar. Interpret with volume status and glucose."
        severity = "moderate"
    elif osmolality <= 295:
        interpretation = "275-295 mOsm/kg: usual calculated range."
        severity = "low"
    else:
        interpretation = "Above 295 mOsm/kg: hyperosmolar. Look for dehydration, hyperglycaemia, uraemia or toxins."
        severity = "high"
    return _result(
        round(osmolality, 1),
        "mOsm/kg",
        interpretation,
        severity,
        details=[{"label": "Formula", "value": "2 x Na + glucose/18 + BUN/2.8"}],
        warnings=["Calculated osmolality misses unmeasured osmoles. Measure osmolality when a toxic alcohol is suspected."],
    )


def _calc_osmolal_gap(v: dict[str, Any]) -> dict[str, Any]:
    calculated = 2 * v["sodium"] + v["glucose_mg_dl"] / 18.0 + v["bun_mg_dl"] / 2.8
    gap = v["measured_osmolality"] - calculated
    if gap > 10:
        interpretation = "Gap above 10: consider unmeasured osmoles such as toxic alcohols, glycols or ketones."
        severity = "critical"
    elif gap < -10:
        interpretation = "Negative gap: check units and measurement timing; a large negative gap is unusual."
        severity = "moderate"
    else:
        interpretation = "Gap within the usual range."
        severity = "low"
    return _result(
        round(gap, 1),
        "mOsm/kg",
        interpretation,
        severity,
        details=[{"label": "Calculated osmolality", "value": f"{round(calculated, 1)} mOsm/kg"}],
        warnings=["A normal osmolal gap does not exclude toxic ingestion; interpret with the history and anion gap."],
    )


def _calc_free_water_deficit(v: dict[str, Any]) -> dict[str, Any]:
    factor = _tbw_factor(v["sex"], v.get("age"))
    deficit_l = factor * v["weight_kg"] * (v["sodium"] / 140.0 - 1.0)
    deficit_l = max(0.0, deficit_l)
    if v["sodium"] >= 155:
        severity = "critical"
    elif v["sodium"] >= 150:
        severity = "high"
    elif v["sodium"] > 145:
        severity = "moderate"
    else:
        severity = "low"
    return _result(
        round(deficit_l, 2),
        "L",
        "Estimated free-water deficit. Replace slowly and recheck sodium frequently; the estimate is a starting point.",
        severity,
        details=[{"label": "Total body water factor", "value": factor}],
        warnings=[
            "Rapid correction of hypernatraemia can cause cerebral oedema.",
            "Account for ongoing losses and do not subtract the deficit from maintenance fluids blindly.",
        ],
    )


def _calc_adrogue_madias(v: dict[str, Any]) -> dict[str, Any]:
    factor = _tbw_factor(v["sex"], v.get("age"))
    tbw = factor * v["weight_kg"]
    infusate = float(v["infusate_na"])
    change = (infusate - v["sodium"]) / (tbw + 1.0)
    if abs(change) >= 8:
        severity = "critical"
    elif abs(change) >= 4:
        severity = "high"
    elif abs(change) >= 2:
        severity = "moderate"
    else:
        severity = "low"
    direction = "raises" if change > 0 else "lowers" if change < 0 else "does not change"
    return _result(
        round(change, 2),
        "mmol/L per L",
        f"Each litre of this infusate {direction} serum sodium by about {abs(round(change, 2))} mmol/L. Recheck frequently.",
        severity,
        details=[{"label": "Estimated total body water", "value": f"{round(tbw, 1)} L"}],
        warnings=[
            "Adrogue-Madias ignores ongoing losses and osmotic demyelination risk.",
            "Correct chronic hyponatraemia slowly per the local protocol.",
        ],
    )


def _calc_rule_of_nines(v: dict[str, Any]) -> dict[str, Any]:
    regions = (
        ("head", "Head and neck"),
        ("trunk_front", "Anterior trunk"),
        ("trunk_back", "Posterior trunk"),
        ("right_arm", "Right arm"),
        ("left_arm", "Left arm"),
        ("right_leg", "Right leg"),
        ("left_leg", "Left leg"),
        ("perineum", "Perineum"),
    )
    total = 0.0
    details = []
    for key, label in regions:
        value = float(v.get(key) or 0)
        total += value
        if value:
            details.append({"label": label, "value": f"{value:g}%"})
    total = min(100.0, total)
    if total >= 20:
        severity = "critical"
    elif total >= 10:
        severity = "high"
    elif total > 0:
        severity = "moderate"
    else:
        severity = "low"
    return _result(
        round(total, 1),
        "% TBSA",
        "Rule of Nines estimate of burn surface area. Use Lund-Browder for children and confirm with the burn team.",
        severity,
        details=details,
        warnings=[
            "Rule of Nines overestimates burns in children and underestimates irregular or circumferential burns.",
            "Do not use burn percentage alone to decide fluids; titrate to perfusion and urine output.",
        ],
    )


def _calc_map(v: dict[str, Any]) -> dict[str, Any]:
    value = (v["systolic_bp"] + 2 * v["diastolic_bp"]) / 3.0
    if value < 60:
        interpretation = "Below 60 mmHg: inadequate organ perfusion pressure. Urgent assessment and escalation."
        severity = "critical"
    elif value < 65:
        interpretation = "60-64 mmHg: below the usual target. Review volume status, vasopressors and causes."
        severity = "high"
    elif value <= 100:
        interpretation = "65-100 mmHg: usual acceptable range in most adults; interpret with the clinical context."
        severity = "low"
    else:
        interpretation = "Above 100 mmHg: high. Check for hypertension and verify the cuff and waveform."
        severity = "moderate"
    return _result(
        round(value, 1),
        "mmHg",
        interpretation,
        severity,
        details=[{"label": "Formula", "value": "(SBP + 2 x DBP) / 3"}],
        warnings=["A cuff-derived MAP is unreliable in arrhythmia or with a poorly fitting cuff."],
    )


def _calc_shock_index(v: dict[str, Any]) -> dict[str, Any]:
    value = v["heart_rate"] / v["systolic_bp"]
    if value >= 1.0:
        interpretation = "1.0 or above: markedly abnormal. Treat as shock until proven otherwise."
        severity = "critical"
    elif value >= 0.9:
        interpretation = "0.9-1.0: abnormal. Reassess perfusion, lactate and volume status."
        severity = "high"
    elif value >= 0.7:
        interpretation = "0.7-0.9: borderline. Interpret with symptoms, lactate and the trend."
        severity = "moderate"
    else:
        interpretation = "Below 0.7: usual range in a resting adult."
        severity = "low"
    return _result(
        round(value, 2),
        "ratio",
        interpretation,
        severity,
        details=[{"label": "Formula", "value": "heart rate / systolic BP"}],
        warnings=["Beta-blockers, pacemakers and pregnancy alter the shock index."],
    )


def _calc_aa_gradient(v: dict[str, Any]) -> dict[str, Any]:
    pao2_alveolar = v["fio2"] * (760.0 - 47.0) - (v["paco2"] / 0.8)
    gradient = pao2_alveolar - v["pao2"]
    expected = v.get("age")
    if expected is not None:
        expected_limit = expected / 4.0 + 4.0
        elevated = gradient > expected_limit
        expected_text = f"Age-adjusted upper limit about {round(expected_limit, 1)} mmHg."
    else:
        elevated = gradient > 20
        expected_text = "Typical upper limit about 20 mmHg."
    if elevated:
        interpretation = f"Elevated A-a gradient. {expected_text} Consider V/Q mismatch, shunt or diffusion impairment."
        severity = "high"
    else:
        interpretation = f"A-a gradient within the expected range. {expected_text}"
        severity = "low"
    return _result(
        round(gradient, 1),
        "mmHg",
        interpretation,
        severity,
        details=[
            {"label": "Alveolar PO2", "value": f"{round(pao2_alveolar, 1)} mmHg"},
            {"label": "Formula", "value": "PAO2 - PaO2, where PAO2 = FiO2 x (760 - 47) - PaCO2/0.8"},
        ],
        warnings=["Assumes sea-level barometric pressure and a respiratory quotient of 0.8."],
    )


def _calc_pafi(v: dict[str, Any]) -> dict[str, Any]:
    value = v["pao2"] / v["fio2"]
    if value <= 200:
        interpretation = "200 or below: severe impairment. Consider ARDS criteria and critical-care escalation."
        severity = "critical"
    elif value <= 300:
        interpretation = "201-300: moderate impairment. Review oxygen targets, PEEP and the underlying cause."
        severity = "high"
    elif value <= 400:
        interpretation = "301-400: mild impairment."
        severity = "moderate"
    else:
        interpretation = "Above 400: preserved oxygenation."
        severity = "low"
    return _result(
        round(value, 1),
        "mmHg",
        interpretation,
        severity,
        details=[{"label": "Formula", "value": "PaO2 / FiO2"}],
        warnings=["The Berlin ARDS definition requires PEEP of at least 5 cmH2O and a compatible clinical picture."],
    )


def _calc_rox(v: dict[str, Any]) -> dict[str, Any]:
    value = (v["spo2"] / v["fio2"]) / v["respiratory_rate"]
    if value >= 4.88:
        interpretation = "4.88 or above: lower risk of high-flow nasal cannula failure; reassess regularly."
        severity = "low"
    elif value >= 3.85:
        interpretation = "3.85-4.88: intermediate. Reassess within 2-12 hours and escalate early if worsening."
        severity = "moderate"
    else:
        interpretation = "Below 3.85: higher risk of high-flow failure. Senior/critical-care review."
        severity = "high"
    return _result(
        round(value, 2),
        "ROX",
        interpretation,
        severity,
        details=[{"label": "Formula", "value": "(SpO2 / FiO2) / respiratory rate"}],
        warnings=["ROX is validated mainly for acute hypoxaemic respiratory failure on high-flow nasal cannula."],
    )


def _calc_anc(v: dict[str, Any]) -> dict[str, Any]:
    value = v["wbc"] * (v["neutrophils_percent"] + v["bands_percent"]) / 100.0
    if value >= 1.5:
        interpretation = "1.5 x 10^9/L or above: not neutropenic by the usual threshold."
        severity = "low"
    elif value >= 1.0:
        interpretation = "1.0-1.5 x 10^9/L: mild neutropenia. Review drugs and monitoring."
        severity = "moderate"
    elif value >= 0.5:
        interpretation = "0.5-1.0 x 10^9/L: moderate neutropenia. Seek haematology advice and review fever risk."
        severity = "high"
    else:
        interpretation = "Below 0.5 x 10^9/L: severe neutropenia. Urgent haematology review and febrile neutropenia precautions."
        severity = "critical"
    return _result(
        round(value, 2),
        "x 10^9/L",
        interpretation,
        severity,
        details=[{"label": "Formula", "value": "WBC x (neutrophils % + bands %) / 100"}],
        warnings=["The differential must be from the same sample and validated by the laboratory."],
    )


def _calc_sofa(v: dict[str, Any]) -> dict[str, Any]:
    keys = ("respiration", "coagulation", "liver", "cardiovascular", "cns", "renal")
    total = sum(int(v[key]) for key in keys)
    if total >= 6:
        interpretation = "6 or more: high organ dysfunction. Critical-care review and treat the underlying cause."
        severity = "critical"
    elif total >= 4:
        interpretation = "4-5: significant organ dysfunction. Escalate care and reassess frequently."
        severity = "high"
    elif total >= 2:
        interpretation = "2-3: organ dysfunction present. Reassess and investigate the cause."
        severity = "moderate"
    else:
        interpretation = "0-1: low SOFA score. A score of 0 does not exclude serious infection."
        severity = "low"
    return _result(
        total,
        "/ 24",
        interpretation,
        severity,
        details=[
            {"label": "Respiration", "value": int(v["respiration"])},
            {"label": "Coagulation", "value": int(v["coagulation"])},
            {"label": "Liver", "value": int(v["liver"])},
            {"label": "Cardiovascular", "value": int(v["cardiovascular"])},
            {"label": "CNS", "value": int(v["cns"])},
            {"label": "Renal", "value": int(v["renal"])},
        ],
        warnings=["SOFA is a severity score, not a screening test. A change of 2 or more supports organ dysfunction."],
    )


def _calc_rts(v: dict[str, Any]) -> dict[str, Any]:
    value = 0.9368 * int(v["gcs"]) + 0.7326 * int(v["systolic_bp"]) + 0.2908 * int(v["respiratory_rate"])
    if value >= 7.0:
        severity = "low"
        interpretation = "Near-normal revised trauma score."
    elif value >= 5.0:
        severity = "high"
        interpretation = "Reduced revised trauma score. Major trauma team and critical-care assessment."
    else:
        severity = "critical"
        interpretation = "Low revised trauma score. Severe physiological derangement; urgent resuscitation."
    return _result(
        round(value, 4),
        "RTS",
        interpretation,
        severity,
        details=[{"label": "Formula", "value": "0.9368 x GCS + 0.7326 x SBP + 0.2908 x RR"}],
        warnings=["RTS uses coded values, not raw measurements. Confirm the coding against the trauma chart."],
    )


def _calc_gbs(v: dict[str, Any]) -> dict[str, Any]:
    bun = v["bun_mmol_l"]
    if bun >= 25:
        bun_pts = 6
    elif bun >= 10:
        bun_pts = 4
    elif bun >= 8:
        bun_pts = 3
    elif bun >= 6.5:
        bun_pts = 2
    else:
        bun_pts = 0
    hb = v["hemoglobin_g_dl"]
    female = v["sex"] == "female"
    if hb < 10:
        hb_pts = 6
    elif female:
        hb_pts = 1 if hb < 12 else 0
    elif hb < 12:
        hb_pts = 3
    elif hb < 13:
        hb_pts = 1
    else:
        hb_pts = 0
    sbp = v["systolic_bp"]
    if sbp < 90:
        sbp_pts = 3
    elif sbp < 100:
        sbp_pts = 2
    elif sbp < 110:
        sbp_pts = 1
    else:
        sbp_pts = 0
    hr_pts = 1 if v["heart_rate"] >= 100 else 0
    melena = 1 if v.get("melena") else 0
    syncope = 2 if v.get("syncope") else 0
    hepatic = 2 if v.get("hepatic_disease") else 0
    cardiac = 2 if v.get("cardiac_failure") else 0
    score = bun_pts + hb_pts + sbp_pts + hr_pts + melena + syncope + hepatic + cardiac
    if score >= 6:
        interpretation = "6 or more: high risk. Urgent resuscitation, endoscopy and admission."
        severity = "critical"
    elif score >= 2:
        interpretation = "2-5: moderate risk. Consider admission and early endoscopy."
        severity = "high"
    else:
        interpretation = "0-1: low risk. Some pathways allow outpatient endoscopy if social and clinical factors are safe."
        severity = "moderate"
    return _result(
        score,
        "points",
        interpretation,
        severity,
        details=[
            {"label": "Urea", "value": bun_pts},
            {"label": "Haemoglobin", "value": hb_pts},
            {"label": "Systolic BP", "value": sbp_pts},
            {"label": "Heart rate", "value": hr_pts},
            {"label": "Melena", "value": melena},
            {"label": "Syncope", "value": syncope},
            {"label": "Hepatic disease", "value": hepatic},
            {"label": "Cardiac failure", "value": cardiac},
        ],
        warnings=["Glasgow-Blatchford predicts need for intervention; it does not replace clinical judgement about instability."],
    )


def _calc_bishop(v: dict[str, Any]) -> dict[str, Any]:
    total = (
        int(v["dilation"])
        + int(v["effacement"])
        + int(v["station"])
        + int(v["consistency"])
        + int(v["position"])
    )
    if total >= 8:
        interpretation = "8 or more: favourable cervix for induction."
        severity = "low"
    elif total >= 6:
        interpretation = "6-7: intermediate cervix. Discuss induction method with obstetrics."
        severity = "moderate"
    else:
        interpretation = "5 or less: unfavourable cervix. Consider cervical ripening per the local pathway."
        severity = "high"
    return _result(
        total,
        "/ 13",
        interpretation,
        severity,
        details=[{"label": "Bishop total", "value": total}],
        warnings=["Bishop score is one input to induction planning; parity, fetal status and maternal condition also matter."],
    )


CALCULATORS: dict[str, dict[str, Any]] = {
    "bmi": {
        "code": "bmi",
        "name": "Body mass index (BMI)",
        "category": "anthropometry",
        "description": "Adult BMI from weight and height.",
        "reference": "WHO adult BMI categories",
        "result_label": "BMI",
        "result_unit": "kg/m²",
        "fields": [
            {"key": "weight_kg", "label": "Weight (kg)", "type": "number", "min": 1, "max": 400, "step": 0.1},
            {"key": "height_cm", "label": "Height (cm)", "type": "number", "min": 50, "max": 250, "step": 0.1},
        ],
        "compute": _calc_bmi,
    },
    "bsa": {
        "code": "bsa",
        "name": "Body surface area (Mosteller)",
        "category": "anthropometry",
        "description": "Mosteller BSA from weight and height.",
        "reference": "Mosteller formula",
        "result_label": "BSA",
        "result_unit": "m²",
        "fields": [
            {"key": "weight_kg", "label": "Weight (kg)", "type": "number", "min": 1, "max": 400, "step": 0.1},
            {"key": "height_cm", "label": "Height (cm)", "type": "number", "min": 50, "max": 250, "step": 0.1},
        ],
        "compute": _calc_bsa,
    },
    "egfr_ckd_epi_2021": {
        "code": "egfr_ckd_epi_2021",
        "name": "eGFR (CKD-EPI 2021)",
        "category": "renal",
        "description": "Race-free estimated GFR for adults.",
        "reference": "CKD-EPI 2021 creatinine equation",
        "result_label": "eGFR",
        "result_unit": "mL/min/1.73m²",
        "fields": [
            {"key": "creatinine_mg_dl", "label": "Creatinine (mg/dL)", "type": "number", "min": 0.2, "max": 20, "step": 0.01},
            {"key": "age", "label": "Age (years)", "type": "number", "min": 18, "max": 120, "integer": True},
            {"key": "sex", "label": "Sex", "type": "select", "options": [{"value": "male", "label": "Male"}, {"value": "female", "label": "Female"}]},
        ],
        "compute": _calc_egfr,
    },
    "cockcroft_gault": {
        "code": "cockcroft_gault",
        "name": "Creatinine clearance (Cockcroft-Gault)",
        "category": "renal",
        "description": "Estimated creatinine clearance for drug dosing.",
        "reference": "Cockcroft-Gault equation",
        "result_label": "CrCl",
        "result_unit": "mL/min",
        "fields": [
            {"key": "age", "label": "Age (years)", "type": "number", "min": 18, "max": 120, "integer": True},
            {"key": "weight_kg", "label": "Weight (kg)", "type": "number", "min": 1, "max": 400, "step": 0.1},
            {"key": "creatinine_mg_dl", "label": "Creatinine (mg/dL)", "type": "number", "min": 0.2, "max": 20, "step": 0.01},
            {"key": "sex", "label": "Sex", "type": "select", "options": [{"value": "male", "label": "Male"}, {"value": "female", "label": "Female"}]},
        ],
        "compute": _calc_cockcroft_gault,
    },
    "curb65": {
        "code": "curb65",
        "name": "CURB-65 pneumonia severity",
        "category": "risk",
        "description": "Five-item severity score for community-acquired pneumonia.",
        "reference": "CURB-65",
        "result_label": "CURB-65",
        "result_unit": "points",
        "fields": [
            {"key": "confusion", "label": "New confusion", "type": "bool"},
            {"key": "urea_mmol_l", "label": "Urea (mmol/L)", "type": "number", "min": 0.5, "max": 60, "step": 0.1},
            {"key": "respiratory_rate", "label": "Respiratory rate (/min)", "type": "number", "min": 4, "max": 80, "integer": True},
            {"key": "systolic_bp", "label": "Systolic BP (mmHg)", "type": "number", "min": 40, "max": 300, "integer": True},
            {"key": "diastolic_bp", "label": "Diastolic BP (mmHg)", "type": "number", "min": 20, "max": 200, "integer": True},
            {"key": "age", "label": "Age (years)", "type": "number", "min": 18, "max": 120, "integer": True},
        ],
        "compute": _calc_curb65,
    },
    "qsofa": {
        "code": "qsofa",
        "name": "qSOFA",
        "category": "risk",
        "description": "Three-item screen for poor outcome in suspected infection.",
        "reference": "Sepsis-3 qSOFA",
        "result_label": "qSOFA",
        "result_unit": "points",
        "fields": [
            {"key": "respiratory_rate", "label": "Respiratory rate (/min)", "type": "number", "min": 4, "max": 80, "integer": True},
            {"key": "systolic_bp", "label": "Systolic BP (mmHg)", "type": "number", "min": 40, "max": 300, "integer": True},
            {"key": "altered_mentation", "label": "Altered mentation", "type": "bool"},
        ],
        "compute": _calc_qsofa,
    },
    "gcs": {
        "code": "gcs",
        "name": "Glasgow Coma Scale",
        "category": "neuro",
        "description": "Eye, verbal and motor components with total.",
        "reference": "Glasgow Coma Scale",
        "result_label": "GCS",
        "result_unit": "/ 15",
        "fields": [
            {
                "key": "eye",
                "label": "Eye opening",
                "type": "select",
                "options": [
                    {"value": "4", "label": "4 — Spontaneous"},
                    {"value": "3", "label": "3 — To sound"},
                    {"value": "2", "label": "2 — To pressure"},
                    {"value": "1", "label": "1 — None"},
                ],
            },
            {
                "key": "verbal",
                "label": "Verbal response",
                "type": "select",
                "options": [
                    {"value": "5", "label": "5 — Orientated"},
                    {"value": "4", "label": "4 — Confused"},
                    {"value": "3", "label": "3 — Inappropriate words"},
                    {"value": "2", "label": "2 — Incomprehensible sounds"},
                    {"value": "1", "label": "1 — None"},
                ],
            },
            {
                "key": "motor",
                "label": "Motor response",
                "type": "select",
                "options": [
                    {"value": "6", "label": "6 — Obeys commands"},
                    {"value": "5", "label": "5 — Localises"},
                    {"value": "4", "label": "4 — Normal flexion"},
                    {"value": "3", "label": "3 — Abnormal flexion"},
                    {"value": "2", "label": "2 — Extension"},
                    {"value": "1", "label": "1 — None"},
                ],
            },
        ],
        "compute": _calc_gcs,
    },
    "wells_dvt": {
        "code": "wells_dvt",
        "name": "Wells score for DVT",
        "category": "risk",
        "description": "Clinical probability of deep-vein thrombosis.",
        "reference": "Wells DVT score",
        "result_label": "Wells DVT",
        "result_unit": "points",
        "fields": [
            {"key": "active_cancer", "label": "Active cancer", "type": "bool"},
            {"key": "paralysis", "label": "Paralysis, paresis, or recent cast", "type": "bool"},
            {"key": "bedridden", "label": "Bedridden > 3 days or major surgery within 12 weeks", "type": "bool"},
            {"key": "tenderness", "label": "Localised tenderness along deep veins", "type": "bool"},
            {"key": "leg_swollen", "label": "Entire leg swollen", "type": "bool"},
            {"key": "calf_swelling", "label": "Calf swelling ≥ 3 cm vs other leg", "type": "bool"},
            {"key": "pitting_edema", "label": "Pitting oedema", "type": "bool"},
            {"key": "collateral_veins", "label": "Collateral superficial veins", "type": "bool"},
            {"key": "previous_dvt", "label": "Previous DVT", "type": "bool"},
            {"key": "alternative_diagnosis", "label": "Alternative diagnosis at least as likely", "type": "bool"},
        ],
        "compute": _calc_wells_dvt,
    },
    "cha2ds2_vasc": {
        "code": "cha2ds2_vasc",
        "name": "CHA₂DS₂-VASc",
        "category": "cardiac",
        "description": "Stroke-risk score in non-valvular atrial fibrillation.",
        "reference": "CHA₂DS₂-VASc",
        "result_label": "CHA₂DS₂-VASc",
        "result_unit": "points",
        "fields": [
            {"key": "heart_failure", "label": "Congestive heart failure", "type": "bool"},
            {"key": "hypertension", "label": "Hypertension", "type": "bool"},
            {"key": "age", "label": "Age (years)", "type": "number", "min": 18, "max": 120, "integer": True},
            {"key": "diabetes", "label": "Diabetes", "type": "bool"},
            {"key": "stroke", "label": "Stroke / TIA / thromboembolism", "type": "bool"},
            {"key": "vascular_disease", "label": "Vascular disease", "type": "bool"},
            {"key": "female", "label": "Female sex", "type": "bool"},
        ],
        "compute": _calc_cha2ds2_vasc,
    },
    "has_bled": {
        "code": "has_bled",
        "name": "HAS-BLED",
        "category": "cardiac",
        "description": "Bleeding-risk score for anticoagulation review.",
        "reference": "HAS-BLED",
        "result_label": "HAS-BLED",
        "result_unit": "points",
        "fields": [
            {"key": "hypertension", "label": "Uncontrolled hypertension", "type": "bool"},
            {"key": "renal", "label": "Abnormal renal function", "type": "bool"},
            {"key": "liver", "label": "Abnormal liver function", "type": "bool"},
            {"key": "stroke", "label": "Prior stroke", "type": "bool"},
            {"key": "bleeding", "label": "Prior major bleeding or predisposition", "type": "bool"},
            {"key": "labile_inr", "label": "Labile INR", "type": "bool"},
            {"key": "elderly", "label": "Age > 65", "type": "bool"},
            {"key": "drugs", "label": "Drugs predisposing to bleeding", "type": "bool"},
            {"key": "alcohol", "label": "Alcohol excess", "type": "bool"},
        ],
        "compute": _calc_has_bled,
    },
    "anion_gap": {
        "code": "anion_gap",
        "name": "Anion gap",
        "category": "electrolytes",
        "description": "Serum anion gap with optional albumin correction.",
        "reference": "Anion gap = Na − (Cl + HCO₃)",
        "result_label": "Anion gap",
        "result_unit": "mmol/L",
        "fields": [
            {"key": "sodium", "label": "Sodium (mmol/L)", "type": "number", "min": 80, "max": 200, "step": 0.1},
            {"key": "chloride", "label": "Chloride (mmol/L)", "type": "number", "min": 50, "max": 200, "step": 0.1},
            {"key": "bicarbonate", "label": "Bicarbonate (mmol/L)", "type": "number", "min": 2, "max": 50, "step": 0.1},
            {"key": "albumin_g_dl", "label": "Albumin (g/dL, optional)", "type": "number", "min": 0.5, "max": 6, "step": 0.1, "required": False},
        ],
        "compute": _calc_anion_gap,
    },
    "corrected_sodium": {
        "code": "corrected_sodium",
        "name": "Corrected sodium",
        "category": "electrolytes",
        "description": "Sodium corrected for hyperglycaemia.",
        "reference": "Na + 1.6 × ((glucose − 100) / 100)",
        "result_label": "Corrected sodium",
        "result_unit": "mmol/L",
        "fields": [
            {"key": "sodium", "label": "Measured sodium (mmol/L)", "type": "number", "min": 80, "max": 200, "step": 0.1},
            {"key": "glucose_mg_dl", "label": "Glucose (mg/dL)", "type": "number", "min": 20, "max": 2000, "step": 1},
        ],
        "compute": _calc_corrected_sodium,
    },
    "corrected_calcium": {
        "code": "corrected_calcium",
        "name": "Corrected calcium",
        "category": "electrolytes",
        "description": "Calcium corrected for albumin.",
        "reference": "Ca + 0.8 × (4.0 − albumin)",
        "result_label": "Corrected calcium",
        "result_unit": "mg/dL",
        "fields": [
            {"key": "calcium_mg_dl", "label": "Measured calcium (mg/dL)", "type": "number", "min": 2, "max": 20, "step": 0.01},
            {"key": "albumin_g_dl", "label": "Albumin (g/dL)", "type": "number", "min": 0.5, "max": 6, "step": 0.1},
        ],
        "compute": _calc_corrected_calcium,
    },
    "maintenance_fluids": {
        "code": "maintenance_fluids",
        "name": "Maintenance fluids (Holliday-Segar)",
        "category": "fluids",
        "description": "Hourly and daily maintenance fluid estimate.",
        "reference": "4-2-1 rule",
        "result_label": "Maintenance rate",
        "result_unit": "mL/hour",
        "fields": [
            {"key": "weight_kg", "label": "Weight (kg)", "type": "number", "min": 0.5, "max": 300, "step": 0.1},
        ],
        "compute": _calc_maintenance_fluids,
    },
    "parkland_burns": {
        "code": "parkland_burns",
        "name": "Parkland burn fluids",
        "category": "fluids",
        "description": "Adult crystalloid estimate for burn resuscitation.",
        "reference": "Parkland formula",
        "result_label": "24-hour volume",
        "result_unit": "mL",
        "fields": [
            {"key": "weight_kg", "label": "Weight (kg)", "type": "number", "min": 1, "max": 300, "step": 0.1},
            {"key": "tbsa_percent", "label": "Burn TBSA (%)", "type": "number", "min": 1, "max": 100, "step": 0.5},
        ],
        "compute": _calc_parkland,
    },
    "ideal_body_weight": {
        "code": "ideal_body_weight",
        "name": "Ideal body weight (Devine)",
        "category": "anthropometry",
        "description": "Devine ideal body weight from height and sex.",
        "reference": "Devine formula",
        "result_label": "Ideal body weight",
        "result_unit": "kg",
        "fields": [
            {"key": "height_cm", "label": "Height (cm)", "type": "number", "min": 100, "max": 250, "step": 0.1},
            {"key": "sex", "label": "Sex", "type": "select", "options": [{"value": "male", "label": "Male"}, {"value": "female", "label": "Female"}]},
        ],
        "compute": _calc_ideal_body_weight,
    },
    "qtc_bazett": {
        "code": "qtc_bazett",
        "name": "QTc (Bazett)",
        "category": "cardiac",
        "description": "Rate-corrected QT interval.",
        "reference": "Bazett formula",
        "result_label": "QTc",
        "result_unit": "ms",
        "fields": [
            {"key": "qt_ms", "label": "QT interval (ms)", "type": "number", "min": 100, "max": 800, "step": 1},
            {"key": "heart_rate", "label": "Heart rate (/min)", "type": "number", "min": 20, "max": 250, "integer": True},
        ],
        "compute": _calc_qtc,
    },
    "adjusted_body_weight": {
        "code": "adjusted_body_weight",
        "name": "Adjusted body weight",
        "category": "anthropometry",
        "description": "Adjusted body weight for selected weight-based dosing in obesity.",
        "reference": "IBW + 0.4 x (actual - IBW)",
        "result_label": "Adjusted body weight",
        "result_unit": "kg",
        "fields": [
            {"key": "weight_kg", "label": "Actual weight (kg)", "type": "number", "min": 1, "max": 400, "step": 0.1},
            {"key": "height_cm", "label": "Height (cm)", "type": "number", "min": 100, "max": 250, "step": 0.1},
            {"key": "sex", "label": "Sex", "type": "select", "options": [{"value": "male", "label": "Male"}, {"value": "female", "label": "Female"}]},
        ],
        "compute": _calc_adjusted_body_weight,
    },
    "lean_body_weight": {
        "code": "lean_body_weight",
        "name": "Lean body weight (Boer)",
        "category": "anthropometry",
        "description": "Boer lean body weight estimate for selected drug dosing.",
        "reference": "Boer equation",
        "result_label": "Lean body weight",
        "result_unit": "kg",
        "fields": [
            {"key": "weight_kg", "label": "Weight (kg)", "type": "number", "min": 1, "max": 400, "step": 0.1},
            {"key": "height_cm", "label": "Height (cm)", "type": "number", "min": 100, "max": 250, "step": 0.1},
            {"key": "sex", "label": "Sex", "type": "select", "options": [{"value": "male", "label": "Male"}, {"value": "female", "label": "Female"}]},
        ],
        "compute": _calc_lean_body_weight,
    },
    "fena": {
        "code": "fena",
        "name": "Fractional excretion of sodium",
        "category": "renal",
        "description": "FEna from paired serum and urine electrolytes.",
        "reference": "(urine Na x serum Cr) / (serum Na x urine Cr) x 100",
        "result_label": "FEna",
        "result_unit": "%",
        "fields": [
            {"key": "urine_sodium", "label": "Urine sodium (mmol/L)", "type": "number", "min": 0, "max": 300, "step": 0.1},
            {"key": "serum_sodium", "label": "Serum sodium (mmol/L)", "type": "number", "min": 80, "max": 200, "step": 0.1},
            {"key": "urine_creatinine", "label": "Urine creatinine (mg/dL)", "type": "number", "min": 1, "max": 500, "step": 0.1},
            {"key": "serum_creatinine", "label": "Serum creatinine (mg/dL)", "type": "number", "min": 0.2, "max": 20, "step": 0.01},
        ],
        "compute": _calc_fena,
    },
    "kdigo_aki": {
        "code": "kdigo_aki",
        "name": "KDIGO AKI stage",
        "category": "renal",
        "description": "AKI stage from creatinine change and urine output.",
        "reference": "KDIGO 2012 AKI criteria",
        "result_label": "AKI stage",
        "result_unit": "stage",
        "fields": [
            {"key": "baseline_creatinine", "label": "Baseline creatinine (mg/dL)", "type": "number", "min": 0.2, "max": 20, "step": 0.01},
            {"key": "current_creatinine", "label": "Current creatinine (mg/dL)", "type": "number", "min": 0.2, "max": 20, "step": 0.01},
            {"key": "urine_output_ml_kg_h", "label": "Urine output (mL/kg/h, optional)", "type": "number", "min": 0, "max": 20, "step": 0.01, "required": False},
            {"key": "oliguria_hours", "label": "Duration of oliguria (hours, optional)", "type": "number", "min": 0, "max": 240, "integer": True, "required": False},
        ],
        "compute": _calc_kdigo_aki,
    },
    "urine_output_rate": {
        "code": "urine_output_rate",
        "name": "Urine output rate",
        "category": "renal",
        "description": "Weight-indexed urine output over a measured interval.",
        "reference": "mL/kg/hour",
        "result_label": "Urine output",
        "result_unit": "mL/kg/hour",
        "fields": [
            {"key": "total_ml", "label": "Total urine (mL)", "type": "number", "min": 0, "max": 20000, "step": 1},
            {"key": "weight_kg", "label": "Weight (kg)", "type": "number", "min": 1, "max": 400, "step": 0.1},
            {"key": "hours", "label": "Collection interval (hours)", "type": "number", "min": 0.5, "max": 72, "step": 0.5},
        ],
        "compute": _calc_urine_output_rate,
    },
    "wells_pe": {
        "code": "wells_pe",
        "name": "Wells score for PE",
        "category": "risk",
        "description": "Pretest probability of pulmonary embolism.",
        "reference": "Wells PE score",
        "result_label": "Wells PE",
        "result_unit": "points",
        "fields": [
            {"key": "dvt_signs", "label": "Clinical signs of DVT", "type": "bool"},
            {"key": "pe_likely", "label": "PE more likely than alternative diagnosis", "type": "bool"},
            {"key": "hr_over_100", "label": "Heart rate above 100/min", "type": "bool"},
            {"key": "immobilization", "label": "Immobilisation or recent surgery", "type": "bool"},
            {"key": "prior_vte", "label": "Previous DVT or PE", "type": "bool"},
            {"key": "hemoptysis", "label": "Haemoptysis", "type": "bool"},
            {"key": "malignancy", "label": "Active malignancy", "type": "bool"},
        ],
        "compute": _calc_wells_pe,
    },
    "heart_score": {
        "code": "heart_score",
        "name": "HEART score",
        "category": "risk",
        "description": "Five-item risk score for undifferentiated chest pain.",
        "reference": "HEART score",
        "result_label": "HEART",
        "result_unit": "points",
        "fields": [
            {
                "key": "history",
                "label": "History",
                "type": "select",
                "options": [
                    {"value": "0", "label": "0 - Slightly suspicious"},
                    {"value": "1", "label": "1 - Moderately suspicious"},
                    {"value": "2", "label": "2 - Highly suspicious"},
                ],
            },
            {
                "key": "ecg",
                "label": "ECG",
                "type": "select",
                "options": [
                    {"value": "0", "label": "0 - Normal"},
                    {"value": "1", "label": "1 - Non-specific changes"},
                    {"value": "2", "label": "2 - Significant ST deviation"},
                ],
            },
            {"key": "age", "label": "Age (years)", "type": "number", "min": 18, "max": 120, "integer": True},
            {
                "key": "risk_factors",
                "label": "Risk factors",
                "type": "select",
                "options": [
                    {"value": "0", "label": "0 - None known"},
                    {"value": "2", "label": "2 - 3+ risk factors or known ASCVD"},
                ],
            },
            {
                "key": "troponin",
                "label": "Troponin",
                "type": "select",
                "options": [
                    {"value": "0", "label": "0 - Normal"},
                    {"value": "1", "label": "1 - 1-3x upper limit"},
                    {"value": "2", "label": "2 - Above 3x upper limit"},
                ],
            },
        ],
        "compute": _calc_heart_score,
    },
    "news2": {
        "code": "news2",
        "name": "NEWS2",
        "category": "risk",
        "description": "National Early Warning Score 2 for acute deterioration.",
        "reference": "NEWS2 (RCP 2017)",
        "result_label": "NEWS2",
        "result_unit": "points",
        "fields": [
            {"key": "respiratory_rate", "label": "Respiratory rate (/min)", "type": "number", "min": 4, "max": 80, "integer": True},
            {"key": "spo2", "label": "SpO2 (%)", "type": "number", "min": 50, "max": 100, "integer": True},
            {
                "key": "oxygen",
                "label": "Supplemental oxygen",
                "type": "select",
                "options": [
                    {"value": "air", "label": "Room air"},
                    {"value": "oxygen", "label": "Oxygen"},
                ],
            },
            {"key": "systolic_bp", "label": "Systolic BP (mmHg)", "type": "number", "min": 40, "max": 300, "integer": True},
            {"key": "pulse", "label": "Pulse (/min)", "type": "number", "min": 20, "max": 250, "integer": True},
            {
                "key": "consciousness",
                "label": "Consciousness",
                "type": "select",
                "options": [
                    {"value": "alert", "label": "Alert"},
                    {"value": "cvpu", "label": "New confusion, voice, pain or unresponsive"},
                ],
            },
            {"key": "temperature", "label": "Temperature (C)", "type": "number", "min": 30, "max": 45, "step": 0.1},
        ],
        "compute": _calc_news2,
    },
    "padua_vte": {
        "code": "padua_vte",
        "name": "Padua VTE risk",
        "category": "risk",
        "description": "Venous thromboembolism risk in hospitalised medical patients.",
        "reference": "Padua Prediction Score",
        "result_label": "Padua",
        "result_unit": "points",
        "fields": [
            {"key": "active_cancer", "label": "Active cancer", "type": "bool"},
            {"key": "prior_vte", "label": "Previous VTE", "type": "bool"},
            {"key": "reduced_mobility", "label": "Reduced mobility", "type": "bool"},
            {"key": "thrombophilia", "label": "Known thrombophilia", "type": "bool"},
            {"key": "recent_trauma_surgery", "label": "Recent trauma or surgery", "type": "bool"},
            {"key": "age_over_70", "label": "Age 70 or older", "type": "bool"},
            {"key": "heart_resp_failure", "label": "Heart or respiratory failure", "type": "bool"},
            {"key": "acute_mi_stroke", "label": "Acute MI or stroke", "type": "bool"},
            {"key": "acute_infection", "label": "Acute infection or rheumatological disorder", "type": "bool"},
            {"key": "bmi_over_30", "label": "BMI 30 or above", "type": "bool"},
            {"key": "hormonal_treatment", "label": "Ongoing hormonal treatment", "type": "bool"},
        ],
        "compute": _calc_padua_vte,
    },
    "child_pugh": {
        "code": "child_pugh",
        "name": "Child-Pugh score",
        "category": "gastro",
        "description": "Cirrhosis severity from five clinical and laboratory items.",
        "reference": "Child-Pugh classification",
        "result_label": "Child-Pugh",
        "result_unit": "points",
        "fields": [
            {
                "key": "bilirubin",
                "label": "Bilirubin",
                "type": "select",
                "options": [
                    {"value": "1", "label": "1 - below 2 mg/dL"},
                    {"value": "2", "label": "2 - 2-3 mg/dL"},
                    {"value": "3", "label": "3 - above 3 mg/dL"},
                ],
            },
            {
                "key": "albumin",
                "label": "Albumin",
                "type": "select",
                "options": [
                    {"value": "1", "label": "1 - above 3.5 g/dL"},
                    {"value": "2", "label": "2 - 2.8-3.5 g/dL"},
                    {"value": "3", "label": "3 - below 2.8 g/dL"},
                ],
            },
            {
                "key": "inr",
                "label": "INR",
                "type": "select",
                "options": [
                    {"value": "1", "label": "1 - below 1.7"},
                    {"value": "2", "label": "2 - 1.7-2.3"},
                    {"value": "3", "label": "3 - above 2.3"},
                ],
            },
            {
                "key": "ascites",
                "label": "Ascites",
                "type": "select",
                "options": [
                    {"value": "1", "label": "1 - None"},
                    {"value": "2", "label": "2 - Mild"},
                    {"value": "3", "label": "3 - Moderate to severe"},
                ],
            },
            {
                "key": "encephalopathy",
                "label": "Encephalopathy",
                "type": "select",
                "options": [
                    {"value": "1", "label": "1 - None"},
                    {"value": "2", "label": "2 - Grade 1-2"},
                    {"value": "3", "label": "3 - Grade 3-4"},
                ],
            },
        ],
        "compute": _calc_child_pugh,
    },
    "four_ts": {
        "code": "four_ts",
        "name": "4Ts score for HIT",
        "category": "hematology",
        "description": "Pretest probability of heparin-induced thrombocytopenia.",
        "reference": "4Ts score",
        "result_label": "4Ts",
        "result_unit": "points",
        "fields": [
            {
                "key": "thrombocytopenia",
                "label": "Thrombocytopenia",
                "type": "select",
                "options": [
                    {"value": "2", "label": "2 - above 50% fall and nadir 20 or more"},
                    {"value": "1", "label": "1 - 30-50% fall or nadir 10-19"},
                    {"value": "0", "label": "0 - below 30% fall or nadir below 10"},
                ],
            },
            {
                "key": "timing",
                "label": "Timing",
                "type": "select",
                "options": [
                    {"value": "2", "label": "2 - Day 5-10"},
                    {"value": "1", "label": "1 - After day 10 or within 1 day with prior exposure"},
                    {"value": "0", "label": "0 - Within 4 days without prior exposure"},
                ],
            },
            {
                "key": "thrombosis",
                "label": "Thrombosis",
                "type": "select",
                "options": [
                    {"value": "2", "label": "2 - New confirmed thrombosis"},
                    {"value": "1", "label": "1 - Progressive, recurrent or suspected thrombosis"},
                    {"value": "0", "label": "0 - None"},
                ],
            },
            {
                "key": "other_causes",
                "label": "Other causes of thrombocytopenia",
                "type": "select",
                "options": [
                    {"value": "2", "label": "2 - None apparent"},
                    {"value": "1", "label": "1 - Possible"},
                    {"value": "0", "label": "0 - Definite"},
                ],
            },
        ],
        "compute": _calc_4ts,
    },
    "perc_rule": {
        "code": "perc_rule",
        "name": "PERC rule",
        "category": "risk",
        "description": "Eight-item rule-out for pulmonary embolism in low pretest probability.",
        "reference": "PERC rule",
        "result_label": "PERC",
        "result_unit": "criteria",
        "fields": [
            {"key": "age_over_50", "label": "Age 50 or older", "type": "bool"},
            {"key": "hr_over_100", "label": "Heart rate above 100/min", "type": "bool"},
            {"key": "spo2_under_95", "label": "SpO2 below 95%", "type": "bool"},
            {"key": "unilateral_leg_swelling", "label": "Unilateral leg swelling", "type": "bool"},
            {"key": "hemoptysis", "label": "Haemoptysis", "type": "bool"},
            {"key": "recent_surgery_trauma", "label": "Recent surgery or trauma", "type": "bool"},
            {"key": "prior_pe_dvt", "label": "Previous PE or DVT", "type": "bool"},
            {"key": "estrogen_use", "label": "Oestrogen use", "type": "bool"},
        ],
        "compute": _calc_perc,
    },
    "nihss": {
        "code": "nihss",
        "name": "NIH Stroke Scale",
        "category": "neuro",
        "description": "Fifteen-item stroke severity scale.",
        "reference": "NIHSS",
        "result_label": "NIHSS",
        "result_unit": "/ 42",
        "fields": [
            {"key": "consciousness", "label": "1a Consciousness", "type": "select", "options": [{"value": "0", "label": "0 - Alert"}, {"value": "1", "label": "1 - Not fully alert"}, {"value": "2", "label": "2 - Stuporous"}, {"value": "3", "label": "3 - Coma"}]},
            {"key": "questions", "label": "1b Questions", "type": "select", "options": [{"value": "0", "label": "0 - Both correct"}, {"value": "1", "label": "1 - One correct"}, {"value": "2", "label": "2 - Neither correct"}]},
            {"key": "commands", "label": "1c Commands", "type": "select", "options": [{"value": "0", "label": "0 - Both correct"}, {"value": "1", "label": "1 - One correct"}, {"value": "2", "label": "2 - Neither correct"}]},
            {"key": "gaze", "label": "2 Gaze", "type": "select", "options": [{"value": "0", "label": "0 - Normal"}, {"value": "1", "label": "1 - Partial palsy"}, {"value": "2", "label": "2 - Forced deviation"}]},
            {"key": "visual_fields", "label": "3 Visual fields", "type": "select", "options": [{"value": "0", "label": "0 - Normal"}, {"value": "1", "label": "1 - Partial hemianopia"}, {"value": "2", "label": "2 - Complete hemianopia"}, {"value": "3", "label": "3 - Bilateral hemianopia"}]},
            {"key": "facial_palsy", "label": "4 Facial palsy", "type": "select", "options": [{"value": "0", "label": "0 - Normal"}, {"value": "1", "label": "1 - Minor"}, {"value": "2", "label": "2 - Partial"}, {"value": "3", "label": "3 - Complete"}]},
            {"key": "left_arm", "label": "5a Left arm", "type": "select", "options": [{"value": "0", "label": "0 - No drift"}, {"value": "1", "label": "1 - Drift"}, {"value": "2", "label": "2 - Some effort"}, {"value": "3", "label": "3 - No effort"}, {"value": "4", "label": "4 - No movement"}]},
            {"key": "right_arm", "label": "5b Right arm", "type": "select", "options": [{"value": "0", "label": "0 - No drift"}, {"value": "1", "label": "1 - Drift"}, {"value": "2", "label": "2 - Some effort"}, {"value": "3", "label": "3 - No effort"}, {"value": "4", "label": "4 - No movement"}]},
            {"key": "left_leg", "label": "6a Left leg", "type": "select", "options": [{"value": "0", "label": "0 - No drift"}, {"value": "1", "label": "1 - Drift"}, {"value": "2", "label": "2 - Some effort"}, {"value": "3", "label": "3 - No effort"}, {"value": "4", "label": "4 - No movement"}]},
            {"key": "right_leg", "label": "6b Right leg", "type": "select", "options": [{"value": "0", "label": "0 - No drift"}, {"value": "1", "label": "1 - Drift"}, {"value": "2", "label": "2 - Some effort"}, {"value": "3", "label": "3 - No effort"}, {"value": "4", "label": "4 - No movement"}]},
            {"key": "ataxia", "label": "7 Ataxia", "type": "select", "options": [{"value": "0", "label": "0 - Absent"}, {"value": "1", "label": "1 - One limb"}, {"value": "2", "label": "2 - Two limbs"}]},
            {"key": "sensory", "label": "8 Sensory", "type": "select", "options": [{"value": "0", "label": "0 - Normal"}, {"value": "1", "label": "1 - Partial loss"}, {"value": "2", "label": "2 - Severe loss"}]},
            {"key": "language", "label": "9 Language", "type": "select", "options": [{"value": "0", "label": "0 - Normal"}, {"value": "1", "label": "1 - Mild aphasia"}, {"value": "2", "label": "2 - Severe aphasia"}, {"value": "3", "label": "3 - Mute"}]},
            {"key": "dysarthria", "label": "10 Dysarthria", "type": "select", "options": [{"value": "0", "label": "0 - Normal"}, {"value": "1", "label": "1 - Mild"}, {"value": "2", "label": "2 - Severe"}]},
            {"key": "extinction", "label": "11 Extinction", "type": "select", "options": [{"value": "0", "label": "0 - None"}, {"value": "1", "label": "1 - One modality"}, {"value": "2", "label": "2 - More than one modality"}]},
        ],
        "compute": _calc_nihss,
    },
    "abcd2": {
        "code": "abcd2",
        "name": "ABCD2 TIA risk",
        "category": "neuro",
        "description": "Early stroke risk after transient ischaemic attack.",
        "reference": "ABCD2 score",
        "result_label": "ABCD2",
        "result_unit": "points",
        "fields": [
            {"key": "age_over_60", "label": "Age 60 or older", "type": "bool"},
            {"key": "bp_over_140_90", "label": "BP 140/90 or above", "type": "bool"},
            {
                "key": "clinical",
                "label": "Clinical features",
                "type": "select",
                "options": [
                    {"value": "0", "label": "0 - Other"},
                    {"value": "1", "label": "1 - Speech disturbance without weakness"},
                    {"value": "2", "label": "2 - Unilateral weakness"},
                ],
            },
            {
                "key": "duration",
                "label": "Duration",
                "type": "select",
                "options": [
                    {"value": "0", "label": "0 - Below 10 minutes"},
                    {"value": "1", "label": "1 - 10-59 minutes"},
                    {"value": "2", "label": "2 - 60 minutes or more"},
                ],
            },
            {"key": "diabetes", "label": "Diabetes", "type": "bool"},
        ],
        "compute": _calc_abcd2,
    },
    "hunt_hess": {
        "code": "hunt_hess",
        "name": "Hunt-Hess grade",
        "category": "neuro",
        "description": "Clinical severity of subarachnoid haemorrhage.",
        "reference": "Hunt-Hess scale",
        "result_label": "Hunt-Hess",
        "result_unit": "grade",
        "fields": [
            {
                "key": "grade",
                "label": "Grade",
                "type": "select",
                "options": [
                    {"value": "1", "label": "1 - Asymptomatic or mild headache"},
                    {"value": "2", "label": "2 - Moderate-severe headache, stiff neck"},
                    {"value": "3", "label": "3 - Drowsy, confused or mild deficit"},
                    {"value": "4", "label": "4 - Stupor, moderate-severe hemiparesis"},
                    {"value": "5", "label": "5 - Deep coma, decerebrate"},
                ],
            },
        ],
        "compute": _calc_hunt_hess,
    },
    "serum_osmolality": {
        "code": "serum_osmolality",
        "name": "Serum osmolality",
        "category": "electrolytes",
        "description": "Calculated serum osmolality.",
        "reference": "2 x Na + glucose/18 + BUN/2.8",
        "result_label": "Osmolality",
        "result_unit": "mOsm/kg",
        "fields": [
            {"key": "sodium", "label": "Sodium (mmol/L)", "type": "number", "min": 80, "max": 200, "step": 0.1},
            {"key": "glucose_mg_dl", "label": "Glucose (mg/dL)", "type": "number", "min": 20, "max": 2000, "step": 1},
            {"key": "bun_mg_dl", "label": "BUN (mg/dL)", "type": "number", "min": 1, "max": 300, "step": 1},
        ],
        "compute": _calc_serum_osmolality,
    },
    "osmolal_gap": {
        "code": "osmolal_gap",
        "name": "Osmolal gap",
        "category": "electrolytes",
        "description": "Measured minus calculated osmolality.",
        "reference": "Measured osmolality - calculated osmolality",
        "result_label": "Osmolal gap",
        "result_unit": "mOsm/kg",
        "fields": [
            {"key": "measured_osmolality", "label": "Measured osmolality (mOsm/kg)", "type": "number", "min": 100, "max": 600, "step": 0.1},
            {"key": "sodium", "label": "Sodium (mmol/L)", "type": "number", "min": 80, "max": 200, "step": 0.1},
            {"key": "glucose_mg_dl", "label": "Glucose (mg/dL)", "type": "number", "min": 20, "max": 2000, "step": 1},
            {"key": "bun_mg_dl", "label": "BUN (mg/dL)", "type": "number", "min": 1, "max": 300, "step": 1},
        ],
        "compute": _calc_osmolal_gap,
    },
    "free_water_deficit": {
        "code": "free_water_deficit",
        "name": "Free-water deficit",
        "category": "electrolytes",
        "description": "Estimated water deficit in hypernatraemia.",
        "reference": "TBW x (Na/140 - 1)",
        "result_label": "Free-water deficit",
        "result_unit": "L",
        "fields": [
            {"key": "sodium", "label": "Sodium (mmol/L)", "type": "number", "min": 120, "max": 190, "step": 0.1},
            {"key": "weight_kg", "label": "Weight (kg)", "type": "number", "min": 1, "max": 400, "step": 0.1},
            {"key": "age", "label": "Age (years, optional)", "type": "number", "min": 18, "max": 120, "integer": True, "required": False},
            {"key": "sex", "label": "Sex", "type": "select", "options": [{"value": "male", "label": "Male"}, {"value": "female", "label": "Female"}]},
        ],
        "compute": _calc_free_water_deficit,
    },
    "adrogue_madias": {
        "code": "adrogue_madias",
        "name": "Adrogue-Madias sodium change",
        "category": "electrolytes",
        "description": "Expected sodium change per litre of infusate.",
        "reference": "Adrogue-Madias equation",
        "result_label": "Expected change",
        "result_unit": "mmol/L per L",
        "fields": [
            {"key": "sodium", "label": "Serum sodium (mmol/L)", "type": "number", "min": 100, "max": 190, "step": 0.1},
            {"key": "weight_kg", "label": "Weight (kg)", "type": "number", "min": 1, "max": 400, "step": 0.1},
            {"key": "age", "label": "Age (years, optional)", "type": "number", "min": 18, "max": 120, "integer": True, "required": False},
            {"key": "sex", "label": "Sex", "type": "select", "options": [{"value": "male", "label": "Male"}, {"value": "female", "label": "Female"}]},
            {
                "key": "infusate_na",
                "label": "Infusate sodium",
                "type": "select",
                "options": [
                    {"value": "154", "label": "0.9% saline (154 mmol/L)"},
                    {"value": "513", "label": "3% saline (513 mmol/L)"},
                    {"value": "77", "label": "0.45% saline (77 mmol/L)"},
                    {"value": "130", "label": "Lactated Ringer's (130 mmol/L)"},
                    {"value": "855", "label": "5% saline (855 mmol/L)"},
                ],
            },
        ],
        "compute": _calc_adrogue_madias,
    },
    "rule_of_nines": {
        "code": "rule_of_nines",
        "name": "Rule of Nines burn area",
        "category": "fluids",
        "description": "Adult total burn surface area by body region.",
        "reference": "Rule of Nines",
        "result_label": "TBSA",
        "result_unit": "%",
        "fields": [
            {"key": "head", "label": "Head and neck (%)", "type": "number", "min": 0, "max": 30, "step": 0.5, "required": False},
            {"key": "trunk_front", "label": "Anterior trunk (%)", "type": "number", "min": 0, "max": 40, "step": 0.5, "required": False},
            {"key": "trunk_back", "label": "Posterior trunk (%)", "type": "number", "min": 0, "max": 40, "step": 0.5, "required": False},
            {"key": "right_arm", "label": "Right arm (%)", "type": "number", "min": 0, "max": 20, "step": 0.5, "required": False},
            {"key": "left_arm", "label": "Left arm (%)", "type": "number", "min": 0, "max": 20, "step": 0.5, "required": False},
            {"key": "right_leg", "label": "Right leg (%)", "type": "number", "min": 0, "max": 30, "step": 0.5, "required": False},
            {"key": "left_leg", "label": "Left leg (%)", "type": "number", "min": 0, "max": 30, "step": 0.5, "required": False},
            {"key": "perineum", "label": "Perineum (%)", "type": "number", "min": 0, "max": 10, "step": 0.5, "required": False},
        ],
        "compute": _calc_rule_of_nines,
    },
    "map": {
        "code": "map",
        "name": "Mean arterial pressure",
        "category": "cardiac",
        "description": "Mean arterial pressure from a cuff reading.",
        "reference": "(SBP + 2 x DBP) / 3",
        "result_label": "MAP",
        "result_unit": "mmHg",
        "fields": [
            {"key": "systolic_bp", "label": "Systolic BP (mmHg)", "type": "number", "min": 40, "max": 300, "integer": True},
            {"key": "diastolic_bp", "label": "Diastolic BP (mmHg)", "type": "number", "min": 20, "max": 200, "integer": True},
        ],
        "compute": _calc_map,
    },
    "shock_index": {
        "code": "shock_index",
        "name": "Shock index",
        "category": "cardiac",
        "description": "Heart rate divided by systolic blood pressure.",
        "reference": "Shock index",
        "result_label": "Shock index",
        "result_unit": "ratio",
        "fields": [
            {"key": "heart_rate", "label": "Heart rate (/min)", "type": "number", "min": 20, "max": 250, "integer": True},
            {"key": "systolic_bp", "label": "Systolic BP (mmHg)", "type": "number", "min": 40, "max": 300, "integer": True},
        ],
        "compute": _calc_shock_index,
    },
    "aa_gradient": {
        "code": "aa_gradient",
        "name": "A-a oxygen gradient",
        "category": "respiratory",
        "description": "Alveolar-arterial oxygen gradient on arterial blood gas.",
        "reference": "PAO2 - PaO2",
        "result_label": "A-a gradient",
        "result_unit": "mmHg",
        "fields": [
            {"key": "pao2", "label": "PaO2 (mmHg)", "type": "number", "min": 20, "max": 600, "step": 0.1},
            {"key": "paco2", "label": "PaCO2 (mmHg)", "type": "number", "min": 10, "max": 150, "step": 0.1},
            {"key": "fio2", "label": "FiO2 (fraction, e.g. 0.21)", "type": "number", "min": 0.21, "max": 1.0, "step": 0.01},
            {"key": "age", "label": "Age (years, optional)", "type": "number", "min": 18, "max": 120, "integer": True, "required": False},
        ],
        "compute": _calc_aa_gradient,
    },
    "pafi_ratio": {
        "code": "pafi_ratio",
        "name": "PaO2/FiO2 ratio",
        "category": "respiratory",
        "description": "Oxygenation ratio used in ARDS assessment.",
        "reference": "PaO2 / FiO2",
        "result_label": "P/F ratio",
        "result_unit": "mmHg",
        "fields": [
            {"key": "pao2", "label": "PaO2 (mmHg)", "type": "number", "min": 20, "max": 600, "step": 0.1},
            {"key": "fio2", "label": "FiO2 (fraction, e.g. 0.21)", "type": "number", "min": 0.21, "max": 1.0, "step": 0.01},
        ],
        "compute": _calc_pafi,
    },
    "rox_index": {
        "code": "rox_index",
        "name": "ROX index",
        "category": "respiratory",
        "description": "SpO2/FiO2 divided by respiratory rate for high-flow oxygen.",
        "reference": "(SpO2 / FiO2) / RR",
        "result_label": "ROX",
        "result_unit": "index",
        "fields": [
            {"key": "spo2", "label": "SpO2 (%)", "type": "number", "min": 50, "max": 100, "integer": True},
            {"key": "respiratory_rate", "label": "Respiratory rate (/min)", "type": "number", "min": 4, "max": 80, "integer": True},
            {"key": "fio2", "label": "FiO2 (fraction, e.g. 0.21)", "type": "number", "min": 0.21, "max": 1.0, "step": 0.01},
        ],
        "compute": _calc_rox,
    },
    "anc": {
        "code": "anc",
        "name": "Absolute neutrophil count",
        "category": "hematology",
        "description": "ANC from white cell count and differential.",
        "reference": "WBC x (neutrophils + bands) / 100",
        "result_label": "ANC",
        "result_unit": "x 10^9/L",
        "fields": [
            {"key": "wbc", "label": "WBC (x 10^9/L)", "type": "number", "min": 0.1, "max": 200, "step": 0.1},
            {"key": "neutrophils_percent", "label": "Neutrophils (%)", "type": "number", "min": 0, "max": 100, "step": 0.1},
            {"key": "bands_percent", "label": "Bands (%)", "type": "number", "min": 0, "max": 100, "step": 0.1},
        ],
        "compute": _calc_anc,
    },
    "sofa": {
        "code": "sofa",
        "name": "SOFA score",
        "category": "sepsis",
        "description": "Six-organ dysfunction score for critically ill patients.",
        "reference": "Sepsis-3 SOFA",
        "result_label": "SOFA",
        "result_unit": "/ 24",
        "fields": [
            {
                "key": "respiration",
                "label": "Respiration (PaO2/FiO2)",
                "type": "select",
                "options": [
                    {"value": "0", "label": "0 - 400 or above"},
                    {"value": "1", "label": "1 - Below 400"},
                    {"value": "2", "label": "2 - Below 300"},
                    {"value": "3", "label": "3 - Below 200 with respiratory support"},
                    {"value": "4", "label": "4 - Below 100 with respiratory support"},
                ],
            },
            {
                "key": "coagulation",
                "label": "Coagulation (platelets x 10^9/L)",
                "type": "select",
                "options": [
                    {"value": "0", "label": "0 - 150 or above"},
                    {"value": "1", "label": "1 - Below 150"},
                    {"value": "2", "label": "2 - Below 100"},
                    {"value": "3", "label": "3 - Below 50"},
                    {"value": "4", "label": "4 - Below 20"},
                ],
            },
            {
                "key": "liver",
                "label": "Liver (bilirubin mg/dL)",
                "type": "select",
                "options": [
                    {"value": "0", "label": "0 - Below 1.2"},
                    {"value": "1", "label": "1 - 1.2-1.9"},
                    {"value": "2", "label": "2 - 2.0-5.9"},
                    {"value": "3", "label": "3 - 6.0-11.9"},
                    {"value": "4", "label": "4 - 12 or above"},
                ],
            },
            {
                "key": "cardiovascular",
                "label": "Cardiovascular",
                "type": "select",
                "options": [
                    {"value": "0", "label": "0 - MAP 70 or above"},
                    {"value": "1", "label": "1 - MAP below 70"},
                    {"value": "2", "label": "2 - Low-dose dopamine or any dobutamine"},
                    {"value": "3", "label": "3 - Higher-dose dopamine or low-dose noradrenaline"},
                    {"value": "4", "label": "4 - High-dose noradrenaline"},
                ],
            },
            {
                "key": "cns",
                "label": "CNS (GCS)",
                "type": "select",
                "options": [
                    {"value": "0", "label": "0 - 15"},
                    {"value": "1", "label": "1 - 13-14"},
                    {"value": "2", "label": "2 - 10-12"},
                    {"value": "3", "label": "3 - 6-9"},
                    {"value": "4", "label": "4 - Below 6"},
                ],
            },
            {
                "key": "renal",
                "label": "Renal (creatinine mg/dL or urine output)",
                "type": "select",
                "options": [
                    {"value": "0", "label": "0 - Below 1.2"},
                    {"value": "1", "label": "1 - 1.2-1.9"},
                    {"value": "2", "label": "2 - 2.0-3.4"},
                    {"value": "3", "label": "3 - 3.5-4.9 or urine output below 500 mL/day"},
                    {"value": "4", "label": "4 - 5.0 or above or urine output below 200 mL/day"},
                ],
            },
        ],
        "compute": _calc_sofa,
    },
    "rts": {
        "code": "rts",
        "name": "Revised Trauma Score",
        "category": "trauma",
        "description": "Physiological trauma severity from coded GCS, blood pressure and respiratory rate.",
        "reference": "Revised Trauma Score",
        "result_label": "RTS",
        "result_unit": "score",
        "fields": [
            {
                "key": "gcs",
                "label": "GCS (coded)",
                "type": "select",
                "options": [
                    {"value": "4", "label": "4 - 13-15"},
                    {"value": "3", "label": "3 - 9-12"},
                    {"value": "2", "label": "2 - 6-8"},
                    {"value": "1", "label": "1 - 4-5"},
                    {"value": "0", "label": "0 - 3"},
                ],
            },
            {
                "key": "systolic_bp",
                "label": "Systolic BP (coded)",
                "type": "select",
                "options": [
                    {"value": "4", "label": "4 - above 89 mmHg"},
                    {"value": "3", "label": "3 - 76-89 mmHg"},
                    {"value": "2", "label": "2 - 50-75 mmHg"},
                    {"value": "1", "label": "1 - 1-49 mmHg"},
                    {"value": "0", "label": "0 - 0 mmHg"},
                ],
            },
            {
                "key": "respiratory_rate",
                "label": "Respiratory rate (coded)",
                "type": "select",
                "options": [
                    {"value": "4", "label": "4 - 10-29/min"},
                    {"value": "3", "label": "3 - above 29/min"},
                    {"value": "2", "label": "2 - 6-9/min"},
                    {"value": "1", "label": "1 - 1-5/min"},
                    {"value": "0", "label": "0 - 0/min"},
                ],
            },
        ],
        "compute": _calc_rts,
    },
    "glasgow_blatchford": {
        "code": "glasgow_blatchford",
        "name": "Glasgow-Blatchford score",
        "category": "gastro",
        "description": "Risk of intervention in upper gastrointestinal bleeding.",
        "reference": "Glasgow-Blatchford score",
        "result_label": "GBS",
        "result_unit": "points",
        "fields": [
            {"key": "bun_mmol_l", "label": "Urea (mmol/L)", "type": "number", "min": 1, "max": 60, "step": 0.1},
            {"key": "hemoglobin_g_dl", "label": "Haemoglobin (g/dL)", "type": "number", "min": 2, "max": 25, "step": 0.1},
            {"key": "sex", "label": "Sex", "type": "select", "options": [{"value": "male", "label": "Male"}, {"value": "female", "label": "Female"}]},
            {"key": "systolic_bp", "label": "Systolic BP (mmHg)", "type": "number", "min": 40, "max": 300, "integer": True},
            {"key": "heart_rate", "label": "Heart rate (/min)", "type": "number", "min": 20, "max": 250, "integer": True},
            {"key": "melena", "label": "Melena", "type": "bool"},
            {"key": "syncope", "label": "Syncope", "type": "bool"},
            {"key": "hepatic_disease", "label": "Hepatic disease", "type": "bool"},
            {"key": "cardiac_failure", "label": "Cardiac failure", "type": "bool"},
        ],
        "compute": _calc_gbs,
    },
    "bishop_score": {
        "code": "bishop_score",
        "name": "Bishop score",
        "category": "obstetric",
        "description": "Cervical favourability for induction of labour.",
        "reference": "Bishop score",
        "result_label": "Bishop",
        "result_unit": "/ 13",
        "fields": [
            {
                "key": "dilation",
                "label": "Dilation",
                "type": "select",
                "options": [
                    {"value": "0", "label": "0 - Closed"},
                    {"value": "1", "label": "1 - 1-2 cm"},
                    {"value": "2", "label": "2 - 3-4 cm"},
                    {"value": "3", "label": "3 - 5 cm or more"},
                ],
            },
            {
                "key": "effacement",
                "label": "Effacement",
                "type": "select",
                "options": [
                    {"value": "0", "label": "0 - 0-30%"},
                    {"value": "1", "label": "1 - 40-50%"},
                    {"value": "2", "label": "2 - 60-70%"},
                    {"value": "3", "label": "3 - 80% or more"},
                ],
            },
            {
                "key": "station",
                "label": "Station",
                "type": "select",
                "options": [
                    {"value": "0", "label": "0 - -3"},
                    {"value": "1", "label": "1 - -2"},
                    {"value": "2", "label": "2 - -1 or 0"},
                    {"value": "3", "label": "3 - +1 or lower"},
                ],
            },
            {
                "key": "consistency",
                "label": "Consistency",
                "type": "select",
                "options": [
                    {"value": "0", "label": "0 - Firm"},
                    {"value": "1", "label": "1 - Medium"},
                    {"value": "2", "label": "2 - Soft"},
                ],
            },
            {
                "key": "position",
                "label": "Position",
                "type": "select",
                "options": [
                    {"value": "0", "label": "0 - Posterior"},
                    {"value": "1", "label": "1 - Mid-position"},
                    {"value": "2", "label": "2 - Anterior"},
                ],
            },
        ],
        "compute": _calc_bishop,
    },
}


# ── Reference library ────────────────────────────────────────────────────────


def _card(
    code: str,
    title: str,
    category: str,
    summary: str,
    points: list[str],
    cautions: list[str],
    source_note: str,
) -> dict[str, Any]:
    return {
        "code": code,
        "title": title,
        "category": category,
        "summary": summary,
        "points": points,
        "cautions": cautions,
        "source_note": source_note,
    }


REFERENCE_CARDS: list[dict[str, Any]] = [
    _card(
        "penicillins",
        "Penicillins and beta-lactamase inhibitor combinations",
        "antibiotics",
        "Broad gram-positive activity with variable gram-negative cover depending on the agent.",
        [
            "Common uses include streptococcal infections, susceptible staphylococcal disease, dental infections, and community-acquired pneumonia.",
            "Beta-lactamase inhibitor combinations extend cover to many beta-lactamase-producing organisms.",
            "Take a structured allergy history: reaction type, timing, severity, and whether the patient has tolerated a beta-lactam since.",
        ],
        [
            "Dose adjust for renal function and follow local dosing references.",
            "Do not treat a documented anaphylaxis history as a minor allergy; seek allergy input.",
            "Review culture results and de-escalate whenever susceptibilities allow.",
        ],
        "General pharmacology and antimicrobial-stewardship principles; not a prescribing reference.",
    ),
    _card(
        "cephalosporins",
        "Cephalosporins by generation",
        "antibiotics",
        "Generation reflects Gram-positive versus Gram-negative balance, not simply 'stronger' cover.",
        [
            "Earlier generations are often used for skin and soft-tissue infection; later generations broaden gram-negative cover.",
            "Ceftriaxone is commonly used for community-acquired pneumonia and meningitis when local resistance allows.",
            "Ceftazidime and cefepime have useful anti-pseudomonal activity in the right setting.",
        ],
        [
            "Avoid routine broad-spectrum use when a narrower agent is active.",
            "Consider C. difficile risk with prolonged use.",
            "Cross-reactivity with penicillin depends on the side chain and reaction history; do not rely on a blanket rule.",
        ],
        "General stewardship principles; local antibiograms and allergy assessment take priority.",
    ),
    _card(
        "carbapenems",
        "Carbapenems",
        "antibiotics",
        "Reserve agents for serious infections with multidrug-resistant gram-negative risk.",
        [
            "Use for suspected ESBL-producing organisms, severe intra-abdominal infection, or febrile neutropenia when local guidance supports it.",
            "Meropenem and imipenem differ in seizure risk and dosing convenience.",
            "Pair with cultures and a planned de-escalation review.",
        ],
        [
            "Do not use for routine community infections.",
            "Adjust for renal function; monitor neurology in vulnerable patients.",
            "Local carbapenem resistance is a stewardship emergency; involve microbiology early.",
        ],
        "Antimicrobial-stewardship principles; not a dosing guide.",
    ),
    _card(
        "macrolides",
        "Macrolides",
        "antibiotics",
        "Useful for atypical organisms and some respiratory infections, with important QT and interaction risks.",
        [
            "Activity against Mycoplasma, Chlamydia, Legionella, and Bordetella pertussis.",
            "Azithromycin is often used in community-acquired pneumonia when local guidance supports atypicals.",
            "Check QT-prolonging co-medications and electrolyte abnormalities.",
        ],
        [
            "Avoid in significant QT prolongation or uncorrected hypokalaemia/hypomagnesaemia.",
            "Interacts with some statins, anticoagulants, and antiarrhythmics.",
            "Rising macrolide resistance limits empirical use in some regions.",
        ],
        "General pharmacology; check local resistance and interaction references.",
    ),
    _card(
        "fluoroquinolones",
        "Fluoroquinolones",
        "antibiotics",
        "Reserve for situations where alternatives are unsuitable because of serious toxicity and resistance concerns.",
        [
            "Useful for some complicated urinary, intra-abdominal, and gram-negative infections when susceptibilities support them.",
            "Good oral bioavailability makes them attractive for selected step-down therapy.",
            "Review the indication daily and stop when a narrower option is available.",
        ],
        [
            "Risks include tendon rupture, QT prolongation, aortic aneurysm, C. difficile, and dysglycaemia.",
            "Avoid routine use for uncomplicated infections when safer options exist.",
            "Adjust for renal function and review interacting drugs.",
        ],
        "Antimicrobial-stewardship principles; not a prescription.",
    ),
    _card(
        "aminoglycosides",
        "Aminoglycosides",
        "antibiotics",
        "Potent gram-negative agents with narrow therapeutic windows.",
        [
            "Used for serious gram-negative infections, often in combination therapy.",
            "Once-daily dosing is common in many adult protocols; verify local policy.",
            "Monitor renal function and, where available, drug levels.",
        ],
        [
            "Nephrotoxicity and ototoxicity are dose- and duration-related.",
            "Avoid in myasthenia gravis and during pregnancy unless the benefit clearly justifies it.",
            "Ensure adequate hydration and review other nephrotoxins.",
        ],
        "General pharmacology; local dosing and monitoring policy governs.",
    ),
    _card(
        "glycopeptides",
        "Glycopeptides (vancomycin, teicoplanin)",
        "antibiotics",
        "Agents for serious gram-positive infection, including MRSA when locally appropriate.",
        [
            "Vancomycin is used for MRSA bacteraemia, complicated skin infection, and some device infections.",
            "AUC-guided monitoring is preferred where available; trough-only monitoring is protocol-dependent.",
            "Obtain cultures before starting when this does not delay urgent treatment.",
        ],
        [
            "Nephrotoxicity is increased with high exposure and concurrent nephrotoxins.",
            "Infusion reactions occur with rapid vancomycin administration.",
            "Enteral vancomycin is for C. difficile colitis, not systemic infection.",
        ],
        "General pharmacology; local monitoring and dosing policy governs.",
    ),
    _card(
        "dka_fluids",
        "Diabetic ketoacidosis: fluid and electrolyte principles",
        "fluids",
        "Volume depletion, insulin, potassium, and precipitant management move together.",
        [
            "Start with isotonic crystalloid and reassess perfusion, sodium, and urine output.",
            "Check potassium before insulin; replace potassium when low and the patient is not anuric.",
            "Treat the precipitant (infection, missed insulin, myocardial infarction, pregnancy).",
        ],
        [
            "Rapid osmotic shifts can harm the brain, especially in children and young adults.",
            "Do not give bicarbonate routinely; reserve it for selected severe acidaemia per protocol.",
            "Monitor glucose, potassium, phosphate, and neurological status frequently.",
        ],
        "General DKA principles; local protocol and senior review govern.",
    ),
    _card(
        "sepsis_fluids",
        "Sepsis and septic shock: initial fluid principles",
        "fluids",
        "Fluid is a time-critical but re-assessed intervention, not a fixed prescription.",
        [
            "Recognise sepsis early, obtain cultures, and give appropriate antimicrobials without delay.",
            "Use balanced crystalloid for initial resuscitation when available and reassess response frequently.",
            "Start vasopressors early if hypotension persists despite appropriate fluid resuscitation.",
        ],
        [
            "Avoid reflexive large-volume fluid boluses in cardiac or renal impairment.",
            "Monitor for fluid overload, rising lactate, and worsening oxygenation.",
            "Individualise targets; dynamic measures are preferred over static numbers alone.",
        ],
        "Surviving Sepsis Campaign-aligned principles; local protocol governs.",
    ),
    _card(
        "maintenance_fluids_ref",
        "Maintenance fluids",
        "fluids",
        "Maintenance replaces ongoing losses; it is not resuscitation.",
        [
            "Holliday-Segar estimates 4-2-1 mL/kg/hour by weight band.",
            "Choose tonicity and additives based on age, comorbidity, and electrolytes.",
            "Reassess daily and after any change in losses, fever, or renal function.",
        ],
        [
            "Risk of hyponatraemia with hypotonic fluid in vulnerable patients.",
            "Reduce maintenance in heart failure, renal impairment, and postoperative fluid retention.",
            "Do not use maintenance calculations for shock resuscitation.",
        ],
        "General paediatric and adult fluid principles; local policy governs.",
    ),
    _card(
        "burns_fluids",
        "Burn resuscitation",
        "fluids",
        "Formula estimates start resuscitation; urine output and haemodynamics guide titration.",
        [
            "Parkland is an adult starting estimate: 4 mL × weight kg × %TBSA over 24 hours.",
            "Give half in the first 8 hours from the burn time and the remainder over 16 hours.",
            "Children need a paediatric weight-based formula and early specialist input.",
        ],
        [
            "Over-resuscitation causes oedema, compartment syndromes, and respiratory compromise.",
            "Inhalation injury, electrical burns, and major comorbidity change the plan.",
            "Monitor urine output, electrolytes, temperature, and analgesia.",
        ],
        "General burn-resuscitation principles; burn-centre protocol governs.",
    ),
    _card(
        "narrow_complex_tachycardia",
        "Narrow-complex tachycardia",
        "ecg",
        "Regular versus irregular narrow-complex tachycardia changes the immediate approach.",
        [
            "Regular: consider sinus tachycardia, AVNRT, AVRT, or atrial tachycardia.",
            "Irregular: consider atrial fibrillation, atrial flutter with variable block, or multifocal atrial tachycardia.",
            "Unstable patient: follow the local synchronised cardioversion pathway.",
        ],
        [
            "Do not miss reversible causes: hypovolaemia, sepsis, pain, hypoxia, drugs, electrolyte disturbance.",
            "Adenosine can be diagnostic and therapeutic in selected regular rhythms but has cautions.",
            "Anticoagulation and rate/rhythm decisions in atrial fibrillation need a fuller assessment.",
        ],
        "General ECG recognition; local advanced-life-support protocol governs.",
    ),
    _card(
        "broad_complex_tachycardia",
        "Broad-complex tachycardia",
        "ecg",
        "Treat as ventricular tachycardia until proven otherwise.",
        [
            "Check for haemodynamic compromise, ischaemic chest pain, pulmonary oedema, or reduced consciousness.",
            "Unstable: follow the local synchronised cardioversion pathway.",
            "Stable: seek expert help and review reversible causes and drug history.",
        ],
        [
            "Avoid verapamil in undifferentiated broad-complex tachycardia.",
            "Consider hyperkalaemia, sodium-channel blocker toxicity, and pre-excitation.",
            "Document prior ECG and device history when available.",
        ],
        "General ECG recognition; local advanced-life-support protocol governs.",
    ),
    _card(
        "bradycardia",
        "Bradycardia",
        "ecg",
        "Assess perfusion first; the number alone does not decide the action.",
        [
            "Look for hypotension, altered mentation, ischaemic chest pain, or heart failure.",
            "Identify the rhythm: sinus bradycardia, AV block, junctional, or escape rhythm.",
            "Review drugs, electrolytes, hypothermia, hypothyroidism, and raised intracranial pressure.",
        ],
        [
            "Atropine is not effective for high-grade infranodal block; pacing may be needed.",
            "Avoid delaying pacing in unstable patients.",
            "Athletic resting bradycardia may be physiological.",
        ],
        "General ECG recognition; local advanced-life-support protocol governs.",
    ),
    _card(
        "stemi",
        "ST-elevation myocardial infarction",
        "ecg",
        "Time-critical reperfusion decision; activate the local pathway immediately.",
        [
            "Identify ST elevation in contiguous leads and consider reciprocal changes.",
            "Assess for posterior or right-ventricular involvement when the pattern suggests it.",
            "Activate the primary PCI or thrombolysis pathway per local capability and time targets.",
        ],
        [
            "Do not delay reperfusion for non-essential tasks.",
            "A normal-looking ECG does not exclude ischaemia; repeat and seek senior review.",
            "Consider aortic dissection and other mimics before anticoagulation when the picture is ambiguous.",
        ],
        "General ECG recognition; local STEMI pathway governs.",
    ),
    _card(
        "hyperkalaemia_ecg",
        "Hyperkalaemia on ECG",
        "ecg",
        "Peaked T waves, widening QRS, and sine-wave patterns are emergencies.",
        [
            "Treat immediately if there are ECG changes, using the local protocol.",
            "Consider calcium for membrane stabilisation, insulin-dextrose, beta-agonist, and potassium removal.",
            "Check for renal failure, drugs, acidosis, and tissue breakdown.",
        ],
        [
            "Calcium does not lower potassium; it protects the myocardium while other treatment works.",
            "Monitor glucose after insulin and avoid rebound hypoglycaemia.",
            "Dialysis may be needed for refractory or renal-failure-associated hyperkalaemia.",
        ],
        "General ECG recognition; local emergency protocol governs.",
    ),
    _card(
        "brainstem_stroke",
        "Brainstem stroke localisation",
        "neuro",
        "Cranial-nerve findings with contralateral long-tract signs suggest a brainstem lesion.",
        [
            "Look for diplopia, dysarthria, dysphagia, facial weakness, vertigo, or crossed sensory findings.",
            "Contralateral weakness or sensory loss helps localise to the brainstem.",
            "Time-critical: activate the stroke pathway and image the brain urgently.",
        ],
        [
            "Posterior-circulation stroke can be missed on non-contrast CT early.",
            "Do not attribute new vertigo with neurological signs to a benign cause without review.",
            "Assess airway protection and swallowing.",
        ],
        "General neuro-localisation teaching; stroke pathway governs.",
    ),
    _card(
        "mca_stroke",
        "Middle cerebral artery stroke",
        "neuro",
        "Face and arm-predominant weakness, aphasia, or neglect suggests MCA territory.",
        [
            "Left MCA: aphasia, right face/arm weakness, right sensory loss.",
            "Right MCA: neglect, left face/arm weakness, left sensory loss.",
            "Check visual fields, gaze deviation, and NIHSS-equivalent severity.",
        ],
        [
            "Time is brain: document onset time and activate the local stroke pathway.",
            "Exclude hypoglycaemia and other mimics immediately.",
            "Large-territory stroke may need urgent decompression assessment.",
        ],
        "General neuro-localisation teaching; stroke pathway governs.",
    ),
    _card(
        "spinal_cord",
        "Spinal cord syndrome",
        "neuro",
        "A sensory level, bilateral weakness, and bowel/bladder dysfunction demand urgent imaging.",
        [
            "Localise by the sensory level and motor findings.",
            "Consider cord compression, infarction, inflammation, and trauma.",
            "Ask about bladder retention or incontinence and check post-void residual when appropriate.",
        ],
        [
            "Do not delay imaging for back pain with red flags.",
            "Steroids are not routine for every cord syndrome; follow the cause-specific protocol.",
            "Pressure-area protection and thromboprophylaxis matter early.",
        ],
        "General neuro-localisation teaching; spinal-cord pathway governs.",
    ),
    _card(
        "delirium",
        "Delirium",
        "neuro",
        "Acute fluctuating attention and awareness are the core features.",
        [
            "Screen with a validated tool such as 4AT or CAM when available.",
            "Look for infection, pain, constipation, urinary retention, drugs, withdrawal, hypoxia, and metabolic causes.",
            "Use non-drug measures first: orientation, sleep, hydration, mobility, and family involvement.",
        ],
        [
            "Delirium is a medical emergency, not just 'confusion'.",
            "Avoid routine antipsychotics for sedation; reserve for severe distress per local policy.",
            "Do not miss hypoglycaemia, stroke, sepsis, or drug toxicity.",
        ],
        "General delirium principles; local policy governs.",
    ),
    _card(
        "seizure",
        "Seizure and status epilepticus",
        "neuro",
        "Protect the airway, stop the seizure, and find the cause.",
        [
            "Note onset time and whether the event was focal, generalised, or unknown.",
            "Check glucose immediately and correct hypoglycaemia.",
            "Status epilepticus needs the local emergency protocol without delay.",
        ],
        [
            "Do not restrain the patient or place objects in the mouth.",
            "Postictal confusion is common; new focal signs need imaging.",
            "Review antiepileptic adherence, alcohol withdrawal, infection, and pregnancy.",
        ],
        "General seizure principles; local emergency protocol governs.",
    ),
]


# ── Emergency playbooks ──────────────────────────────────────────────────────


def _playbook(
    code: str,
    title: str,
    category: str,
    trigger: str,
    immediate: list[str],
    next_steps: list[str],
    pitfalls: list[str],
    source_note: str,
    *,
    time_critical: bool = True,
) -> dict[str, Any]:
    return {
        "code": code,
        "title": title,
        "category": category,
        "trigger": trigger,
        "immediate": immediate,
        "next_steps": next_steps,
        "pitfalls": pitfalls,
        "source_note": source_note,
        "time_critical": time_critical,
    }


PLAYBOOKS: list[dict[str, Any]] = [
    _playbook(
        "hyperkalaemia",
        "Hyperkalaemia with ECG changes",
        "metabolic",
        "Potassium 6.5 mmol/L or above, or any ECG change attributed to hyperkalaemia.",
        [
            "Attach cardiac monitoring, secure IV access, and obtain a 12-lead ECG and blood gas.",
            "Give intravenous calcium (gluconate 10% or chloride 10%) for ECG changes or arrhythmia, repeated per local protocol.",
            "Stop potassium-raising drugs, potassium-containing fluids and potassium supplements.",
        ],
        [
            "Shift potassium intracellularly with insulin-dextrose and nebulised salbutamol per local protocol.",
            "Consider sodium bicarbonate only for significant metabolic acidosis after senior review.",
            "Arrange potassium removal (dialysis or binders) and recheck potassium and glucose within 1 hour.",
        ],
        [
            "Calcium stabilises the myocardium but does not lower potassium.",
            "Insulin-dextrose causes delayed hypoglycaemia; monitor glucose for several hours.",
            "A normal ECG does not exclude dangerous hyperkalaemia in a patient with renal failure.",
        ],
        "General emergency principles from renal and resuscitation guidance. Confirm local protocol, doses and dialysis thresholds.",
    ),
    _playbook(
        "status_epilepticus",
        "Convulsive status epilepticus",
        "neuro",
        "Continuous seizure for 5 minutes or repeated seizures without recovery.",
        [
            "Call for help, protect the airway, give oxygen, and monitor vital signs.",
            "Check capillary glucose immediately and treat hypoglycaemia.",
            "Give a benzodiazepine at the local protocol dose (IV lorazepam or IM midazolam), timed and documented.",
        ],
        [
            "Repeat the benzodiazepine once after 5-10 minutes if the seizure continues.",
            "Move to a second-line IV antiseizure medication per protocol and involve critical care.",
            "Look for reversible causes: hypoxia, hypoglycaemia, hyponatraemia, infection, toxins, pregnancy.",
        ],
        [
            "Do not force oral medication into a convulsing patient.",
            "Watch for respiratory depression after benzodiazepines and support ventilation early.",
            "Consider eclampsia in any pregnant or postpartum patient and follow the obstetric pathway.",
        ],
        "General emergency principles from epilepsy and resuscitation guidance. Confirm local protocol and drug doses.",
    ),
    _playbook(
        "anaphylaxis",
        "Anaphylaxis",
        "resuscitation",
        "Acute airway, breathing or circulatory compromise after a likely allergen, with or without skin changes.",
        [
            "Remove the trigger, call for help, and position the patient flat unless breathing is easier upright.",
            "Give intramuscular adrenaline into the anterolateral thigh without delay; repeat after 5 minutes if needed.",
            "Give high-flow oxygen and start an IV crystalloid bolus; attach continuous monitoring.",
        ],
        [
            "Repeat IM adrenaline and escalate to critical care if there is refractory airway or circulatory compromise.",
            "Give adjuncts (antihistamine, corticosteroid) only after adrenaline and never instead of it.",
            "Observe for a biphasic reaction and arrange allergy follow-up and an adrenaline auto-injector plan.",
        ],
        [
            "Antihistamines do not treat airway obstruction or shock.",
            "IV adrenaline is for experienced staff with continuous monitoring; avoid unmonitored boluses.",
            "Standing the patient up suddenly can worsen hypotension and cardiac arrest.",
        ],
        "General emergency principles from anaphylaxis guidance. Confirm local protocol, weight-based doses and observation policy.",
    ),
    _playbook(
        "dka",
        "Diabetic ketoacidosis",
        "metabolic",
        "Hyperglycaemia with ketonaemia and metabolic acidosis, or a compatible clinical picture.",
        [
            "Assess airway, breathing and circulation; attach monitoring and secure IV access.",
            "Start isotonic crystalloid resuscitation per local protocol and obtain glucose, ketones, gas, electrolytes and renal function.",
            "Check potassium before starting insulin; treat hypokalaemia first if potassium is below 3.3 mmol/L.",
        ],
        [
            "Start a fixed-rate insulin infusion after potassium is safe, and add dextrose when glucose falls.",
            "Replace potassium, treat the precipitant, and monitor glucose, ketones, electrolytes and fluid balance hourly.",
            "Watch for cerebral oedema, especially in young patients, and involve critical care for severe cases.",
        ],
        [
            "Do not start insulin before correcting severe hypokalaemia.",
            "Do not give bicarbonate routinely; reserve it for extreme acidosis after senior review.",
            "Avoid rapid fluid shifts in cardiac or renal disease and in the elderly.",
        ],
        "General emergency principles from diabetes and critical-care guidance. Confirm local protocol and fluid/insulin doses.",
    ),
    _playbook(
        "severe_asthma",
        "Acute severe or life-threatening asthma",
        "respiratory",
        "Severe breathlessness with inability to complete sentences, agitation, exhaustion or a silent chest.",
        [
            "Sit the patient upright, give oxygen to the local target range, and attach monitoring.",
            "Give back-to-back inhaled short-acting beta-agonist and ipratropium per protocol.",
            "Give systemic corticosteroid early and call for senior/critical-care help if life-threatening features are present.",
        ],
        [
            "Consider IV magnesium sulfate for severe or life-threatening asthma per local protocol.",
            "Obtain a blood gas in life-threatening asthma and prepare for ventilatory support if the patient tires.",
            "Treat triggers and complications such as pneumothorax, infection or anaphylaxis.",
        ],
        [
            "A normal or rising PaCO2 in a tiring asthmatic is a warning sign, not reassurance.",
            "Avoid sedatives and non-selective beta-blockers.",
            "A silent chest means poor air movement, not mild disease.",
        ],
        "General emergency principles from asthma guidance. Confirm local protocol, oxygen targets and drug doses.",
    ),
    _playbook(
        "sepsis_six",
        "Sepsis and septic shock",
        "sepsis",
        "Suspected infection with new organ dysfunction or persistent hypotension after fluids.",
        [
            "Recognise and escalate early; attach monitoring and secure IV access.",
            "Take blood cultures before antibiotics if this will not delay treatment, and measure lactate.",
            "Give broad-spectrum antibiotics within 1 hour for septic shock or high-likelihood sepsis.",
        ],
        [
            "Give balanced crystalloid resuscitation when indicated and reassess response frequently.",
            "Start vasopressors if hypotension persists after fluids, targeting the local MAP goal.",
            "Find and control the source, monitor urine output, and involve critical care early.",
        ],
        [
            "Avoid indiscriminate fluid loading in heart failure, dialysis dependence or obvious fluid overload.",
            "Do not delay antibiotics to obtain cultures in an unstable patient.",
            "Reassess the diagnosis; not all hypotension with infection is sepsis.",
        ],
        "General emergency principles from sepsis guidance. Confirm local protocol, fluid volumes and antibiotic policy.",
    ),
    _playbook(
        "stemi",
        "ST-elevation myocardial infarction",
        "cardiac",
        "Ischaemic chest pain with ST elevation in contiguous leads or a new left bundle branch block.",
        [
            "Attach monitoring, secure IV access, and obtain a 12-lead ECG within 10 minutes.",
            "Activate the local reperfusion pathway immediately and give aspirin if not contraindicated.",
            "Give oxygen only if hypoxic; treat pain and anxiety without delaying reperfusion.",
        ],
        [
            "Give additional antiplatelet and anticoagulant therapy according to the local STEMI pathway.",
            "Proceed to primary PCI or thrombolysis within the protocol time window.",
            "Monitor for arrhythmia, heart failure and cardiogenic shock; arrange post-MI care.",
        ],
        [
            "Do not delay reperfusion for further tests in a clear STEMI.",
            "Consider aortic dissection before thrombolysis or potent antithrombotic therapy.",
            "Avoid nitrates in hypotension, right ventricular infarction or recent phosphodiesterase inhibitor use.",
        ],
        "General emergency principles from acute coronary syndrome guidance. Confirm local reperfusion protocol and drug doses.",
    ),
    _playbook(
        "acute_pe",
        "Acute pulmonary embolism",
        "respiratory",
        "Sudden dyspnoea, chest pain, hypoxia or hypotension with a compatible pretest probability.",
        [
            "Assess airway, breathing and circulation; give oxygen and attach monitoring.",
            "Obtain ECG, chest imaging and blood gas as indicated, without delaying treatment in an unstable patient.",
            "Assess haemodynamic stability and call for senior/critical-care help early.",
        ],
        [
            "For unstable PE, follow the local emergency reperfusion/thrombolysis pathway.",
            "For stable PE, start anticoagulation after bleeding risk assessment and confirm the diagnosis per pathway.",
            "Risk-stratify, monitor for right-heart strain, and arrange follow-up.",
        ],
        [
            "Avoid aggressive fluid loading in right ventricular failure; small boluses with reassessment are safer.",
            "Check contraindications before thrombolysis.",
            "Use the pregnancy-specific diagnostic and treatment pathway when applicable.",
        ],
        "General emergency principles from pulmonary embolism guidance. Confirm local protocol and anticoagulation policy.",
    ),
    _playbook(
        "tension_pneumothorax",
        "Tension pneumothorax",
        "respiratory",
        "Sudden severe dyspnoea, hypoxia and hypotension with reduced breath sounds and tracheal deviation.",
        [
            "Treat as a clinical diagnosis; do not wait for imaging in an unstable patient.",
            "Give high-flow oxygen and call for immediate senior/thoracic help.",
            "Perform urgent needle decompression at the local protocol site, followed by a chest drain.",
        ],
        [
            "Reassess breathing, blood pressure and drain function after decompression.",
            "Obtain imaging once the patient is stable to confirm position and lung re-expansion.",
            "Arrange analgesia, thoracic review and definitive management of persistent air leak.",
        ],
        [
            "Needle decompression can fail if the catheter is too short or misplaced; have a low threshold to reassess.",
            "Adhesions and obesity change the preferred decompression site; follow local equipment guidance.",
            "Do not delay decompression for a chest X-ray in a crashing patient.",
        ],
        "General emergency principles from trauma and resuscitation guidance. Confirm local decompression technique and equipment.",
    ),
    _playbook(
        "upper_gi_bleed",
        "Acute upper gastrointestinal bleeding",
        "gastro",
        "Haematemesis, coffee-ground vomiting, melena or unexplained anaemia with a compatible history.",
        [
            "Assess airway, breathing and circulation; secure two large-bore IVs and attach monitoring.",
            "Send bloods, crossmatch, and start resuscitation with a restrictive transfusion strategy per protocol.",
            "Give a proton-pump inhibitor and consider vasoactive therapy plus antibiotics for suspected variceal bleeding.",
        ],
        [
            "Arrange urgent endoscopy after initial resuscitation and risk assessment.",
            "Correct coagulopathy and manage anticoagulants/antiplatelets with specialist input.",
            "Involve critical care and gastroenterology early for massive or variceal bleeding.",
        ],
        [
            "Over-transfusion can raise portal pressure and worsen variceal bleeding.",
            "Do not delay endoscopy in an unstable patient, but do not scope an unprotected airway.",
            "Recheck haemoglobin and lactate; a single normal value does not exclude ongoing bleeding.",
        ],
        "General emergency principles from gastrointestinal bleeding guidance. Confirm local transfusion, endoscopic and variceal protocols.",
    ),
    _playbook(
        "opioid_overdose",
        "Opioid overdose",
        "toxicology",
        "Reduced consciousness with pinpoint pupils and slow or absent breathing after opioid exposure.",
        [
            "Call for help, support the airway, give oxygen, and attach monitoring.",
            "Give naloxone titrated to adequate respiration, not full consciousness, per local protocol.",
            "Check glucose and temperature and look for co-ingestions or trauma.",
        ],
        [
            "Observe for re-narcotisation because naloxone may wear off before the opioid.",
            "Consider a naloxone infusion for long-acting or high-dose opioids.",
            "Arrange mental health and social support, and investigate the circumstances of overdose.",
        ],
        [
            "Naloxone can precipitate withdrawal, agitation and seizures in dependent patients.",
            "Do not discharge early after a single dose of naloxone.",
            "Look for mixed overdose, head injury and hypothermia.",
        ],
        "General emergency principles from toxicology guidance. Confirm local naloxone protocol and observation period.",
    ),
    _playbook(
        "hypoglycaemia",
        "Severe hypoglycaemia",
        "metabolic",
        "Low glucose with confusion, seizure, coma or adrenergic symptoms, especially in a patient on insulin or sulfonylurea.",
        [
            "Check capillary glucose and treat immediately; do not wait for laboratory confirmation in a symptomatic patient.",
            "If awake and safe to swallow, give oral glucose; otherwise give IV glucose or IM glucagon per protocol.",
            "Recheck glucose after 10-15 minutes and repeat treatment if still low.",
        ],
        [
            "Give longer-acting carbohydrate once glucose is corrected and the patient can swallow.",
            "Find the cause: insulin or sulfonylurea, sepsis, renal or liver failure, alcohol, adrenal insufficiency.",
            "Monitor for recurrent hypoglycaemia, especially with long-acting agents.",
        ],
        [
            "Sulfonylurea overdose may need prolonged glucose infusion or octreotide and critical-care observation.",
            "Do not miss sepsis or adrenal crisis in a patient who remains unwell after glucose correction.",
            "Avoid overcorrection that causes rebound hyperglycaemia.",
        ],
        "General emergency principles from diabetes guidance. Confirm local protocol and hypoglycaemia treatment doses.",
    ),
    _playbook(
        "brainstem_stroke",
        "Posterior-circulation stroke",
        "neuro",
        "Sudden vertigo, diplopia, dysarthria, dysphagia, ataxia or crossed cranial-nerve and long-tract signs.",
        [
            "Assess airway, breathing and circulation; check glucose and attach monitoring.",
            "Activate the stroke pathway and document the exact onset time and last-known-well time.",
            "Arrange urgent CT/CTA and notify the stroke team; avoid hypoxia and unnecessary hypotension.",
        ],
        [
            "Assess eligibility for thrombolysis and mechanical thrombectomy per the local pathway.",
            "Keep the patient nil by mouth until swallowing is assessed and nurse at an appropriate aspiration risk.",
            "Start secondary prevention after haemorrhage is excluded and arrange rehabilitation.",
        ],
        [
            "Early non-contrast CT can be normal in posterior-circulation stroke.",
            "Do not miss basilar artery occlusion, which can present with fluctuating symptoms.",
            "Avoid lowering blood pressure aggressively unless the local protocol indicates it.",
        ],
        "General emergency principles from stroke guidance. Confirm local thrombolysis/thrombectomy pathway and blood-pressure targets.",
    ),
    _playbook(
        "severe_pneumonia",
        "Severe community-acquired pneumonia",
        "respiratory",
        "Pneumonia with hypoxia, hypotension, confusion or a high CURB-65 score.",
        [
            "Assess airway, breathing and circulation; give oxygen to the local target and attach monitoring.",
            "Obtain cultures, lactate and imaging without delaying antibiotics in a septic patient.",
            "Give antibiotics within 1 hour for septic shock or high-likelihood severe pneumonia.",
        ],
        [
            "Give fluids if septic and reassess; escalate to critical care for rising oxygen needs or hypotension.",
            "Review microbiology at 48-72 hours and de-escalate when possible.",
            "Look for complications such as parapneumonic effusion, empyema and abscess.",
        ],
        [
            "Do not delay antibiotics for imaging in an unstable patient.",
            "Consider tuberculosis, atypical organisms and non-infective mimics.",
            "Reassess the diagnosis if the patient does not improve as expected.",
        ],
        "General emergency principles from pneumonia guidance. Confirm local antibiotic policy and severity criteria.",
    ),
    _playbook(
        "eclampsia",
        "Eclampsia",
        "obstetric",
        "Seizure or severe neurological symptoms in a pregnant or postpartum patient with hypertension or proteinuria.",
        [
            "Call obstetrics, anaesthesia and neonatal teams; protect the patient from injury and position left lateral.",
            "Give oxygen, secure IV access, and start magnesium sulfate per the local protocol.",
            "Control severe hypertension with the locally approved agent while preparing for delivery.",
        ],
        [
            "Monitor deep tendon reflexes, respiratory rate, urine output and magnesium levels for toxicity.",
            "Plan delivery with the obstetric team; do not delay definitive management if the patient is unstable.",
            "Continue postpartum monitoring and arrange follow-up for hypertension and mental health.",
        ],
        [
            "Magnesium toxicity can cause respiratory depression and loss of reflexes; have calcium gluconate available.",
            "Avoid fluid overload, especially with renal impairment.",
            "Eclampsia can occur without severe hypertension or proteinuria.",
        ],
        "General emergency principles from obstetric guidance. Confirm local magnesium, antihypertensive and delivery protocols.",
    ),
    _playbook(
        "unstable_tachycardia",
        "Unstable tachycardia",
        "cardiac",
        "Tachyarrhythmia with hypotension, ischaemic chest pain, heart failure, altered consciousness or shock.",
        [
            "Attach monitoring, secure IV access, and assess whether a pulse is present.",
            "For an unstable tachyarrhythmia with a pulse, prepare synchronised cardioversion and sedation per protocol.",
            "Correct obvious hypoxia, electrolyte disturbance and drug effects while preparing for electricity.",
        ],
        [
            "Follow the local bradycardia/tachycardia algorithm for the specific rhythm.",
            "Treat the underlying cause and involve cardiology/critical care.",
            "Provide post-procedure monitoring and anticoagulation planning where relevant.",
        ],
        [
            "Use unsynchronised shocks only for ventricular fibrillation or pulseless ventricular tachycardia.",
            "Avoid verapamil or other negative inotropes in undifferentiated broad-complex tachycardia.",
            "Do not delay cardioversion in a deteriorating patient.",
        ],
        "General emergency principles from resuscitation and arrhythmia guidance. Confirm local tachycardia algorithm and sedation policy.",
    ),
]


def list_playbooks(category: str | None = None) -> list[dict[str, Any]]:
    category = (category or "").strip().lower() or None
    items = [dict(item) for item in PLAYBOOKS]
    if category:
        items = [item for item in items if item["category"] == category]
    return items


# ── ECG rhythm library and drills ────────────────────────────────────────────


def _rhythm(
    code: str,
    name: str,
    category: str,
    rate: str,
    rhythm: str,
    p_waves: str,
    qrs: str,
    axis: str,
    features: list[str],
    causes: list[str],
    actions: list[str],
    cautions: list[str],
    teaching: str,
) -> dict[str, Any]:
    return {
        "code": code,
        "name": name,
        "category": category,
        "rate": rate,
        "rhythm": rhythm,
        "p_waves": p_waves,
        "qrs": qrs,
        "axis": axis,
        "features": features,
        "causes": causes,
        "actions": actions,
        "cautions": cautions,
        "teaching": teaching,
        "source_note": "General ECG recognition aid. Confirm with a 12-lead, clinical context and local cardiology pathway.",
    }


ECG_RHYTHMS: list[dict[str, Any]] = [
    _rhythm(
        "normal_sinus_rhythm",
        "Normal sinus rhythm",
        "sinus",
        "60-100/min",
        "Regular",
        "Upright in I and II, one before every QRS",
        "Narrow (below 120 ms)",
        "Normal",
        ["P waves precede every QRS", "Constant PR interval", "Normal QRS morphology"],
        ["Resting state", "Athletic conditioning", "Drugs such as beta-blockers"],
        ["Treat the patient, not the ECG; this is the reference rhythm."],
        ["Check lead placement and the clinical context before calling an ECG normal."],
        "Sinus rhythm needs upright P waves in I and II with a constant PR interval.",
    ),
    _rhythm(
        "sinus_bradycardia",
        "Sinus bradycardia",
        "sinus",
        "Below 60/min",
        "Regular",
        "Sinus P waves present",
        "Narrow",
        "Normal",
        ["Sinus P waves before each QRS", "Rate below 60/min", "May be normal in athletes"],
        ["High vagal tone", "Beta-blockers", "Hypothyroidism", "Raised intracranial pressure"],
        ["Assess symptoms, blood pressure and perfusion", "Stop culprit drugs and correct reversible causes", "Pacing per local bradycardia algorithm if unstable"],
        ["Do not treat an asymptomatic athletic bradycardia simply because the rate is low."],
        "Bradycardia with normal sinus P waves is often physiological; symptoms decide the urgency.",
    ),
    _rhythm(
        "sinus_tachycardia",
        "Sinus tachycardia",
        "sinus",
        "Above 100/min",
        "Regular",
        "Sinus P waves present",
        "Narrow",
        "Normal",
        ["Sinus P waves before each QRS", "Gradual onset and offset", "Rate usually below 150/min at rest"],
        ["Fever", "Pain", "Sepsis", "Hypovolaemia", "Anaemia", "Thyrotoxicosis"],
        ["Identify and treat the cause", "Assess volume status and perfusion", "Do not cardiovert unless there is an unstable primary tachyarrhythmia"],
        ["Sinus tachycardia is usually a sign, not a primary rhythm problem."],
        "Look for the cause of sinus tachycardia rather than suppressing the rate.",
    ),
    _rhythm(
        "sinus_arrhythmia",
        "Sinus arrhythmia",
        "sinus",
        "Variable",
        "Irregular, phasic with respiration",
        "Sinus P waves present",
        "Narrow",
        "Normal",
        ["P wave before every QRS", "Rate varies with breathing", "Narrow QRS"],
        ["Normal variant", "High vagal tone", "Athletic conditioning"],
        ["Reassure when asymptomatic", "Distinguish from ectopy or block"],
        ["Marked irregularity should prompt a search for another cause."],
        "Sinus arrhythmia is a respiratory phasic variation with normal P waves.",
    ),
    _rhythm(
        "atrial_tachycardia",
        "Atrial tachycardia",
        "narrow_regular",
        "Usually 100-250/min",
        "Regular",
        "Ectopic P waves, often abnormal morphology",
        "Narrow",
        "Normal or shifted",
        ["Abnormal P-wave axis", "Ischaemic ST changes may appear with fast rates", "Often paroxysmal"],
        ["Atrial disease", "Post-cardiac surgery", "Electrolyte disturbance", "Drugs"],
        ["Assess stability", "Correct electrolytes and treat the cause", "Rate control or cardioversion per local pathway"],
        ["Do not assume sinus tachycardia when the P-wave axis is abnormal."],
        "An abnormal P-wave axis distinguishes atrial tachycardia from sinus tachycardia.",
    ),
    _rhythm(
        "avnrt",
        "AV nodal re-entrant tachycardia",
        "narrow_regular",
        "Usually 150-220/min",
        "Regular",
        "Often hidden in the QRS or T wave",
        "Narrow",
        "Normal",
        ["Sudden onset and offset", "No visible P waves or retrograde P waves", "Narrow regular tachycardia"],
        ["Idiopathic", "Catheter or surgery-related", "Caffeine and stimulants"],
        ["Assess stability and use vagal manoeuvres", "IV adenosine per local protocol if stable", "Synchronised cardioversion if unstable"],
        ["Adenosine is diagnostic and therapeutic but can cause bronchospasm and transient asystole."],
        "A sudden narrow regular tachycardia with hidden P waves suggests AVNRT.",
    ),
    _rhythm(
        "avrt",
        "Atrioventricular re-entrant tachycardia",
        "narrow_regular",
        "Usually 150-250/min",
        "Regular",
        "Often retrograde P waves just after the QRS",
        "Narrow unless pre-excited",
        "Normal",
        ["Sudden onset and offset", "Retrograde P waves", "May be associated with WPW"],
        ["Accessory pathway", "Idiopathic"],
        ["Assess stability", "Vagal manoeuvres and adenosine per protocol", "Cardioversion if unstable; avoid AV nodal blockers in pre-excited AF"],
        ["Do not use AV nodal blocking drugs in pre-excited atrial fibrillation."],
        "AVRT uses an accessory pathway; the P wave often sits just after the QRS.",
    ),
    _rhythm(
        "atrial_flutter",
        "Atrial flutter",
        "narrow_regular",
        "Atrial 250-350/min, ventricular variable",
        "Regular or regularly irregular",
        "Sawtooth flutter waves",
        "Narrow",
        "Normal or shifted",
        ["Sawtooth baseline in inferior leads", "Often 2:1 or 3:1 conduction", "Ventricular rate often around 150/min"],
        ["Atrial disease", "Post-cardiac surgery", "Pulmonary disease", "Thyrotoxicosis"],
        ["Assess stability", "Rate control or cardioversion per protocol", "Anticoagulation assessment"],
        ["A regular narrow tachycardia at about 150/min should raise suspicion of 2:1 flutter."],
        "Sawtooth flutter waves with a regular ventricular response point to atrial flutter.",
    ),
    _rhythm(
        "junctional_rhythm",
        "Junctional rhythm",
        "narrow_regular",
        "40-60/min",
        "Regular",
        "Absent or retrograde P waves",
        "Narrow",
        "Normal",
        ["No sinus P waves", "Narrow QRS", "Rate 40-60/min"],
        ["Sinus node dysfunction", "AV nodal blocking drugs", "Post-cardiac surgery"],
        ["Assess symptoms and perfusion", "Stop culprit drugs", "Pacing if symptomatic and unstable"],
        ["A junctional rhythm can be a rescue rhythm in sinus node failure."],
        "A regular narrow rhythm at 40-60/min without sinus P waves is junctional.",
    ),
    _rhythm(
        "accelerated_junctional",
        "Accelerated junctional rhythm",
        "narrow_regular",
        "60-100/min",
        "Regular",
        "Absent or retrograde P waves",
        "Narrow",
        "Normal",
        ["Narrow QRS", "No sinus P waves", "Rate 60-100/min"],
        ["Digoxin toxicity", "Myocarditis", "Post-cardiac surgery"],
        ["Review digoxin and other AV nodal drugs", "Check electrolytes", "Treat the underlying cause"],
        ["Consider digoxin toxicity when a junctional rhythm is accelerated."],
        "A junctional rhythm faster than 60/min suggests increased automaticity or toxicity.",
    ),
    _rhythm(
        "atrial_fibrillation",
        "Atrial fibrillation",
        "narrow_irregular",
        "Variable, often 100-180/min untreated",
        "Irregularly irregular",
        "Absent; fibrillatory baseline",
        "Narrow",
        "Normal",
        ["Irregularly irregular ventricular response", "No discrete P waves", "Variable R-R intervals"],
        ["Hypertension", "Valvular disease", "Thyrotoxicosis", "Alcohol", "Sepsis"],
        ["Assess stability and stroke risk", "Rate control or rhythm control per pathway", "Anticoagulation assessment"],
        ["Do not use AV nodal blockers in pre-excited AF; seek expert help."],
        "An irregularly irregular narrow rhythm without P waves is atrial fibrillation.",
    ),
    _rhythm(
        "multifocal_atrial_tachycardia",
        "Multifocal atrial tachycardia",
        "narrow_irregular",
        "Above 100/min",
        "Irregularly irregular",
        "At least three different P-wave morphologies",
        "Narrow",
        "Variable",
        ["Three or more P-wave shapes", "Irregular R-R intervals", "Often in pulmonary disease"],
        ["COPD", "Hypoxia", "Electrolyte disturbance", "Theophylline toxicity"],
        ["Treat hypoxia and the underlying lung disease", "Correct electrolytes", "Review culprit drugs"],
        ["It is often a marker of severe underlying illness rather than a primary arrhythmia."],
        "Three or more P-wave morphologies with an irregular rate define multifocal atrial tachycardia.",
    ),
    _rhythm(
        "wandering_atrial_pacemaker",
        "Wandering atrial pacemaker",
        "narrow_irregular",
        "Usually 60-100/min",
        "Irregular",
        "At least three P-wave morphologies",
        "Narrow",
        "Variable",
        ["Changing P-wave morphology", "Rate usually normal", "Irregular R-R intervals"],
        ["High vagal tone", "Aging", "Pulmonary disease"],
        ["Usually no treatment", "Look for an underlying cause if new"],
        ["Distinguish from multifocal atrial tachycardia by the rate."],
        "Wandering atrial pacemaker has changing P waves but a normal rate.",
    ),
    _rhythm(
        "pac",
        "Premature atrial complex",
        "narrow_irregular",
        "Background rate with early beats",
        "Irregular due to early beats",
        "Early abnormal P wave before a narrow QRS",
        "Narrow",
        "Normal",
        ["Early beat with a different P wave", "Usually a narrow QRS", "Often followed by a pause"],
        ["Caffeine", "Alcohol", "Atrial disease", "Electrolyte disturbance"],
        ["Reassure if infrequent and asymptomatic", "Reduce stimulants", "Investigate if frequent or symptomatic"],
        ["Frequent PACs can trigger atrial fibrillation."],
        "An early beat with an abnormal P wave and narrow QRS is a PAC.",
    ),
    _rhythm(
        "pvc",
        "Premature ventricular complex",
        "broad_irregular",
        "Background rate with early beats",
        "Irregular due to early beats",
        "No preceding P wave",
        "Broad (120 ms or more)",
        "Variable",
        ["Early broad QRS", "Discordant T wave", "Compensatory pause"],
        ["Ischaemia", "Electrolyte disturbance", "Caffeine", "Cardiomyopathy"],
        ["Assess frequency, symptoms and cardiac history", "Correct electrolytes and ischaemia", "Investigate frequent or complex PVCs"],
        ["Frequent PVCs or a short coupling interval can trigger ventricular arrhythmia."],
        "A broad early beat without a preceding P wave is a PVC.",
    ),
    _rhythm(
        "ventricular_tachycardia",
        "Ventricular tachycardia",
        "broad_regular",
        "Usually 120-250/min",
        "Regular or slightly irregular",
        "Absent or dissociated",
        "Broad",
        "Often abnormal",
        ["Broad regular tachycardia", "Possible capture/fusion beats", "AV dissociation"],
        ["Ischaemia", "Scar from prior MI", "Cardiomyopathy", "Electrolyte disturbance"],
        ["Check for a pulse and assess stability", "Synchronised cardioversion if unstable", "Follow the local VT/ACLS pathway"],
        ["Treat an undifferentiated broad-complex tachycardia as VT until proven otherwise."],
        "A broad regular tachycardia with AV dissociation is VT until proven otherwise.",
    ),
    _rhythm(
        "idioventricular_rhythm",
        "Idioventricular rhythm",
        "broad_regular",
        "20-40/min",
        "Regular",
        "Absent",
        "Broad",
        "Variable",
        ["Slow broad QRS rhythm", "No P waves", "Often a rescue rhythm"],
        ["Complete heart block", "Severe sinus node disease", "Terminal illness"],
        ["Assess pulse and perfusion", "Start the bradycardia/pacing pathway", "Treat reversible causes"],
        ["A slow idioventricular rhythm often signals severe conduction disease."],
        "A slow broad rhythm without P waves is an idioventricular escape rhythm.",
    ),
    _rhythm(
        "accelerated_idioventricular",
        "Accelerated idioventricular rhythm",
        "broad_regular",
        "40-100/min",
        "Regular",
        "Absent or dissociated",
        "Broad",
        "Variable",
        ["Broad QRS", "Rate 40-100/min", "Often after reperfusion"],
        ["Reperfusion after MI", "Electrolyte disturbance", "Drug toxicity"],
        ["Check for a pulse and stability", "Treat ischaemia and electrolytes", "Observe if stable and asymptomatic"],
        ["It can be a reperfusion rhythm and may not need suppression."],
        "A broad rhythm at 40-100/min is accelerated idioventricular, often post-reperfusion.",
    ),
    _rhythm(
        "svt_with_aberrancy",
        "SVT with aberrancy",
        "broad_regular",
        "Usually 150-250/min",
        "Regular",
        "Often hidden",
        "Broad due to bundle branch block",
        "Variable",
        ["Broad regular tachycardia", "Pre-existing bundle branch block pattern", "No AV dissociation"],
        ["Accessory pathway", "Pre-existing bundle branch block", "Rate-related aberrancy"],
        ["Treat as VT until proven otherwise if unsure", "Seek expert help for differentiation", "Follow the local tachycardia pathway"],
        ["Do not give AV nodal blockers for an undifferentiated broad-complex tachycardia."],
        "SVT with aberrancy is a broad regular tachycardia; when unsure, treat as VT.",
    ),
    _rhythm(
        "polymorphic_vt",
        "Polymorphic ventricular tachycardia",
        "broad_irregular",
        "Fast and variable",
        "Irregular",
        "Absent",
        "Broad and changing",
        "Variable",
        ["Changing QRS morphology", "Irregular broad tachycardia", "May degenerate to VF"],
        ["Ischaemia", "Long QT", "Electrolyte disturbance", "Drugs"],
        ["Check for a pulse", "Defibrillate if pulseless", "Correct electrolytes and ischaemia; follow the local pathway"],
        ["Polymorphic VT can deteriorate rapidly; do not delay defibrillation."],
        "A broad irregular tachycardia with changing QRS morphology is polymorphic VT.",
    ),
    _rhythm(
        "torsades_de_pointes",
        "Torsades de pointes",
        "broad_irregular",
        "Fast and variable",
        "Irregular",
        "Absent",
        "Broad, twisting around the baseline",
        "Variable",
        ["Twisting QRS axis", "Prolonged QT before the event", "Often self-terminating then recurrent"],
        ["Hypomagnesaemia", "Hypokalaemia", "QT-prolonging drugs", "Congenital long QT"],
        ["Give magnesium per protocol", "Stop QT-prolonging drugs and correct electrolytes", "Defibrillate if pulseless; pace overdrive per local pathway"],
        ["Do not give amiodarone for torsades unless the local expert pathway says so."],
        "Torsades is polymorphic VT with a twisting axis and a prolonged QT.",
    ),
    _rhythm(
        "ventricular_fibrillation",
        "Ventricular fibrillation",
        "arrest",
        "Chaotic, no effective rate",
        "Chaotic",
        "Absent",
        "Chaotic",
        "Not applicable",
        ["No identifiable QRS complexes", "Chaotic baseline", "No pulse"],
        ["Ischaemia", "Electrolyte disturbance", "Cardiomyopathy", "Electrocution"],
        ["Start CPR immediately", "Defibrillate per the local ACLS algorithm", "Follow post-arrest care"],
        ["Every minute of delay reduces survival; do not pause for rhythm analysis longer than necessary."],
        "VF is a chaotic arrest rhythm with no effective QRS; start CPR and defibrillate.",
    ),
    _rhythm(
        "asystole",
        "Asystole",
        "arrest",
        "No rate",
        "No electrical activity",
        "Absent",
        "Absent",
        "Not applicable",
        ["Flat line in all leads", "Confirm leads and gain", "No pulse"],
        ["Hypoxia", "Hypovolaemia", "Hyperkalaemia", "Hypothermia", "Toxins"],
        ["Start CPR and follow the local non-shockable arrest algorithm", "Correct reversible causes", "Consider ultrasound only if it does not delay CPR"],
        ["Rule out fine VF and lead disconnection before accepting asystole."],
        "Asystole is a flat line with no pulse; check leads and start CPR.",
    ),
    _rhythm(
        "first_degree_av_block",
        "First-degree AV block",
        "block",
        "Background rate",
        "Regular",
        "Present with a prolonged PR interval",
        "Narrow",
        "Normal",
        ["PR interval above 200 ms", "Every P wave conducts", "No dropped beats"],
        ["High vagal tone", "AV nodal drugs", "Ischaemia", "Myocarditis"],
        ["Review drugs and electrolytes", "Usually no acute treatment if asymptomatic", "Monitor if the PR interval is markedly prolonged"],
        ["A very long PR interval can cause symptoms and may progress."],
        "First-degree AV block has a long PR interval but every P wave conducts.",
    ),
    _rhythm(
        "mobitz_i",
        "Second-degree AV block, Mobitz I",
        "block",
        "Variable",
        "Irregular due to dropped beats",
        "Present; PR progressively lengthens",
        "Narrow",
        "Normal",
        ["Progressive PR prolongation", "Dropped QRS after a P wave", "Usually narrow QRS"],
        ["High vagal tone", "AV nodal drugs", "Inferior MI"],
        ["Review drugs and ischaemia", "Observe if asymptomatic", "Pacing if symptomatic or progressive"],
        ["Mobitz I is often benign but can progress in acute ischaemia."],
        "Mobitz I shows progressive PR lengthening before a dropped beat.",
    ),
    _rhythm(
        "mobitz_ii",
        "Second-degree AV block, Mobitz II",
        "block",
        "Variable",
        "Irregular due to dropped beats",
        "Present with a constant PR interval",
        "Often broad",
        "Variable",
        ["Constant PR interval", "Sudden dropped QRS", "Often broad QRS"],
        ["Infranodal conduction disease", "Anterior MI", "Fibrosis"],
        ["Urgent senior/cardiology review", "Prepare for pacing", "Avoid drugs that worsen conduction"],
        ["Mobitz II can progress suddenly to complete heart block."],
        "Mobitz II drops beats with a constant PR interval and often a broad QRS.",
    ),
    _rhythm(
        "third_degree_av_block",
        "Complete (third-degree) AV block",
        "block",
        "Atrial and ventricular rates independent",
        "Atrioventricular dissociation",
        "Present but not conducted",
        "Broad escape rhythm often",
        "Variable",
        ["P waves and QRS complexes independent", "Slow ventricular escape rate", "No consistent PR interval"],
        ["Ischaemia", "Fibrosis", "Cardiac surgery", "Drug toxicity"],
        ["Assess perfusion and start the bradycardia/pacing pathway", "Stop AV nodal drugs", "Urgent cardiology review"],
        ["Complete heart block is an emergency when the escape rate is slow or the patient is unstable."],
        "AV dissociation with independent P waves and QRS complexes is complete heart block.",
    ),
    _rhythm(
        "lbbb",
        "Left bundle branch block",
        "block",
        "Background rate",
        "Regular",
        "Present if sinus",
        "Broad, predominantly negative V1",
        "Left axis often",
        ["Broad QRS", "Broad notched R in I/V5-V6", "Absent septal Q waves"],
        ["Ischaemia", "Cardiomyopathy", "Fibrosis", "Normal variant"],
        ["Compare with prior ECGs", "Assess for ischaemia using the local Sgarbossa pathway", "Echocardiography if new"],
        ["New LBBB with ischaemic symptoms needs urgent assessment."],
        "LBBB has a broad QRS with negative V1 and broad lateral R waves.",
    ),
    _rhythm(
        "rbbb",
        "Right bundle branch block",
        "block",
        "Background rate",
        "Regular",
        "Present if sinus",
        "Broad, rsR' in V1",
        "Normal or right axis",
        ["Broad QRS", "rsR' pattern in V1", "Wide slurred S in I/V6"],
        ["Right heart strain", "Pulmonary embolism", "Ischaemia", "Normal variant"],
        ["Compare with prior ECGs", "Look for right heart strain or PE", "Echocardiography if new"],
        ["New RBBB with dyspnoea should prompt consideration of PE."],
        "RBBB shows an rsR' in V1 with a wide terminal S in lateral leads.",
    ),
    _rhythm(
        "left_anterior_fascicular_block",
        "Left anterior fascicular block",
        "block",
        "Background rate",
        "Regular",
        "Present if sinus",
        "Narrow or slightly broad",
        "Marked left axis",
        ["Left axis deviation", "qR in I/aVL", "rS in II/III/aVF"],
        ["Fibrosis", "Ischaemia", "Hypertension", "Normal variant"],
        ["Compare with prior ECGs", "Assess for ischaemia and structural disease"],
        ["Left axis deviation has other causes; do not attribute it to fascicular block without the pattern."],
        "Left anterior fascicular block gives marked left axis deviation with qR in I/aVL.",
    ),
    _rhythm(
        "hyperkalaemia_ecg",
        "Hyperkalaemia ECG changes",
        "ischaemia",
        "Variable",
        "Variable",
        "May be lost",
        "May widen",
        "Variable",
        ["Peaked T waves", "PR prolongation", "QRS widening", "Sine-wave pattern in severe cases"],
        ["Renal failure", "Potassium-sparing drugs", "Rhabdomyolysis", "Adrenal insufficiency"],
        ["Check potassium immediately", "Give IV calcium for ECG changes", "Follow the hyperkalaemia playbook"],
        ["ECG changes can be absent despite severe hyperkalaemia."],
        "Peaked T waves with QRS widening suggest severe hyperkalaemia.",
    ),
    _rhythm(
        "anterior_stemi",
        "Anterior STEMI",
        "ischaemia",
        "Variable",
        "Regular or irregular",
        "Present if sinus",
        "Narrow unless conduction disease",
        "Normal",
        ["ST elevation in V2-V4", "Reciprocal changes", "Hyperacute T waves early"],
        ["Acute coronary occlusion", "Coronary spasm", "Takotsubo"],
        ["Activate the STEMI reperfusion pathway immediately", "Give aspirin if not contraindicated", "Monitor for arrhythmia"],
        ["Do not delay reperfusion for further testing in a clear STEMI."],
        "ST elevation in V2-V4 with reciprocal change suggests an anterior STEMI.",
    ),
    _rhythm(
        "inferior_stemi",
        "Inferior STEMI",
        "ischaemia",
        "Variable",
        "Regular or irregular",
        "Present if sinus",
        "Narrow unless conduction disease",
        "Normal",
        ["ST elevation in II, III and aVF", "Reciprocal ST depression in I and aVL", "May have AV block"],
        ["Right coronary occlusion", "Circumflex occlusion"],
        ["Activate the STEMI pathway", "Assess for right ventricular involvement", "Avoid nitrates if hypotensive"],
        ["Inferior STEMI often causes vagally mediated bradycardia and AV block."],
        "ST elevation in II, III and aVF with reciprocal changes is an inferior STEMI.",
    ),
    _rhythm(
        "wellens",
        "Wellens pattern",
        "ischaemia",
        "Background rate",
        "Regular",
        "Present if sinus",
        "Narrow",
        "Normal",
        ["Deep inverted or biphasic T waves in V2-V3", "Minimal ST elevation", "Recent chest pain that has settled"],
        ["Critical proximal LAD stenosis"],
        ["Treat as high-risk acute coronary syndrome", "Urgent cardiology review and admission", "Avoid stress testing"],
        ["Wellens pattern can be missed after pain resolves; do not discharge without senior review."],
        "Deep inverted or biphasic anterior T waves after settled chest pain suggest critical LAD disease.",
    ),
    _rhythm(
        "long_qt",
        "Long QT interval",
        "ischaemia",
        "Background rate",
        "Regular",
        "Present if sinus",
        "Narrow",
        "Normal",
        ["QTc above 450 ms in men or 460 ms in women", "T-wave alternans", "Predisposition to torsades"],
        ["Congenital long QT", "Drugs", "Hypokalaemia", "Hypomagnesaemia"],
        ["Stop QT-prolonging drugs and correct electrolytes", "Review the medication list", "Cardiology/genetics input for suspected congenital long QT"],
        ["QT correction is rate-dependent; use the local validated method."],
        "A prolonged QTc raises the risk of torsades de pointes.",
    ),
    _rhythm(
        "wpw",
        "Wolff-Parkinson-White pattern",
        "inherited",
        "Background rate",
        "Regular",
        "Present if sinus",
        "Narrow with a delta wave",
        "Variable",
        ["Short PR interval", "Delta wave", "Broad QRS with a slurred upstroke"],
        ["Accessory pathway"],
        ["Avoid AV nodal blockers in pre-excited atrial fibrillation", "Cardiology referral for risk assessment", "Discuss ablation"],
        ["WPW can degenerate into a dangerous pre-excited tachycardia."],
        "A short PR interval with a delta wave indicates an accessory pathway.",
    ),
    _rhythm(
        "brugada",
        "Brugada pattern",
        "inherited",
        "Background rate",
        "Regular",
        "Present if sinus",
        "Narrow",
        "Normal",
        ["Coved ST elevation in V1-V2", "RBBB-like morphology", "May be intermittent"],
        ["Genetic channelopathy", "Fever", "Sodium-channel drugs"],
        ["Urgent cardiology review", "Avoid culprit drugs and treat fever", "Family screening"],
        ["An intermittent Brugada pattern can be missed on a single ECG."],
        "Coved ST elevation in V1-V2 with an RBBB-like pattern suggests Brugada syndrome.",
    ),
    _rhythm(
        "paced_rhythm",
        "Ventricular paced rhythm",
        "paced",
        "At the programmed rate",
        "Regular",
        "May be absent or dissociated",
        "Broad with pacing spikes",
        "Variable",
        ["Pacing spikes before QRS", "Broad QRS", "Programmed rate"],
        ["Pacemaker", "Biventricular device", "Temporary pacing"],
        ["Check capture, sensing and the programmed mode", "Assess for pacemaker malfunction", "Use the local paced-ECG ischaemia pathway"],
        ["Do not misinterpret a paced rhythm as VT without checking the device and clinical context."],
        "Pacing spikes with a broad QRS indicate a paced ventricular rhythm.",
    ),
]


_RHYTHM_BY_CODE = {rhythm["code"]: rhythm for rhythm in ECG_RHYTHMS}


def list_ecg_rhythms(category: str | None = None) -> list[dict[str, Any]]:
    category = (category or "").strip().lower() or None
    items = [dict(item) for item in ECG_RHYTHMS]
    if category:
        items = [item for item in items if item["category"] == category]
    return items


def _drill_signature(secret: str, token: str) -> str:
    return hmac.new(secret.encode("utf-8"), token.encode("ascii"), hashlib.sha256).hexdigest()[:32]


def build_ecg_drill(
    *,
    secret: str,
    username: str,
    day: date | None = None,
    index: int = 0,
) -> dict[str, Any]:
    day = day or _today_utc()
    digest = hashlib.sha256(
        f"ecg-drill:{username}:{day.isoformat()}:{max(0, int(index))}".encode("utf-8")
    ).digest()
    target = ECG_RHYTHMS[int.from_bytes(digest[:4], "big") % len(ECG_RHYTHMS)]

    def rank(rhythm: dict[str, Any], prefix: str) -> str:
        raw = (
            f"{prefix}:{target['code']}:{rhythm['code']}:{day.isoformat()}:{max(0, int(index))}"
        ).encode("utf-8")
        return hashlib.sha256(raw).hexdigest()

    same = [r for r in ECG_RHYTHMS if r["code"] != target["code"] and r["category"] == target["category"]]
    other = [r for r in ECG_RHYTHMS if r["code"] != target["code"] and r["category"] != target["category"]]
    same.sort(key=lambda r: rank(r, "same"))
    other.sort(key=lambda r: rank(r, "other"))
    distractors = (same + other)[:3]
    options = [target] + distractors
    options.sort(key=lambda r: rank(r, "option"))

    payload = {
        "v": 1,
        "c": target["code"],
        "o": [option["code"] for option in options],
        "d": day.isoformat(),
    }
    token = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode("utf-8")).decode("ascii")
    token = token.rstrip("=")
    drill_id = f"{token}.{_drill_signature(secret, token)}"
    return {
        "drill_id": drill_id,
        "date": day.isoformat(),
        "stem": (
            f"Rate: {target['rate']}. Rhythm: {target['rhythm']}. "
            f"P waves: {target['p_waves']}. QRS: {target['qrs']}. Axis: {target['axis']}."
        ),
        "question": "Which rhythm is most likely?",
        "options": [{"code": option["code"], "name": option["name"]} for option in options],
        "notice": LEARNING_NOTICE,
    }


def _decode_drill(secret: str, drill_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    try:
        token, signature = str(drill_id).rsplit(".", 1)
        if not hmac.compare_digest(signature, _drill_signature(secret, token)):
            raise ValueError("bad signature")
        padded = token + "=" * (-len(token) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
        if payload.get("v") != 1:
            raise ValueError("bad version")
        target = _RHYTHM_BY_CODE.get(payload.get("c", ""))
        if target is None or not isinstance(payload.get("o"), list):
            raise ValueError("unknown rhythm")
        return payload, target
    except (ValueError, TypeError, KeyError, json.JSONDecodeError):
        raise ToolkitError(
            "This ECG drill is invalid. Start a new drill.",
            status=400,
            code="invalid_drill",
        ) from None


def answer_ecg_drill(
    conn: sqlite3.Connection,
    *,
    drill_id: str,
    selected: Any,
    secret: str,
    username: str,
    role: str,
    region_code: str = "SG",
) -> dict[str, Any]:
    payload, target = _decode_drill(secret, drill_id)
    selected_code = str(selected or "").strip()
    if selected_code not in payload["o"]:
        raise ToolkitError("Select one of the offered ECG options")
    correct = selected_code == target["code"]
    ts = now_iso()
    conn.execute(
        """INSERT INTO clinical_ecg_attempts
           (username, rhythm_code, selected_code, correct, created_at)
           VALUES (?, ?, ?, ?, ?)""",
        (username, target["code"], selected_code, 1 if correct else 0, ts),
    )
    stats = conn.execute(
        """SELECT COUNT(*) AS total, COALESCE(SUM(correct), 0) AS correct
           FROM clinical_ecg_attempts WHERE username = ?""",
        (username,),
    ).fetchone()
    total = int(stats["total"]) if stats else 0
    correct_total = int(stats["correct"]) if stats else 0
    append_audit(
        conn,
        actor=username,
        role=role,
        action="clinical_ecg_drill_answer",
        resource_type="clinical_ecg_rhythm",
        resource_id=target["code"],
        region_code=region_code or "SG",
        detail={"correct": correct},
    )
    conn.commit()
    return {
        "ok": True,
        "correct": correct,
        "selected_code": selected_code,
        "correct_code": target["code"],
        "correct_name": target["name"],
        "explanation": target["teaching"],
        "features": list(target["features"]),
        "cautions": list(target["cautions"]),
        "source_note": target["source_note"],
        "attempts": total,
        "correct_attempts": correct_total,
        "accuracy": round(correct_total / total * 100.0, 1) if total else 0.0,
    }


def ecg_drill_stats(conn: sqlite3.Connection, *, username: str) -> dict[str, Any]:
    row = conn.execute(
        """SELECT COUNT(*) AS total, COALESCE(SUM(correct), 0) AS correct
           FROM clinical_ecg_attempts WHERE username = ?""",
        (username,),
    ).fetchone()
    total = int(row["total"]) if row else 0
    correct = int(row["correct"]) if row else 0
    return {
        "attempts": total,
        "correct_attempts": correct,
        "accuracy": round(correct / total * 100.0, 1) if total else 0.0,
    }


def list_reference_cards(category: str | None = None) -> list[dict[str, Any]]:
    category = (category or "").strip().lower() or None
    cards = [dict(card) for card in REFERENCE_CARDS]
    if category:
        cards = [card for card in cards if card["category"] == category]
    return cards


# ── Daily clinical case ──────────────────────────────────────────────────────


def _case(
    case_id: str,
    category: str,
    stem: str,
    question: str,
    options: list[str],
    correct_index: int,
    explanation: str,
    takeaway: str,
) -> dict[str, Any]:
    return {
        "case_id": case_id,
        "category": category,
        "stem": stem,
        "question": question,
        "options": options,
        "correct_index": correct_index,
        "explanation": explanation,
        "takeaway": takeaway,
    }


CASES: list[dict[str, Any]] = [
    _case(
        "ecg-hyperkalaemia-01",
        "ECG",
        "A 58-year-old with advanced kidney disease has weakness. The ECG shows peaked T waves, a widened QRS, and a sine-wave pattern.",
        "What is the most urgent immediate action?",
        [
            "Start oral potassium binders and reassess in 6 hours",
            "Give a fluid bolus and repeat the ECG tomorrow",
            "Give intravenous calcium for myocardial stabilisation",
            "Arrange routine outpatient dialysis",
        ],
        2,
        "Peaked T waves with QRS widening or a sine-wave pattern indicate severe hyperkalaemia with cardiac instability. Intravenous calcium stabilises the myocardium while insulin-dextrose, beta-agonists, and potassium removal are arranged.",
        "ECG changes in hyperkalaemia are an emergency; calcium protects the heart but does not lower potassium.",
    ),
    _case(
        "ecg-broad-tachy-01",
        "ECG",
        "A 67-year-old collapses with a regular broad-complex tachycardia at 180/min and a systolic BP of 78 mmHg.",
        "What is the safest immediate approach?",
        [
            "Give verapamil to differentiate VT from SVT",
            "Assume ventricular tachycardia and follow the unstable tachycardia pathway",
            "Observe for 30 minutes before deciding",
            "Give oral beta-blockers and discharge",
        ],
        1,
        "An unstable broad-complex tachycardia should be treated as ventricular tachycardia until proven otherwise. Follow the local synchronised cardioversion pathway and avoid verapamil in undifferentiated broad-complex tachycardia.",
        "Unstable broad-complex tachycardia = assume VT and follow the emergency pathway.",
    ),
    _case(
        "ecg-stemi-01",
        "ECG",
        "A 54-year-old smoker has 40 minutes of crushing chest pain. The ECG shows 3 mm ST elevation in V2–V4 with reciprocal changes.",
        "What is the priority?",
        [
            "Give a gastrointestinal cocktail and reassess in 2 hours",
            "Order an outpatient stress test",
            "Treat as musculoskeletal pain",
            "Activate the local STEMI reperfusion pathway immediately",
        ],
        3,
        "Contiguous ST elevation with reciprocal change is a STEMI pattern. Reperfusion is time-critical; activate the local primary PCI or thrombolysis pathway.",
        "STEMI is a time-critical diagnosis; do not delay reperfusion.",
    ),
    _case(
        "neuro-brainstem-01",
        "Neuro",
        "A 61-year-old has sudden vertigo, diplopia, right facial numbness, and left-sided weakness.",
        "Which localisation is most likely?",
        [
            "Brainstem",
            "Left middle cerebral artery",
            "Right frontal lobe",
            "Lumbar nerve root",
        ],
        0,
        "Cranial-nerve findings with contralateral long-tract signs point to a brainstem lesion (crossed findings). Posterior-circulation stroke can be missed early on non-contrast CT.",
        "Crossed cranial-nerve and long-tract signs localise to the brainstem.",
    ),
    _case(
        "neuro-mca-01",
        "Neuro",
        "A 72-year-old has sudden right face and arm weakness with expressive aphasia. Leg strength is relatively preserved.",
        "Which territory is most likely?",
        [
            "Right middle cerebral artery",
            "Brainstem",
            "Left middle cerebral artery",
            "Spinal cord",
        ],
        2,
        "Aphasia with right face/arm-predominant weakness localises to the left MCA territory. Activate the stroke pathway and document onset time.",
        "MCA stroke: face/arm > leg, with aphasia (left) or neglect (right).",
    ),
    _case(
        "neuro-delirium-01",
        "Neuro",
        "An 80-year-old becomes acutely confused and drowsy on day 3 after hip surgery. Attention fluctuates and the family says he was lucid yesterday.",
        "What is the most appropriate first step?",
        [
            "Start a long-term antipsychotic and discharge",
            "Screen for delirium and look for reversible causes",
            "Assume dementia and stop investigating",
            "Restrain the patient to prevent falls",
        ],
        1,
        "Acute fluctuating inattention is delirium until proven otherwise. Look for infection, pain, constipation, urinary retention, drugs, withdrawal, hypoxia, and metabolic causes. Non-drug measures come first.",
        "Delirium is an acute medical problem; find and treat the cause.",
    ),
    _case(
        "risk-curb65-01",
        "Risk",
        "A 70-year-old with pneumonia is confused, has urea 9 mmol/L, respiratory rate 32/min, systolic BP 85 mmHg, and diastolic BP 55 mmHg.",
        "What is the CURB-65 score and risk band?",
        [
            "2 points — low risk",
            "3 points — low risk",
            "0 points — high risk",
            "5 points — high risk",
        ],
        3,
        "Confusion, urea ≥ 7, respiratory rate ≥ 30, low blood pressure, and age ≥ 65 all score. The total is 5, which is high risk and warrants admission and intensive-care assessment.",
        "CURB-65 includes confusion, urea, respiratory rate, blood pressure, and age.",
    ),
    _case(
        "risk-qsofa-01",
        "Risk",
        "A patient with suspected infection has a respiratory rate of 26/min, systolic BP of 95 mmHg, and new confusion.",
        "What is the qSOFA score?",
        [
            "2",
            "3",
            "1",
            "0",
        ],
        1,
        "All three qSOFA items are present: respiratory rate ≥ 22, systolic BP ≤ 100, and altered mentation. A score ≥ 2 should prompt urgent senior review and the sepsis pathway.",
        "qSOFA ≥ 2 is a prompt to escalate, not a standalone diagnosis of sepsis.",
    ),
    _case(
        "renal-egfr-01",
        "Renal",
        "A 60-year-old man has a stable creatinine of 1.0 mg/dL. He is not acutely unwell.",
        "What is the approximate CKD-EPI 2021 eGFR?",
        [
            "About 15 mL/min/1.73m²",
            "About 85 mL/min/1.73m²",
            "About 45 mL/min/1.73m²",
            "About 120 mL/min/1.73m²",
        ],
        1,
        "Using the race-free CKD-EPI 2021 creatinine equation, a 60-year-old man with creatinine 1.0 mg/dL has an eGFR of roughly 85 mL/min/1.73m². Recheck if renal function is changing.",
        "CKD-EPI 2021 is race-free but still an estimate; unstable creatinine needs caution.",
    ),
    _case(
        "electrolyte-ag-01",
        "Electrolytes",
        "Sodium 140 mmol/L, chloride 100 mmol/L, bicarbonate 24 mmol/L.",
        "What is the anion gap?",
        [
            "4 mmol/L",
            "24 mmol/L",
            "40 mmol/L",
            "16 mmol/L",
        ],
        3,
        "Anion gap = Na − (Cl + HCO₃) = 140 − (100 + 24) = 16 mmol/L. A high gap warrants evaluation for lactic acidosis, ketosis, renal failure, or toxins.",
        "Anion gap = sodium − (chloride + bicarbonate).",
    ),
    _case(
        "fluids-maintenance-01",
        "Fluids",
        "A 70 kg adult needs a maintenance fluid estimate using the 4-2-1 rule.",
        "What is the hourly rate?",
        [
            "110 mL/hour",
            "70 mL/hour",
            "210 mL/hour",
            "40 mL/hour",
        ],
        0,
        "4 mL/kg/h for the first 10 kg = 40, 2 mL/kg/h for the next 10 kg = 20, and 1 mL/kg/h for the remaining 50 kg = 50. Total = 110 mL/hour.",
        "Holliday-Segar: 4-2-1 by weight band; it is maintenance, not resuscitation.",
    ),
    _case(
        "fluids-parkland-01",
        "Fluids",
        "A 70 kg adult has 30% TBSA burns. You are estimating initial resuscitation using Parkland.",
        "What is the total 24-hour volume estimate?",
        [
            "2,100 mL",
            "4,200 mL",
            "8,400 mL",
            "12,600 mL",
        ],
        2,
        "Parkland = 4 mL × 70 kg × 30% = 8,400 mL over 24 hours. Half is given in the first 8 hours from the burn time, and the rest over 16 hours, titrated to urine output.",
        "Parkland is a starting estimate; titrate to perfusion and urine output.",
    ),
    _case(
        "antibiotic-stewardship-01",
        "Antibiotics",
        "A stable patient with a susceptible streptococcal cellulitis is started on a broad carbapenem 'just in case'.",
        "What is the best stewardship action?",
        [
            "Continue the carbapenem for 14 days",
            "De-escalate to a narrow agent guided by susceptibilities",
            "Add a second broad-spectrum agent",
            "Stop all antibiotics immediately",
        ],
        1,
        "When susceptibilities allow, de-escalate to the narrowest effective agent. This reduces resistance pressure, C. difficile risk, and toxicity without compromising care.",
        "Start smart, then focus: de-escalate when cultures and clinical course allow.",
    ),
    _case(
        "emergency-hyperkalaemia-02",
        "Emergency",
        "A dialysis patient has potassium 7.2 mmol/L with peaked T waves and a widening QRS. IV access is in place.",
        "What is the first priority?",
        [
            "Give an oral potassium binder and recheck in 6 hours",
            "Start insulin-dextrose before giving calcium",
            "Give intravenous calcium to stabilise the myocardium",
            "Arrange dialysis before any medical therapy",
        ],
        2,
        "Calcium is the first treatment when hyperkalaemia causes ECG changes because it protects the myocardium from arrhythmia. It does not lower potassium, so insulin-dextrose, beta-agonists and potassium removal must follow immediately.",
        "ECG changes in hyperkalaemia: calcium first, then shift and remove potassium.",
    ),
    _case(
        "emergency-anaphylaxis-01",
        "Emergency",
        "A patient develops stridor, widespread urticaria and hypotension minutes after a contrast injection.",
        "What is the most important immediate treatment?",
        [
            "Intravenous antihistamine",
            "Intramuscular adrenaline into the anterolateral thigh",
            "Oral corticosteroid and observation",
            "A fluid bolus alone",
        ],
        1,
        "Intramuscular adrenaline is the first-line treatment for anaphylaxis. Antihistamines and steroids are adjuncts and must never delay adrenaline or airway support.",
        "Anaphylaxis: adrenaline first, adjuncts later.",
    ),
    _case(
        "emergency-dka-01",
        "Emergency",
        "A patient with diabetic ketoacidosis has a potassium of 3.0 mmol/L before insulin has been started.",
        "What should happen before the insulin infusion?",
        [
            "Start insulin immediately and correct potassium later",
            "Give intravenous bicarbonate",
            "Give only rapid 0.9% saline and no potassium",
            "Correct the potassium first",
        ],
        3,
        "Insulin drives potassium into cells and can cause dangerous hypokalaemia. In DKA, potassium below 3.3 mmol/L should be corrected before starting insulin.",
        "Check and correct potassium before insulin in DKA.",
    ),
    _case(
        "emergency-sepsis-01",
        "Emergency",
        "A patient with suspected septic shock arrives with hypotension and a lactate of 4 mmol/L. IV access is available.",
        "What is the best initial sequence?",
        [
            "Take cultures if no delay, then give broad-spectrum antibiotics within 1 hour",
            "Wait for a CT scan before giving antibiotics",
            "Give antihistamine and observe",
            "Withhold fluids in every patient with sepsis",
        ],
        0,
        "Septic shock is time-critical. Obtain cultures without delaying antibiotics, give broad-spectrum cover within 1 hour, and resuscitate with fluids and vasopressors as needed.",
        "Sepsis: cultures without delay, antibiotics within 1 hour, then source control.",
    ),
    _case(
        "emergency-tension-pneumothorax-01",
        "Emergency",
        "A trauma patient becomes profoundly hypotensive with absent breath sounds on the right, distended neck veins and tracheal deviation.",
        "What is the immediate action?",
        [
            "Wait for a portable chest X-ray",
            "Give antibiotics and observe",
            "Perform immediate needle decompression",
            "Order a CT chest",
        ],
        2,
        "Tension pneumothorax is a clinical diagnosis. Immediate needle decompression followed by a chest drain is life-saving; imaging must not delay treatment in an unstable patient.",
        "Tension pneumothorax: decompress first, image later.",
    ),
    _case(
        "emergency-status-epilepticus-01",
        "Emergency",
        "A patient has been convulsing for 6 minutes and has not regained consciousness.",
        "What is the first drug step?",
        [
            "Give oral antiseizure medication",
            "Give a benzodiazepine now",
            "Wait another 30 minutes",
            "Send for CT before any treatment",
        ],
        1,
        "Convulsive status epilepticus is a medical emergency. A benzodiazepine is first-line after airway, oxygen and glucose checks, followed by second-line IV antiseizure therapy if the seizure continues.",
        "Status epilepticus: benzodiazepine first, then second-line therapy.",
    ),
    _case(
        "risk-news2-01",
        "Risk",
        "A ward patient has respiratory rate 26/min, SpO2 90% on oxygen, systolic BP 88 mmHg, pulse 130/min, new confusion, and temperature 38.5 C.",
        "What is the NEWS2 score?",
        [
            "9",
            "12",
            "17",
            "20",
        ],
        2,
        "The components score 3 for respiratory rate, 3 for SpO2, 2 for supplemental oxygen, 3 for systolic BP, 2 for pulse, 3 for new confusion, and 1 for temperature. The total is 17, which is a high-risk score requiring emergency escalation.",
        "NEWS2 of 7 or more, or any single parameter scoring 3, needs urgent escalation.",
    ),
    _case(
        "risk-perc-01",
        "Risk",
        "A 45-year-old with pleuritic pain has heart rate 80/min, SpO2 98%, no leg swelling, no haemoptysis, no recent surgery, no prior VTE and no oestrogen use. Pretest probability is low.",
        "What is the PERC result?",
        [
            "PERC positive (2/8)",
            "PERC negative (0/8)",
            "PERC positive (1/8)",
            "Cannot be calculated",
        ],
        1,
        "No PERC criteria are present, so the rule is negative. In a genuinely low pretest-probability patient, a negative PERC can rule out PE without D-dimer. It must not be applied to high-risk or pregnant patients.",
        "PERC is only for low pretest probability; all eight criteria must be absent.",
    ),
    _case(
        "risk-wells-pe-01",
        "Risk",
        "A 62-year-old has unilateral leg swelling, tachycardia at 112/min, a previous PE, and the clinician thinks PE is the most likely diagnosis.",
        "What is the Wells PE score?",
        [
            "9.0",
            "6.0",
            "4.5",
            "3.0",
        ],
        0,
        "DVT signs score 3, PE most likely scores 3, heart rate above 100 scores 1.5, and previous VTE scores 1.5. The total is 9.0, so PE is likely and definitive imaging should be arranged.",
        "Wells above 4 means PE is likely; proceed to definitive imaging.",
    ),
    _case(
        "risk-heart-01",
        "Risk",
        "A 68-year-old with chest pain has a highly suspicious history, non-specific ECG changes, known hypertension and diabetes, and a troponin between 1 and 3 times the upper limit.",
        "What is the HEART score and risk band?",
        [
            "8 — high risk",
            "5 — intermediate risk",
            "3 — low risk",
            "10 — high risk",
        ],
        0,
        "History scores 2, ECG 1, age 2, risk factors 2 and troponin 1, giving 8. A HEART score of 7-10 is high risk and warrants admission and urgent cardiology assessment.",
        "HEART 7-10 is high risk; 4-6 is intermediate and 0-3 is low.",
    ),
    _case(
        "renal-kdigo-01",
        "Renal",
        "A patient's baseline creatinine is 0.8 mg/dL and the current creatinine is 2.0 mg/dL. Urine output is not available.",
        "What KDIGO AKI stage does the creatinine criterion indicate?",
        [
            "1",
            "3",
            "2",
            "0",
        ],
        2,
        "The current creatinine is 2.5 times baseline. A ratio of 2.0-2.9 times baseline is KDIGO stage 2. Stage 3 would require 3 times baseline, a creatinine of 4.0 mg/dL or more, or renal replacement therapy.",
        "KDIGO creatinine staging: 1.5-1.9x = stage 1, 2.0-2.9x = stage 2, 3x or more = stage 3.",
    ),
    _case(
        "renal-fena-01",
        "Renal",
        "Urine sodium 20 mmol/L, serum sodium 140 mmol/L, urine creatinine 100 mg/dL and serum creatinine 1.0 mg/dL.",
        "What is the FEna and the likely picture?",
        [
            "About 0.14% — pre-renal picture",
            "About 1.4% — intrinsic injury",
            "About 14% — intrinsic injury",
            "About 0.14% — intrinsic injury",
        ],
        0,
        "FEna = (20 x 1.0) / (140 x 100) x 100 = 0.14%. A value below 1% suggests a pre-renal picture, although diuretics, CKD and contrast can mislead.",
        "FEna below 1% suggests pre-renal physiology, but always interpret with the clinical context.",
    ),
    _case(
        "electrolyte-osmolality-01",
        "Electrolytes",
        "Sodium 140 mmol/L, glucose 180 mg/dL and BUN 28 mg/dL.",
        "What is the calculated serum osmolality?",
        [
            "280 mOsm/kg",
            "260 mOsm/kg",
            "320 mOsm/kg",
            "300 mOsm/kg",
        ],
        3,
        "Calculated osmolality = 2 x 140 + 180/18 + 28/2.8 = 280 + 10 + 10 = 300 mOsm/kg.",
        "Calculated osmolality = 2 x Na + glucose/18 + BUN/2.8.",
    ),
    _case(
        "resp-pafi-01",
        "Respiratory",
        "A patient on 40% oxygen has a PaO2 of 80 mmHg.",
        "What is the PaO2/FiO2 ratio and severity band?",
        [
            "320 — mild impairment",
            "400 — normal",
            "200 — severe impairment",
            "150 — moderate impairment",
        ],
        2,
        "PaO2/FiO2 = 80 / 0.40 = 200. A ratio of 200 or below is severe impairment and should prompt ARDS assessment and critical-care escalation.",
        "P/F ratio: 300-400 mild, 200-300 moderate, 200 or below severe.",
    ),
    _case(
        "ecg-afib-01",
        "ECG",
        "The ECG shows a narrow-complex rhythm with no discrete P waves and completely irregular R-R intervals at about 140/min.",
        "What is the most likely rhythm?",
        [
            "Atrial flutter",
            "Atrial fibrillation",
            "Sinus tachycardia",
            "AVNRT",
        ],
        1,
        "An irregularly irregular narrow-complex rhythm without P waves is atrial fibrillation. Assess stability, stroke risk and the need for rate or rhythm control.",
        "Irregularly irregular, no P waves, narrow QRS = atrial fibrillation.",
    ),
    _case(
        "ecg-mobitz-ii-01",
        "ECG",
        "The ECG shows a constant PR interval with occasional P waves that are not followed by a QRS. The QRS is broad.",
        "What is the diagnosis?",
        [
            "First-degree AV block",
            "Mobitz I second-degree block",
            "Complete AV block",
            "Mobitz II second-degree block",
        ],
        3,
        "A constant PR interval with sudden dropped QRS complexes is Mobitz II. It often reflects infranodal disease and can progress suddenly to complete heart block, so urgent cardiology review and pacing readiness are needed.",
        "Mobitz II: constant PR, dropped beats, high risk of complete block.",
    ),
    _case(
        "neuro-abcd2-01",
        "Neuro",
        "A 70-year-old has a 70-minute episode of unilateral weakness, blood pressure 160/95 mmHg, and diabetes.",
        "What is the ABCD2 score and risk band?",
        [
            "5 — moderate risk",
            "7 — high risk",
            "3 — low risk",
            "6 — high risk",
        ],
        1,
        "Age 1, blood pressure 1, unilateral weakness 2, duration 2 and diabetes 1 give 7. ABCD2 of 6-7 is high early stroke risk and warrants urgent specialist assessment.",
        "ABCD2 6-7 is high risk; do not delay TIA workup.",
    ),
    _case(
        "gi-gbs-01",
        "Gastro",
        "A patient with melena has urea 12 mmol/L, haemoglobin 9 g/dL, systolic BP 95 mmHg and heart rate 110/min. There is no hepatic or cardiac disease and no syncope.",
        "What is the Glasgow-Blatchford score?",
        [
            "6",
            "10",
            "14",
            "8",
        ],
        2,
        "Urea 4, haemoglobin 6, systolic BP 2, heart rate 1 and melena 1 give 14. A score of 6 or more is high risk and warrants urgent resuscitation and endoscopy.",
        "Glasgow-Blatchford 6 or more is high risk and needs urgent endoscopy.",
    ),
    _case(
        "obstetric-bishop-01",
        "Obstetric",
        "A term patient has cervix 3-4 cm dilated, 60-70% effaced, station -1, soft consistency and anterior position.",
        "What is the Bishop score and interpretation?",
        [
            "10 — favourable",
            "7 — intermediate",
            "5 — unfavourable",
            "13 — favourable",
        ],
        0,
        "Dilation 2, effacement 2, station 2, consistency 2 and position 2 give 10. A score of 8 or more is favourable for induction.",
        "Bishop 8 or more is favourable; 6-7 is intermediate and 5 or less is unfavourable.",
    ),
    _case(
        "emergency-brainstem-stroke-01",
        "Emergency",
        "A patient has sudden vertigo, diplopia, dysarthria and crossed sensory findings. The non-contrast CT is reported as normal.",
        "What is the most appropriate next step?",
        [
            "Discharge with reassurance",
            "Wait for symptoms to resolve",
            "Give thrombolysis without vascular imaging",
            "Activate the stroke pathway and arrange urgent vascular imaging",
        ],
        3,
        "Posterior-circulation stroke can be invisible on early non-contrast CT. Urgent stroke-team assessment and CTA/MRA are needed to look for basilar or vertebral occlusion and to assess reperfusion options.",
        "A normal early CT does not exclude posterior-circulation stroke.",
    ),
]


def case_for_date(day: date) -> dict[str, Any]:
    return CASES[day.toordinal() % len(CASES)]


def _today_utc() -> date:
    return datetime.now(timezone.utc).date()


def _public_case(case: dict[str, Any]) -> dict[str, Any]:
    return {
        "case_id": case["case_id"],
        "category": case["category"],
        "stem": case["stem"],
        "question": case["question"],
        "options": list(case["options"]),
    }


def leaderboard(conn: sqlite3.Connection, limit: int = 10) -> list[dict[str, Any]]:
    rows = conn.execute(
        """SELECT username, current_streak, longest_streak, total_correct, total_answered
           FROM clinical_learning_progress
           ORDER BY current_streak DESC, total_correct DESC, username ASC
           LIMIT ?""",
        (max(1, min(50, limit)),),
    ).fetchall()
    return [dict(row) for row in rows]


def get_case_of_day(
    conn: sqlite3.Connection,
    *,
    username: str,
    day: date | None = None,
) -> dict[str, Any]:
    day = day or _today_utc()
    case = case_for_date(day)
    answer = conn.execute(
        """SELECT selected_index, correct, created_at FROM clinical_learning_answers
           WHERE username = ? AND case_id = ?""",
        (username, case["case_id"]),
    ).fetchone()
    progress = conn.execute(
        "SELECT * FROM clinical_learning_progress WHERE username = ?",
        (username,),
    ).fetchone()
    payload: dict[str, Any] = {
        "date": day.isoformat(),
        "case": _public_case(case),
        "streak": int(progress["current_streak"]) if progress else 0,
        "longest_streak": int(progress["longest_streak"]) if progress else 0,
        "total_correct": int(progress["total_correct"]) if progress else 0,
        "total_answered": int(progress["total_answered"]) if progress else 0,
        "leaderboard": leaderboard(conn),
        "notice": LEARNING_NOTICE,
    }
    if answer:
        payload["answer"] = {
            "selected_index": int(answer["selected_index"]),
            "correct": bool(answer["correct"]),
            "correct_index": case["correct_index"],
            "explanation": case["explanation"],
            "takeaway": case["takeaway"],
        }
    return payload


def submit_case_answer(
    conn: sqlite3.Connection,
    *,
    username: str,
    selected_index: Any,
    role: str,
    region_code: str = "SG",
    day: date | None = None,
) -> dict[str, Any]:
    day = day or _today_utc()
    case = case_for_date(day)
    try:
        selected = int(selected_index)
    except (TypeError, ValueError):
        raise ToolkitError("selected_index must be a number") from None
    if selected < 0 or selected >= len(case["options"]):
        raise ToolkitError("selected_index is outside the available options")

    existing = conn.execute(
        "SELECT 1 FROM clinical_learning_answers WHERE username = ? AND case_id = ?",
        (username, case["case_id"]),
    ).fetchone()
    if existing:
        raise ToolkitError("Today's case has already been answered", status=409, code="already_answered")

    correct = selected == case["correct_index"]
    progress = conn.execute(
        "SELECT * FROM clinical_learning_progress WHERE username = ?",
        (username,),
    ).fetchone()
    yesterday = (day - timedelta(days=1)).isoformat()
    if progress and progress["last_answered_date"] == yesterday:
        streak = int(progress["current_streak"]) + 1
    elif progress and progress["last_answered_date"] == day.isoformat():
        streak = int(progress["current_streak"])
    else:
        streak = 1
    longest = max(streak, int(progress["longest_streak"]) if progress else 0)
    total_correct = (int(progress["total_correct"]) if progress else 0) + (1 if correct else 0)
    total_answered = (int(progress["total_answered"]) if progress else 0) + 1
    ts = now_iso()

    conn.execute(
        """INSERT INTO clinical_learning_answers
           (username, case_id, answer_date, selected_index, correct, created_at)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (username, case["case_id"], day.isoformat(), selected, 1 if correct else 0, ts),
    )
    conn.execute(
        """INSERT INTO clinical_learning_progress
           (username, current_streak, longest_streak, total_correct, total_answered, last_answered_date, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(username) DO UPDATE SET
             current_streak = excluded.current_streak,
             longest_streak = excluded.longest_streak,
             total_correct = excluded.total_correct,
             total_answered = excluded.total_answered,
             last_answered_date = excluded.last_answered_date,
             updated_at = excluded.updated_at""",
        (username, streak, longest, total_correct, total_answered, day.isoformat(), ts),
    )
    append_audit(
        conn,
        actor=username,
        role=role,
        action="clinical_case_answer",
        resource_type="clinical_learning_case",
        resource_id=case["case_id"],
        region_code=region_code or "SG",
        detail={"correct": correct, "streak": streak, "total_answered": total_answered},
    )
    conn.commit()
    return {
        "ok": True,
        "case_id": case["case_id"],
        "selected_index": selected,
        "correct": correct,
        "correct_index": case["correct_index"],
        "explanation": case["explanation"],
        "takeaway": case["takeaway"],
        "streak": streak,
        "longest_streak": longest,
        "total_correct": total_correct,
        "total_answered": total_answered,
        "leaderboard": leaderboard(conn),
    }


# ── Calculator execution and metadata ────────────────────────────────────────


def _coerce_field(field: dict[str, Any], raw: Any) -> Any:
    key = field["key"]
    label = field["label"]
    kind = field["type"]
    if kind == "bool":
        if isinstance(raw, bool):
            return raw
        if raw is None:
            return False
        return str(raw).strip().lower() in ("1", "true", "yes", "on")
    if kind == "select":
        value = str(raw if raw is not None else "")
        allowed = {str(option["value"]) for option in field["options"]}
        if value not in allowed:
            raise ToolkitError(f"{label} must be one of {sorted(allowed)}")
        return value
    if kind == "number":
        required = field.get("required", True)
        if raw is None or str(raw).strip() == "":
            if not required:
                return None
            raise ToolkitError(f"{label} is required")
        try:
            value = float(raw)
        except (TypeError, ValueError):
            raise ToolkitError(f"{label} must be a number") from None
        if not math.isfinite(value):
            raise ToolkitError(f"{label} must be a finite number")
        if value < field["min"] or value > field["max"]:
            raise ToolkitError(f"{label} must be between {field['min']} and {field['max']}")
        if field.get("integer"):
            if abs(value - round(value)) > 1e-9:
                raise ToolkitError(f"{label} must be a whole number")
            value = int(round(value))
        return value
    raise ToolkitError(f"Unsupported field type for {key}")


def calculate(
    conn: sqlite3.Connection,
    *,
    code: str,
    inputs: dict[str, Any],
    actor: str,
    role: str,
    region_code: str = "SG",
) -> dict[str, Any]:
    spec = CALCULATORS.get((code or "").strip().lower())
    if not spec:
        raise ToolkitError("Unknown calculator", status=404, code="not_found")
    values: dict[str, Any] = {}
    for field in spec["fields"]:
        values[field["key"]] = _coerce_field(field, (inputs or {}).get(field["key"]))
    result = spec["compute"](values)
    payload = {
        "ok": True,
        "tool_code": spec["code"],
        "name": spec["name"],
        "category": spec["category"],
        "result_label": spec["result_label"],
        "result_unit": spec["result_unit"],
        "reference": spec["reference"],
        "safety_notice": SAFETY_NOTICE,
        "inputs": values,
        **result,
    }
    ts = now_iso()
    conn.execute(
        """INSERT INTO clinical_toolkit_usage
           (username, tool_code, result_json, created_at)
           VALUES (?, ?, ?, ?)""",
        (
            actor,
            spec["code"],
            json_dumps({"value": result["value"], "unit": result["unit"], "severity": result["severity"]}),
            ts,
        ),
    )
    append_audit(
        conn,
        actor=actor,
        role=role,
        action="clinical_toolkit_calculate",
        resource_type="clinical_tool",
        resource_id=spec["code"],
        region_code=region_code or "SG",
        detail={"severity": result["severity"]},
    )
    conn.commit()
    return payload


def json_dumps(value: Any) -> str:
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False, sort_keys=True)


def public_calculators() -> list[dict[str, Any]]:
    return [
        {
            "code": spec["code"],
            "name": spec["name"],
            "category": spec["category"],
            "category_label": CATEGORY_LABELS.get(spec["category"], spec["category"]),
            "description": spec["description"],
            "reference": spec["reference"],
            "result_label": spec["result_label"],
            "result_unit": spec["result_unit"],
            "fields": spec["fields"],
        }
        for spec in CALCULATORS.values()
    ]


def toolkit_meta() -> dict[str, Any]:
    reference_counts: dict[str, int] = {}
    for card in REFERENCE_CARDS:
        reference_counts[card["category"]] = reference_counts.get(card["category"], 0) + 1
    playbook_counts: dict[str, int] = {}
    for playbook in PLAYBOOKS:
        playbook_counts[playbook["category"]] = playbook_counts.get(playbook["category"], 0) + 1
    ecg_counts: dict[str, int] = {}
    for rhythm in ECG_RHYTHMS:
        ecg_counts[rhythm["category"]] = ecg_counts.get(rhythm["category"], 0) + 1
    return {
        "safety_notice": SAFETY_NOTICE,
        "learning_notice": LEARNING_NOTICE,
        "categories": [
            {"code": code, "label": label, "count": reference_counts.get(code, 0)}
            for code, label in REFERENCE_CATEGORY_LABELS.items()
        ],
        "calculators": public_calculators(),
        "calculator_count": len(CALCULATORS),
        "case_count": len(CASES),
        "playbook_count": len(PLAYBOOKS),
        "playbook_categories": [
            {"code": code, "label": label, "count": playbook_counts.get(code, 0)}
            for code, label in PLAYBOOK_CATEGORY_LABELS.items()
        ],
        "ecg_rhythm_count": len(ECG_RHYTHMS),
        "ecg_categories": [
            {"code": code, "label": label, "count": ecg_counts.get(code, 0)}
            for code, label in ECG_CATEGORY_LABELS.items()
        ],
        "offline_cache": {
            "supported": True,
            "cached_collections": ["calculators", "references", "playbooks", "ecg_rhythms"],
            "requires_connection": ["calculator execution", "daily case", "ECG drill grading"],
        },
    }
