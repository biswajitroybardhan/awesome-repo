"""One-page Clinician Brief PDF generator and grounded deterministic Hospital Guide."""

from __future__ import annotations

import io
import json
import sqlite3
from typing import Any
from xml.sax.saxutils import escape as xml_escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .db import now_iso
from .regions import get_region
from .security import CryptoBox


def generate_clinician_one_pager_pdf(conn: sqlite3.Connection, crypto: CryptoBox, code: str) -> bytes:
    """Render a clean one-page clinician summary PDF separating measured, missed, and self-reported data."""
    patient = conn.execute("SELECT * FROM patients WHERE code = ?", (code,)).fetchone()
    if not patient:
        raise KeyError(f"Patient {code} not found")

    region = get_region(patient["region_code"])
    obs = conn.execute(
        "SELECT observed_at, display, value_text, unit, source, interpretation FROM observations WHERE code = ? ORDER BY observed_at DESC LIMIT 12",
        (code,),
    ).fetchall()
    orders = conn.execute(
        "SELECT order_uid, medication_name, dose, frequency, status FROM med_orders WHERE code = ?",
        (code,),
    ).fetchall()
    discs = conn.execute(
        "SELECT medication_name, discrepancy_type, severity, status FROM med_discrepancies WHERE code = ? AND status = 'open'",
        (code,),
    ).fetchall()
    studies = conn.execute(
        "SELECT modality, study_type, status, priority, clinician_report, ai_preread_json FROM diagnostic_studies WHERE code = ? ORDER BY ordered_at DESC LIMIT 5",
        (code,),
    ).fetchall()
    proposals = conn.execute(
        "SELECT title, priority, decision, rationale FROM agent_proposals WHERE code = ? ORDER BY id DESC LIMIT 5",
        (code,),
    ).fetchall()
    days = conn.execute(
        "SELECT date, completeness FROM day_records WHERE code = ? ORDER BY date DESC LIMIT 14",
        (code,),
    ).fetchall()

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=28, rightMargin=28, topMargin=26, bottomMargin=26)
    styles = getSampleStyleSheet()
    h1 = styles["Heading2"]
    h2 = styles["Heading4"]
    body = styles["BodyText"]
    body.fontSize = 9
    body.leading = 11.5

    story = []
    story.append(Paragraph(f"<b>KHAI Hospital OS — Clinician One-Page Brief ({code})</b>", h1))
    story.append(
        Paragraph(
            f"Region Profile: {region['name']} ({region['code']}) · Ward/Clinic: {patient['ward_or_clinic']} · "
            f"Age Band: {patient['age_band']} · Risk Tier: {patient['risk_tier'].upper()} · Generated: {now_iso()}",
            body,
        )
    )
    story.append(
        Paragraph(
            "<i>Governance Notice: Software reads first, humans decide. Self-reported home entries and automated flags are review prompts, not standalone diagnoses.</i>",
            body,
        )
    )
    story.append(Spacer(1, 8))

    comp_cnt = sum(1 for d in days if d["completeness"] == "complete")
    story.append(Paragraph(f"<b>1. Record Completeness (Last {len(days)} logged days):</b> {comp_cnt} complete", h2))

    # Observations table
    story.append(Paragraph("<b>2. Recent Clinical & Home Observations (LOINC / Measured)</b>", h2))
    obs_data = [["Date/Time", "Observation", "Value", "Source", "Flag"]]
    for o in obs[:8]:
        obs_data.append([o["observed_at"][:16], o["display"][:34], f"{o['value_text']} {o['unit']}", o["source"], o["interpretation"]])
    if len(obs_data) == 1:
        obs_data.append(["-", "No observations recorded", "-", "-", "-"])
    t_obs = Table(obs_data, colWidths=[92, 175, 95, 80, 45])
    t_obs.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1f3a3d")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cccccc")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ]
        )
    )
    story.append(t_obs)
    story.append(Spacer(1, 6))

    # Closed-loop medication
    story.append(Paragraph("<b>3. Closed-Loop Medication & Open Discrepancies</b>", h2))
    med_lines = [f"• {m['medication_name']} — {m['dose']} {m['frequency']} [{m['status']}]" for m in orders] or ["• No active orders."]
    for d in discs:
        med_lines.append(f"• <b>DISCREPANCY ({d['severity'].upper()})</b>: {d['medication_name']} — {d['discrepancy_type']}")
    story.append(Paragraph("<br/>".join(med_lines), body))
    story.append(Spacer(1, 6))

    # Imaging / Pathology
    story.append(Paragraph("<b>4. Radiology / Pathology Studies & MDT Status</b>", h2))
    st_lines = []
    for s in studies:
        rep = s["clinician_report"] or json.loads(s["ai_preread_json"] or "{}").get("findings", "Pending")
        st_lines.append(f"• [{s['modality']}] {s['study_type']} ({s['status']}): {rep[:120]}")
    if not st_lines:
        st_lines = ["• No imaging or pathology studies on file."]
    story.append(Paragraph("<br/>".join(st_lines), body))
    story.append(Spacer(1, 6))

    # Agent Proposals
    story.append(Paragraph("<b>5. Multi-Agent Triage Prompts (Human Sign-Off Required)</b>", h2))
    prop_lines = [f"• [{p['priority'].upper()} · {p['decision']}] {p['title']}: {p['rationale'][:130]}" for p in proposals] or ["• No pending agent prompts."]
    story.append(Paragraph("<br/>".join(prop_lines), body))

    doc.build(story)
    return buf.getvalue()


def generate_purchase_receipt_pdf(order: dict[str, Any]) -> bytes:
    """Render a consumer/buyer PDF purchase receipt and activation certificate."""
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=32, rightMargin=32, topMargin=30, bottomMargin=30)
    styles = getSampleStyleSheet()
    h1 = styles["Heading2"]
    body = styles["BodyText"]
    body.fontSize = 10
    body.leading = 14

    story = [
        Paragraph("<b>KHAI — Official Purchase Receipt &amp; Activation Certificate</b>", h1),
        Paragraph(f"Seller: Biswajit Roy Bardhan / Khai Foods Pvt Ltd · Order: <b>{order['order_uid']}</b> · Invoice: <b>{order['invoice_uid']}</b>", body),
        Spacer(1, 10),
    ]
    rows = [
        ["Field", "Detail"],
        ["Buyer", f"{xml_escape(str(order['buyer_name']))} ({xml_escape(str(order['buyer_email']))})"],
        ["Plan", f"{order['plan_code']} ({order['billing_cycle']})"],
        ["Region / Currency", f"{order['region_code']} / {order['currency']}"],
        ["Subtotal", f"{order['currency']} {order['subtotal']:.2f}"],
        ["Tax", f"{order['currency']} {order['tax_amount']:.2f}"],
        ["Total Paid", f"{order['currency']} {order['total_amount']:.2f}"],
        ["Order Status", f"{order['status']} (Mode: {order['provider_mode']})"],
        ["License Key", order.get("license_key") or "Pending settlement"],
        ["Participant Code", order.get("participant_code") or "Pending settlement"],
        ["Issued / Paid At", order.get("paid_at") or order.get("created_at")],
    ]
    tbl = Table(rows, colWidths=[150, 360])
    tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#14534d")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cccccc")),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ]
        )
    )
    story.append(tbl)
    story.append(Spacer(1, 12))
    story.append(
        Paragraph(
            "<i>Important: KHAI is a personal health-logging and clinician-review platform, not a medical device. "
            "14-day refund available on annual plans; cancel monthly plans anytime.</i>",
            body,
        )
    )
    doc.build(story)
    return buf.getvalue()


def generate_patient_emergency_card_pdf(conn: sqlite3.Connection, code: str) -> bytes:
    """Render a 1-page printable Patient Emergency & Medication Card PDF."""
    code = code.upper()
    patient = conn.execute("SELECT * FROM patients WHERE code = ?", (code,)).fetchone()
    if not patient:
        raise KeyError(f"Patient {code} not found")

    orders = conn.execute(
        """SELECT o.medication_name, o.dose, o.frequency, p.food_relation, p.high_alert
           FROM med_orders o
           LEFT JOIN med_admin_plans p ON p.order_uid = o.order_uid
           WHERE o.code = ? AND o.status = 'active'""",
        (code,),
    ).fetchall()

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=32, rightMargin=32, topMargin=28, bottomMargin=28)
    styles = getSampleStyleSheet()
    h1 = styles["Heading2"]
    h2 = styles["Heading4"]
    body = styles["BodyText"]
    body.fontSize = 10
    body.leading = 13

    story = [
        Paragraph(f"<b>KHAI Patient Emergency &amp; Medication Card — {code}</b>", h1),
        Paragraph(
            f"Clinic/Ward: {patient['ward_or_clinic']} · Region: {patient['region_code']} · "
            f"Age Band: {patient['age_band']} · Conditions: {patient['conditions_json']}",
            body,
        ),
        Spacer(1, 8),
        Paragraph("<b>Active Medications &amp; Food Timing</b>", h2),
    ]
    rows = [["Medication", "Dose & Frequency", "Food Relation", "Alert"]]
    for o in orders:
        rows.append(
            [
                o["medication_name"],
                f"{o['dose']} ({o['frequency']})",
                o["food_relation"] or "any",
                "HIGH ALERT" if o["high_alert"] else "Standard",
            ]
        )
    if len(rows) == 1:
        rows.append(["No active medications recorded", "-", "-", "-"])
    tbl = Table(rows, colWidths=[160, 170, 100, 80])
    tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#9e2a2b")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cccccc")),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ]
        )
    )
    story.append(tbl)
    story.append(Spacer(1, 10))
    story.append(
        Paragraph(
            f"<b>Assigned Clinician:</b> {patient['assigned_clinician'] or 'Care Team'} · Generated: {now_iso()}<br/>"
            "<i>Bring this card to emergency visits or pharmacy refills. Not a substitute for physician medical records.</i>",
            body,
        )
    )
    doc.build(story)
    return buf.getvalue()


GUIDE_INTENTS: list[dict[str, Any]] = [
    {
        "id": "medical_refusal",
        "keywords": ["diagnose", "diagnosis", "prescribe", "dosage", "change dose", "cancer", "heart attack", "emergency", "medicine should i take", "cure", "treat me"],
        "response": {
            "en": "KHAI Guide cannot diagnose conditions, interpret personal readings clinically, or prescribe/change medication doses. If you feel unwell or have urgent symptoms, contact your hospital clinician or emergency services immediately.",
            "zh-CN": "KHAI 指南无法提供疾病诊断、临床指标判读或调整用药剂量。如感不适或出现紧急症状，请立即联系您的主治医生或急救服务。",
            "hi": "KHAI गाइड रोग का निदान नहीं कर सकता, रीडिंग की चिकित्सीय व्याख्या नहीं कर सकता और दवा की खुराक नहीं बदल सकता। यदि आप अस्वस्थ महसूस कर रहे हैं तो तुरंत अपने डॉक्टर या आपातकालीन सेवा से संपर्क करें।",
        },
        "refusal": True,
    },
    {
        "id": "closed_loop_meds",
        "keywords": ["medication", "dispense", "qr", "handover", "discrepancy", "skipped", "pharmacy", "erx"],
        "response": {
            "en": "Closed-loop medication tracks 5 checkpoints: (1) Signed MedicationRequest order, (2) Pharmacy MedicationDispense with QR token, (3) Handover confirmation, (4) Daily patient taken/skipped/changed log, and (5) Pharmacist/Clinician discrepancy resolution. Discrepancies are never auto-corrected.",
            "zh-CN": "闭环用药管理追踪 5 个节点：(1) 医生签署医嘱 (MedicationRequest)，(2) 药房配药及二维码令牌，(3) 发药交接确认，(4) 患者每日服药/漏服/变更记录，(5) 药师与医生差异核查。系统绝不自动修改处方。",
            "hi": "क्लोज़्ड-लूप दवा प्रणाली 5 चरण ट्रैक करती है: (1) डॉक्टर का ऑर्डर, (2) फार्मेसी डिस्पेंस व QR टोकन, (3) हैंडओवर पुष्टि, (4) मरीज़ द्वारा ली/छूटी/बदली दवा का लॉग, और (5) फार्मासिस्ट/डॉक्टर द्वारा विसंगति समाधान।",
        },
        "refusal": False,
    },
    {
        "id": "hl7_fhir",
        "keywords": ["hl7", "fhir", "pacs", "brownfield", "greenfield", "interoperability", "nehr", "abdm", "my health record", "sync"],
        "response": {
            "en": "KHAI Hospital OS bridges both brownfield legacy hospitals (HL7 v2 ORU^R01, ORM^O01, ADT^A01 + DICOM/RIS hooks) and greenfield platforms (FHIR R4 Bundles, $everything export, AU Core / SG NEHR / CN-Core / ABDM adapters, plus khai-sync-v2 mobile offline sync).",
            "zh-CN": "KHAI 智慧医院平台同时支持传统医院存量系统（HL7 v2 ORU/ORM/ADT 与 PACS/RIS 桥接）和新一代标准架构（FHIR R4、$everything 导出及多国合规适配器），并兼容移动端离线同步。",
            "hi": "KHAI हॉस्पिटल OS पुराने अस्पताल सिस्टम (HL7 v2 ORU/ORM/ADT) और आधुनिक मानकों (FHIR R4, $everything एक्सपोर्ट, क्षेत्रीय अनुपालन एडाप्टर) तथा मोबाइल ऑफ़लाइन सिंक दोनों को जोड़ता है।",
        },
        "refusal": False,
    },
    {
        "id": "agents_mdt",
        "keywords": ["agent", "triage", "mdt", "radiology", "pathology", "ai", "hallucination", "override"],
        "response": {
            "en": "Five deterministic clinical/ops agents run inside KHAI: Triage & Deterioration, Closed-Loop Medication, Radiology/Pathology & MDT Orchestrator, Internet-Hospital Follow-Up, and Ops QC. Every prompt links to exact source observations and requires clinician Accept/Edit/Reject sign-off.",
            "zh-CN": "平台内置五大临床与运营智能体：分诊预警、闭环用药核查、影像病理与多学科会诊 (MDT) 编排、互联网医院随访以及质控指标监控。所有提示均附带原始证据链并需医生人工签字确认。",
            "hi": "KHAI में पांच एजेंट कार्य करते हैं: ट्रायेज, क्लोज़्ड-लूप दवा, रेडियोलॉजी/पैथोलॉजी व MDT, इंटरनेट-अस्पताल फॉलो-अप, और गुणवत्ता नियंत्रण। हर सुझाव के साथ प्रमाण लिंक होता है और डॉक्टर की स्वीकृति अनिवार्य है।",
        },
        "refusal": False,
    },
    {
        "id": "privacy_consent",
        "keywords": ["privacy", "consent", "audit", "pipl", "pdpa", "dpdp", "gdpr", "hipaa", "encryption", "mrn"],
        "response": {
            "en": "Patient payloads are encrypted at rest with Fernet (AES-128-CBC + HMAC-SHA256). Pseudonymous participant codes stay separate from hospital MRNs unless explicit consent is recorded. Every action is appended to a tamper-evident SHA-256 hash-chained audit log.",
            "zh-CN": "患者数据在静态存储时经过加密保护；仅在获得明确知情同意后才会将医院病历号与匿名代码关联。所有操作均写入防篡改的 SHA-256 哈希链审计日志。",
            "hi": "मरीज़ का डेटा एन्क्रिप्टेड रहता है और बिना स्पष्ट सहमति के अस्पताल MRN से नहीं जोड़ा जाता। हर गतिविधि SHA-256 हैश-चेन ऑडिट लॉग में सुरक्षित दर्ज होती है।",
        },
        "refusal": False,
    },
]


def answer_grounded_guide(question: str, lang: str = "en") -> dict[str, Any]:
    """Deterministic grounded lookup — zero generative AI hallucination."""
    q = (question or "").strip().lower()
    norm_lang = "zh-CN" if lang.startswith("zh") else ("hi" if lang == "hi" else "en")

    if not q:
        return {
            "intent": "welcome",
            "refusal": False,
            "grounded": True,
            "answer": {
                "en": "Ask about closed-loop medication, HL7 v2 / FHIR R4 integration, multi-agent MDT workflows, or privacy/consent governance.",
                "zh-CN": "您可以询问闭环用药、HL7 v2 / FHIR R4 接口、多学科 MDT 智能体流程，或隐私与知情同意治理。",
                "hi": "आप क्लोज़्ड-लूप दवा, HL7 v2 / FHIR R4 इंटीग्रेशन, मल्टी-एजेंट MDT वर्कफ़्लो, या गोपनीयता/सहमति के बारे में पूछ सकते हैं।",
            }[norm_lang],
        }

    for intent in GUIDE_INTENTS:
        if any(kw in q for kw in intent["keywords"]):
            return {
                "intent": intent["id"],
                "refusal": intent["refusal"],
                "grounded": True,
                "answer": intent["response"].get(norm_lang, intent["response"]["en"]),
            }

    return {
        "intent": "fallback",
        "refusal": False,
        "grounded": True,
        "answer": {
            "en": "KHAI Guide only answers verified operational questions about hospital workflows, HL7/FHIR integration, closed-loop medication, MDT orchestration, and audit governance. For clinical care questions, consult the assigned clinician.",
            "zh-CN": "KHAI 指南仅回答关于医院工作流、HL7/FHIR 接口、闭环用药、MDT 编排和审计治理的已核实问题。临床诊疗问题请咨询主治医生。",
            "hi": "KHAI गाइड केवल अस्पताल वर्कफ़्लो, HL7/FHIR, क्लोज़्ड-लूप दवा और ऑडिट से जुड़े सत्यापित प्रश्नों का उत्तर देता है। चिकित्सीय सलाह के लिए डॉक्टर से संपर्क करें।",
        }[norm_lang],
    }


def generate_b2b_proposal_pdf(lead: dict[str, Any], quote: dict[str, Any]) -> bytes:
    """Render a concise 1-page localized B2B Pilot & Commercial Proposal PDF (no PHI)."""
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=32, rightMargin=32, topMargin=28, bottomMargin=28)
    styles = getSampleStyleSheet()
    h1 = styles["Heading2"]
    body = styles["BodyText"]
    body.fontSize = 10
    body.leading = 14

    sym = quote.get("symbol", "")
    story = [
        Paragraph("<b>KHAI Hospital OS — Commercial &amp; Shadow-Pilot Proposal</b>", h1),
        Paragraph(
            f"Prepared for: <b>{xml_escape(str(lead.get('organization', 'Hospital Partner')))}</b> "
            f"({xml_escape(str(lead.get('contact_name', '')))} · {xml_escape(str(lead.get('role_title') or 'Leadership'))}) "
            f"· Ref: <b>{xml_escape(str(lead.get('lead_uid', '')))}</b>",
            body,
        ),
        Spacer(1, 10),
    ]
    rows = [
        ["Proposal Element", "Detail"],
        ["Recommended Package", f"{quote.get('recommended_plan_name')} ({quote.get('recommended_plan_code')})"],
        ["Entry Motion", str(quote.get("entry_motion", ""))],
        ["Region / Currency", f"{quote.get('region_code')} / {quote.get('currency')}"],
        ["Monthly Rate", f"{sym}{quote.get('monthly_rate_local')}/mo"],
        ["Annual Rate (15% savings)", f"{sym}{quote.get('annual_monthly_rate_local')}/mo billed annually"],
        [
            "Integration Onboarding",
            ", ".join(f"{a['name']} ({sym}{a['local_amount']} one-time)" for a in (quote.get("one_time_addons") or []))
            or "Self-serve FHIR R4 / ABDM / HL7 v2 standard endpoints",
        ],
        ["Estimated Bed Scale", xml_escape(str(lead.get("bed_count") or "Clinic / Outpatient Cohort"))],
        ["Current System Context", xml_escape(str(lead.get("current_system") or "Brownfield HL7 / FHIR / standalone"))],
    ]
    tbl = Table(rows, colWidths=[165, 345])
    tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#14534d")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cccccc")),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ]
        )
    )
    story.append(tbl)
    story.append(Spacer(1, 10))
    story.append(
        Paragraph(
            "<i>Boundary: Clinician-in-the-loop workflow &amp; interoperability middleware only. Zero autonomous "
            "prescribing/dispensing/diagnosis/booking, zero third-party data resale, and subject to local DPIA/MSA execution.</i>",
            body,
        )
    )
    doc.build(story)
    return buf.getvalue()
