# -*- coding: utf-8 -*-
"""Snehasish Roy - single-page CV set (DOCX + PDF) for four markets."""
import io
import os

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

from reportlab.lib import colors
from reportlab.lib.enums import TA_JUSTIFY
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (BaseDocTemplate, Frame, HRFlowable, KeepTogether,
                                PageTemplate, Paragraph, Spacer, Table, TableStyle)

OUT = os.path.dirname(os.path.abspath(__file__))
NAVY = "1F3864"
ACCENT = "2F5496"
GREY = "444444"

NAME = "Snehasish Roy"
CONTACT = ("Kolkata, West Bengal, India  \u00b7  +91 95478 66427  \u00b7  "
           "snehasishroy95@gmail.com")
EMP = "Mira Enterprises"

HEADLINE = {
    "master": ("Stores Keeping  \u00b7  Inventory Management  \u00b7  Purchase Support  "
               "\u00b7  Zoho, GeM & SAFAL"),
    "lu": ("Stores & Inventory Management  \u00b7  Purchase Support  \u00b7  E-Procurement Systems  "
           "\u00b7  Steel Industry Materials"),
    "jp": ("Stores Keeping  \u00b7  Inventory Management  \u00b7  Purchase Support  "
           "\u00b7  Konoike Group exposure"),
    "anz": ("Stores & Inventory Management  \u00b7  Purchase Support  \u00b7  E-Procurement Systems"),
}

PROFILE = {
    "master": ("Store, purchase and computer assistant with close to eight years in the materials management "
               "department of a large integrated steel plant \u2014 Ferro Scrap Nigam Ltd (FSNL), a Government of "
               "India Miniratna PSU now part of Japan's Konoike Group. Deployed continuously at the SAIL IISCO Steel "
               "Plant site since November 2018 through successive site contractors. The store holds around \u20b980 "
               "lakh of stock at each month end across more than 1,000 line items and issues around 60,000 litres of "
               "diesel a month; the purchase side handles around 40 indents a month. MBA in Supply Chain & "
               "Logistics, plus a B.Tech in Computer Science."),
    "lu": ("Store, purchase and computer assistant with close to eight years in the materials management "
           "department of a large integrated steel plant \u2014 Ferro Scrap Nigam Ltd (FSNL), a Government of India "
           "Miniratna PSU now part of Japan's Konoike Group. Deployed continuously at the SAIL IISCO Steel Plant "
           "site since November 2018 through successive site contractors. The store holds around \u20b980 lakh of "
           "stock at each month end across more than 1,000 line items and issues around 60,000 litres of diesel a "
           "month; purchase work runs at around 40 indents a month on the Zoho, GeM and SAFAL portals. MBA in "
           "Supply Chain & Logistics, plus a B.Tech in Computer Science."),
    "jp": ("Store, purchase and computer assistant with close to eight years in the materials management "
           "department of a large integrated steel plant \u2014 Ferro Scrap Nigam Ltd (FSNL), a Government of India "
           "Miniratna PSU acquired by the Konoike Group in 2024. Continuous deployment at the SAIL IISCO Steel Plant "
           "site since November 2018 through successive site contractors, including the period after the "
           "acquisition. The store holds around \u20b980 lakh of stock at each month end across more than 1,000 "
           "line items and issues around 60,000 litres of diesel a month. MBA in Supply Chain & Logistics, plus a "
           "B.Tech in Computer Science."),
    "anz": ("Store, purchase and computer assistant with close to eight years in the materials management "
            "department of a large integrated steel plant \u2014 Ferro Scrap Nigam Ltd (FSNL), a Government of India "
            "Miniratna PSU now part of Japan's Konoike Group. Deployed continuously at the SAIL IISCO Steel Plant "
            "site since November 2018 through successive site contractors. The store holds around \u20b980 lakh of "
            "stock at each month end across more than 1,000 line items and issues around 60,000 litres of diesel a "
            "month, with purchase work at around 40 indents a month. MBA in Supply Chain & Logistics, plus a B.Tech "
            "in Computer Science."),
}

SKILLS = [
    ("Stores Keeping",
     "receipt of materials, checking against purchase orders and delivery challans, inspection coordination, "
     "storage and location control, issue against indents, bin cards and stock ledger"),
    ("Inventory Management",
     "FIFO issue and valuation, stock records for 1,000+ line items, reorder monitoring, periodic physical "
     "verification of stock, reconciliation of store records, stock statements and reporting"),
    ("Purchase Support",
     "purchase indents (around 40 a month), enquiries and quotations, comparative statements, purchase order "
     "preparation, delivery follow-up with suppliers, goods receipt notes, bill processing"),
    ("Computer & Portals",
     "Zoho, GeM (Government e-Marketplace), SAFAL; MS Excel and Word, data entry and reporting; "
     "C / C++ / Java (B.Tech Computer Science)"),
    ("Documentation & Audit",
     "purchase and stores files, inspection reports, vendor records, providing records and clarifications for "
     "internal and statutory audit"),
]

EXPERIENCE = [
    ("Received materials into stores and checked them against purchase orders and delivery challans, routing them "
     "for inspection before acceptance."),
    ("Held around \u20b980 lakh of stock at each month end across more than 1,000 line items \u2014 including "
     "approximately \u20b930 lakh of automotive vehicle spares and \u20b910 lakh of operational consumables and "
     "lubricants kept available for daily use \u2014 stored by location with bin cards and stock ledger entries "
     "maintained."),
    ("Issued materials against indents on a FIFO basis and handled diesel consumption of around 60,000 litres a "
     "month, carrying out periodic physical verification and reconciling differences between store records and "
     "physical balances."),
    ("Prepared purchase documents \u2014 indents, enquiries, comparative statements and purchase orders \u2014 "
     "averaging around 40 indents a month, and followed up with suppliers on delivery."),
    ("Worked on the Zoho, GeM (Government e-Marketplace) and SAFAL portals for procurement and related "
     "documentation."),
    ("Handled the computer-side work of the stores and purchase office: data entry, stock statements and reports in "
     "MS Excel, and maintenance of stores and purchase records."),
    ("Kept purchase and stores files in order and provided records and clarifications during internal and statutory "
     "audits."),
]

EDUCATION = [
    ("MBA \u2014 Supply Chain & Logistics / Materials Management", "2022 \u2013 2024",
     "ISBM University \u2014 completed while in full-time employment."),
    ("B.Tech \u2014 Computer Science & Engineering", "2017",
     "Maulana Abul Kalam Azad University of Technology (MAKAUT) \u2014 CGPA 7.72 / 10."),
    ("Senior Secondary (CBSE) 65%  \u00b7  Secondary (CBSE) 76%", "",
     "Burnpur Riverside School, Burnpur \u2014 2013 / 2011."),
]

EXTRA = ("National Certificate in Modular Employable Skills (NCVT)  \u00b7  Vocational training in Java Core and "
         "Android development (Ardent, Sikharthy)  \u00b7  Internet of Things workshop, TCS Innovation Lab.")

MOBILITY = {
    "master": [("Availability", "Open to international relocation; requires employer-sponsored work authorisation.")],
    "lu": [("Work authorisation", "Indian national \u2014 requires an employer-sponsored permit; profile aligns with "
                                   "the EU Blue Card (highly qualified worker). Open to relocation to Luxembourg and "
                                   "the Greater Region.")],
    "jp": [("Availability", "Open to relocation to Japan and to internal mobility within the Konoike Group.")],
    "anz": [("Work rights", "Indian citizen \u2014 seeking employer sponsorship under the skilled migration pathway "
                            "(Supply Chain / Procurement Manager occupations); open to regional placements.")],
}

PERSONAL = {
    "master": ("Nationality: Indian  \u00b7  Date of birth: 25 September 1994  \u00b7  "
               "Languages: English, Hindi, Bengali"),
    "lu": ("Nationality: Indian  \u00b7  Date of birth: 25 September 1994  \u00b7  "
           "Languages: English, Hindi, Bengali"),
    "jp": ("Nationality: Indian  \u00b7  Date of birth: 25 September 1994  \u00b7  "
           "Languages: English, Hindi, Bengali"),
}

JP_SUMMARY = ("鉄鋼工場の資材管理部門で8年近く、倉庫管理・在庫管理・購買業務に従事。1,000品目以上の在庫と"
              "月約40件の購買依頼を担当。Zoho・GeM・SAFALなどの電子購買システムを日常業務で使用。"
              "ISBM大学でMBA（サプライチェーン・ロジスティクス）を取得。")


# ------------------------------------------------------------------ PDF
def _jp_font():
    for path, idx in [(r"C:\Windows\Fonts\YuGothM.ttc", 0),
                      (r"C:\Windows\Fonts\meiryo.ttc", 0),
                      (r"C:\Windows\Fonts\msgothic.ttc", 0)]:
        if os.path.exists(path):
            try:
                pdfmetrics.registerFont(TTFont("JPGothic", path, subfontIndex=idx))
                return "JPGothic"
            except Exception:
                pass
    try:
        from reportlab.pdfbase.cidfonts import UnicodeCIDFont
        pdfmetrics.registerFont(UnicodeCIDFont("HeiseiKakuGo-W5"))
        return "HeiseiKakuGo-W5"
    except Exception:
        return None


JPDFONT = _jp_font()


def _ui_fonts():
    """Embed a Unicode TTF so the PDF text extracts cleanly in ATS systems."""
    cands = [
        ("Calibri", r"C:\Windows\Fonts\calibri.ttf", r"C:\Windows\Fonts\calibrib.ttf"),
        ("SegoeUI", r"C:\Windows\Fonts\segoeui.ttf", r"C:\Windows\Fonts\segoeuib.ttf"),
        ("DejaVu", r"C:\Windows\Fonts\DejaVuSans.ttf", r"C:\Windows\Fonts\DejaVuSans-Bold.ttf"),
    ]
    for label, reg_path, bold_path in cands:
        if os.path.exists(reg_path) and os.path.exists(bold_path):
            try:
                pdfmetrics.registerFont(TTFont(label, reg_path))
                pdfmetrics.registerFont(TTFont(label + "-Bold", bold_path))
                from reportlab.lib.fonts import addMapping
                addMapping(label, 0, 0, label)
                addMapping(label, 1, 0, label + "-Bold")
                addMapping(label, 0, 1, label)
                addMapping(label, 1, 1, label + "-Bold")
                return label, label + "-Bold"
            except Exception:
                pass
    return "Helvetica", "Helvetica-Bold"


F_REG, F_BOLD = _ui_fonts()


def build_pdf(variant, path, fs):
    lead = fs * 1.27
    LM = RM = 16 * mm
    TM, BM = 11 * mm, 11 * mm
    CW = A4[0] - LM - RM

    reg, bold = F_REG, F_BOLD
    navy = colors.HexColor("#" + NAVY)

    s_name = ParagraphStyle("n", fontName=bold, fontSize=20, leading=21, textColor=navy, spaceAfter=1.5)
    s_head = ParagraphStyle("hd", fontName=reg, fontSize=8.4, leading=10.4, textColor=colors.HexColor("#3A3A3A"))
    s_contact = ParagraphStyle("c", fontName=reg, fontSize=8.3, leading=10.2, textColor=colors.HexColor("#3A3A3A"))
    s_h = ParagraphStyle("h", fontName=bold, fontSize=8.9, leading=10.2, textColor=navy,
                         spaceBefore=5, spaceAfter=2, keepWithNext=1)
    s_body = ParagraphStyle("b", fontName=reg, fontSize=fs, leading=lead, alignment=TA_JUSTIFY,
                            textColor=colors.HexColor("#1A1A1A"))
    s_bul = ParagraphStyle("bl", parent=s_body, leftIndent=8, bulletIndent=0.5, spaceAfter=1.4)
    s_kv = ParagraphStyle("kv", parent=s_body, spaceAfter=1.4, alignment=0)
    s_role = ParagraphStyle("r", fontName=bold, fontSize=fs + 0.5, leading=lead + 0.4,
                            textColor=colors.HexColor("#111111"))
    s_date = ParagraphStyle("d", fontName=reg, fontSize=fs - 0.3, leading=lead + 0.4,
                            textColor=colors.HexColor("#5A5A5A"), alignment=2)
    s_sub = ParagraphStyle("s", fontName=reg, fontSize=fs - 0.6, leading=lead - 0.3,
                           textColor=colors.HexColor("#3F3F3F"), spaceAfter=1.2)
    s_jp = ParagraphStyle("jp", fontName=JPDFONT or reg, fontSize=fs, leading=lead + 1.2,
                          wordWrap="CJK", textColor=colors.HexColor("#1A1A1A"))

    story = [Paragraph(NAME.upper(), s_name), Paragraph(HEADLINE[variant], s_head),
             HRFlowable(width="100%", thickness=0.8, color=navy, spaceBefore=1.5, spaceAfter=2.5),
             Paragraph(CONTACT, s_contact)]

    def flow(it):
        k = it[0]
        if k == "p":
            return [Paragraph(it[1], s_body)]
        if k == "b":
            return [Paragraph(it[1], s_bul, bulletText="\u2022")]
        if k == "role":
            if not it[2]:
                return [Paragraph(it[1], s_role)]
            t = Table([[Paragraph(it[1], s_role), Paragraph(it[2], s_date)]],
                      colWidths=[CW * 0.76, CW * 0.24])
            t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"),
                                   ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                   ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                                   ("TOPPADDING", (0, 0), (-1, -1), 0),
                                   ("BOTTOMPADDING", (0, 0), (-1, -1), 0)]))
            return [t]
        if k == "sub":
            return [Paragraph(it[1], s_sub)]
        if k == "kv":
            return [Paragraph("<b>%s:</b> %s" % (it[1], it[2]), s_kv)]
        if k == "jp":
            return [Paragraph(it[1], s_jp)]
        return []

    for sec, items in build_sections(variant):
        story.append(Paragraph(sec.upper(), s_h))
        story.append(HRFlowable(width="100%", thickness=0.45, color=colors.HexColor("#BFBFBF"),
                                spaceBefore=0.2, spaceAfter=2.2))
        for it in items:
            if it[0] == "grp":
                fl = []
                for sub in it[1]:
                    fl.extend(flow(sub))
                story.append(KeepTogether(fl))
            else:
                story.extend(flow(it))

    def nofooter(canv, d):
        pass

    doc = BaseDocTemplate(path, pagesize=A4, leftMargin=LM, rightMargin=RM,
                          topMargin=TM, bottomMargin=BM,
                          title="%s - Curriculum Vitae" % NAME, author=NAME)
    frame = Frame(LM, BM, CW, A4[1] - TM - BM, id="f",
                  leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    doc.addPageTemplates([PageTemplate(id="p", frames=[frame], onPage=nofooter)])
    doc.build(story)
    return doc.page


def fit_pdf(variant, path):
    """Shrink type until the CV fits one page."""
    for fs in [9.3, 9.1, 8.9, 8.7, 8.5, 8.3, 8.1, 7.9, 7.7]:
        buf = io.BytesIO()
        pages = build_pdf(variant, buf, fs)
        if pages == 1:
            with open(path, "wb") as fh:
                fh.write(buf.getvalue())
            return fs
    with open(path, "wb") as fh:
        fh.write(buf.getvalue())
    return fs


# ------------------------------------------------------------------ DOCX
def _east_asia(run, font):
    rPr = run._element.get_or_add_rPr()
    rFonts = rPr.find(qn("w:rFonts"))
    if rFonts is None:
        rFonts = OxmlElement("w:rFonts")
        rPr.append(rFonts)
    rFonts.set(qn("w:eastAsia"), font)


def _border(p, color="BFBFBF", sz=6):
    pPr = p._p.get_or_add_pPr()
    pbdr = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), str(sz))
    bottom.set(qn("w:space"), "1")
    bottom.set(qn("w:color"), color)
    pbdr.append(bottom)
    pPr.append(pbdr)


def build_docx(variant, path, fs):
    d = Document()
    sec = d.sections[0]
    sec.page_width, sec.page_height = Inches(8.27), Inches(11.69)
    sec.left_margin = sec.right_margin = Inches(0.63)
    sec.top_margin = sec.bottom_margin = Inches(0.43)

    st = d.styles["Normal"]
    st.font.name = "Calibri"
    st.font.size = Pt(fs)
    st.paragraph_format.space_after = Pt(0)
    st.paragraph_format.line_spacing = 1.0
    st.element.rPr.rFonts.set(qn("w:eastAsia"), "Yu Gothic")

    p = d.add_paragraph()
    p.paragraph_format.space_after = Pt(1)
    r = p.add_run(NAME.upper())
    r.bold = True
    r.font.size = Pt(19)
    r.font.color.rgb = RGBColor(0x1F, 0x38, 0x64)

    p = d.add_paragraph()
    p.paragraph_format.space_after = Pt(1)
    r = p.add_run(HEADLINE[variant])
    r.font.size = Pt(8.2)
    r.font.color.rgb = RGBColor(0x3A, 0x3A, 0x3A)
    _border(p, "1F3864", 8)

    p = d.add_paragraph()
    p.paragraph_format.space_after = Pt(0)
    r = p.add_run(CONTACT)
    r.font.size = Pt(8.1)
    r.font.color.rgb = RGBColor(0x3A, 0x3A, 0x3A)

    def heading(text):
        p = d.add_paragraph()
        p.paragraph_format.space_before = Pt(5)
        p.paragraph_format.space_after = Pt(2)
        p.paragraph_format.keep_with_next = True
        r = p.add_run(text.upper())
        r.bold = True
        r.font.size = Pt(8.9)
        r.font.color.rgb = RGBColor(0x1F, 0x38, 0x64)
        _border(p)

    for sec_name, items in build_sections(variant):
        heading(sec_name)
        flat = []
        for it in items:
            if it[0] == "grp":
                flat.extend(it[1])
            else:
                flat.append(it)
        for it in flat:
            k = it[0]
            if k == "p":
                p = d.add_paragraph()
                p.paragraph_format.space_after = Pt(1.5)
                p.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
                p.add_run(it[1]).font.size = Pt(fs)
            elif k == "b":
                p = d.add_paragraph(style="List Bullet")
                p.paragraph_format.left_indent = Inches(0.17)
                p.paragraph_format.first_line_indent = Inches(-0.13)
                p.paragraph_format.space_after = Pt(1.4)
                p.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
                p.add_run(it[1]).font.size = Pt(fs - 0.1)
            elif k == "role":
                p = d.add_paragraph()
                p.paragraph_format.space_before = Pt(1.5)
                p.paragraph_format.space_after = Pt(0.5)
                p.paragraph_format.keep_with_next = True
                if it[2]:
                    p.paragraph_format.tab_stops.add_tab_stop(Inches(7.0), WD_TAB_ALIGNMENT.RIGHT)
                r = p.add_run(it[1])
                r.bold = True
                r.font.size = Pt(fs + 0.5)
                if it[2]:
                    r = p.add_run("\t" + it[2])
                    r.font.size = Pt(fs - 0.2)
                    r.font.color.rgb = RGBColor(0x5A, 0x5A, 0x5A)
            elif k == "sub":
                p = d.add_paragraph()
                p.paragraph_format.space_after = Pt(1.2)
                r = p.add_run(it[1])
                r.italic = True
                r.font.size = Pt(fs - 0.5)
                r.font.color.rgb = RGBColor(0x3F, 0x3F, 0x3F)
            elif k == "kv":
                p = d.add_paragraph()
                p.paragraph_format.space_after = Pt(1.4)
                r = p.add_run(it[1] + ": ")
                r.bold = True
                r.font.size = Pt(fs)
                p.add_run(it[2]).font.size = Pt(fs)
            elif k == "jp":
                p = d.add_paragraph()
                p.paragraph_format.space_after = Pt(1.5)
                r = p.add_run(it[1])
                r.font.size = Pt(fs)
                _east_asia(r, "Yu Gothic")

    d.save(path)


# ------------------------------------------------------------------ content
def build_sections(v):
    exp = [("grp", [
        ("role", "Ferro Scrap Nigam Ltd (FSNL) \u2014 Materials Management, SAIL IISCO Steel Plant, Burnpur",
         "Nov 2018 \u2013 Present"),
        ("sub", "Store / Purchase / Computer Assistant \u2014 continuous deployment at the same plant since "
                "November 2018, through successive site contractors."),
        ("sub", "Contractors: Mira Enterprises (Nov 2018 \u2013 Mar 2020; Apr 2021 \u2013 Mar 2023; Apr 2025 \u2013 "
                "present) \u00b7 Ferro Struct Engineers (Apr 2020 \u2013 Mar 2021; Apr 2023 \u2013 Mar 2024) \u00b7 "
                "SD Enterprise (Apr 2024 \u2013 Mar 2025)."),
        ("sub", "FSNL, a Government of India Miniratna PSU, became part of the Konoike Group "
                "(Konoike Transport Co., Ltd., Japan) in 2024."),
    ])]
    exp += [("b", b) for b in EXPERIENCE]

    edu = []
    for title, dates, note in EDUCATION:
        grp = [("role", title, dates)]
        if note:
            grp.append(("sub", note))
        edu.append(("grp", grp))

    sections = [
        ("Profile", [("p", PROFILE[v])]),
        ("Core Competencies", [("kv", a, b) for a, b in SKILLS]),
        ("Professional Experience", exp),
        ("Education", edu),
        ("Certifications & Training", [("p", EXTRA)]),
    ]
    if MOBILITY.get(v):
        sections.insert(1, ("International", [("kv", a, b) for a, b in MOBILITY[v]]))
    if v == "jp":
        sections.insert(4, ("Japanese Summary / \u8077\u52d9\u8981\u7d04", [("jp", JP_SUMMARY)]))
    if PERSONAL.get(v):
        sections.append(("Personal", [("p", PERSONAL[v])]))
    return sections


FILES = [
    ("master", "01_CV_Master_International"),
    ("lu", "02_CV_Luxembourg_EU"),
    ("jp", "03_CV_Japan_Konoike"),
    ("anz", "04_CV_Australia_NZ"),
]


# ------------------------------------------------------------------ cover letter
LETTER_BODY = [
    ("I am writing to apply for the {role} position at {company}. I have worked for close to eight years in the "
     "materials management department of Ferro Scrap Nigam Ltd (FSNL) at the SAIL IISCO Steel Plant \u2014 FSNL "
     "being a Government of India Miniratna PSU that became part of Japan's Konoike Group in 2024. My employment "
     "has been continuous at that plant since November 2018 through successive site contractors. I hold an MBA in "
     "Supply Chain & Logistics and a B.Tech in Computer Science."),
    ("Day to day, I receive materials and check them against purchase orders and delivery challans, keep bin cards "
     "and stock ledger entries up to date, issue against indents on a FIFO basis, and carry out physical "
     "verification of stock. The store holds around \u20b980 lakh of stock at each month end across more than 1,000 "
     "line items \u2014 about \u20b930 lakh of vehicle spares and \u20b910 lakh of lubricants kept available for "
     "daily use \u2014 and handles around 60,000 litres of diesel a month. On the purchase side I prepare indents, "
     "enquiries, comparative statements and purchase orders \u2014 around 40 indents a month \u2014 and follow up "
     "with suppliers on delivery. I use the Zoho, GeM and SAFAL procurement portals as part of that routine."),
    ("What I can offer a Luxembourg-based team is direct, hands-on knowledge of the material flow in heavy industry: "
     "goods arriving against a purchase order, stock that has to reconcile, indents that have to be met, and records "
     "that have to stand up to audit. I work accurately and I am used to following documented process. I am an "
     "Indian national and would require an employer-sponsored work permit, and I am ready to relocate and to begin "
     "learning French."),
    ("I would welcome the chance to discuss the role, and I can make myself available for an interview at any time "
     "that suits your team, including outside Luxembourg office hours."),
]

def build_cover_pdf(path):
    reg, bold = F_REG, F_BOLD
    navy = colors.HexColor("#" + NAVY)
    s_name = ParagraphStyle("n", fontName=bold, fontSize=17, leading=19, textColor=navy, spaceAfter=1)
    s_head = ParagraphStyle("hd", fontName=reg, fontSize=8.6, leading=11, textColor=colors.HexColor("#3A3A3A"))
    s_body = ParagraphStyle("b", fontName=reg, fontSize=9.6, leading=13.6, alignment=TA_JUSTIFY,
                            textColor=colors.HexColor("#1A1A1A"), spaceAfter=8)
    s_small = ParagraphStyle("s", fontName=reg, fontSize=8.9, leading=12, textColor=colors.HexColor("#2A2A2A"))

    LM = RM = 20 * mm
    CW = A4[0] - LM - RM
    story = [
        Paragraph(NAME.upper(), s_name),
        Paragraph(CONTACT, s_head),
        HRFlowable(width="100%", thickness=0.8, color=navy, spaceBefore=3, spaceAfter=9),
        Paragraph("[Date]", s_small), Spacer(1, 7),
        Paragraph("[Hiring Manager]<br/>[Company Name]<br/>[Street Address]<br/>[City], Luxembourg", s_small),
        Spacer(1, 9),
        Paragraph("<b>Re: Application for [Job Title] \u2014 [Reference Number]</b>", s_body),
        Paragraph("Dear [Hiring Manager],", s_body),
    ]
    for para in LETTER_BODY:
        story.append(Paragraph(para.format(role="[Job Title]", company="[Company Name]"), s_body))
    story.append(Paragraph("Yours sincerely,", s_body))
    story.append(Spacer(1, 14))
    story.append(Paragraph("<b>Snehasish Roy</b>", s_small))
    story.append(Paragraph("+91 95478 66427  \u00b7  snehasishroy95@gmail.com", s_small))

    doc = BaseDocTemplate(path, pagesize=A4, leftMargin=LM, rightMargin=RM,
                          topMargin=18 * mm, bottomMargin=15 * mm,
                          title="Cover Letter - %s" % NAME, author=NAME)
    frame = Frame(LM, 15 * mm, CW, A4[1] - 33 * mm, id="f",
                  leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    doc.addPageTemplates([PageTemplate(id="p", frames=[frame])])
    doc.build(story)
    return doc.page


def build_cover_docx(path):
    d = Document()
    sec = d.sections[0]
    sec.page_width, sec.page_height = Inches(8.27), Inches(11.69)
    sec.left_margin = sec.right_margin = Inches(0.79)
    sec.top_margin = Inches(0.71)
    sec.bottom_margin = Inches(0.59)
    st = d.styles["Normal"]
    st.font.name = "Calibri"
    st.font.size = Pt(9.6)

    p = d.add_paragraph()
    p.paragraph_format.space_after = Pt(1)
    r = p.add_run(NAME.upper())
    r.bold = True
    r.font.size = Pt(16)
    r.font.color.rgb = RGBColor(0x1F, 0x38, 0x64)
    p = d.add_paragraph()
    r = p.add_run(CONTACT)
    r.font.size = Pt(8.6)
    r.font.color.rgb = RGBColor(0x3A, 0x3A, 0x3A)
    _border(p, "1F3864", 8)

    blocks = [
        "[Date]",
        "[Hiring Manager]\n[Company Name]\n[Street Address]\n[City], Luxembourg",
        "Re: Application for [Job Title] \u2014 [Reference Number]",
        "Dear [Hiring Manager],",
    ]
    for b in blocks:
        p = d.add_paragraph()
        p.paragraph_format.space_before = Pt(6 if b.startswith("Re:") else 0)
        p.paragraph_format.space_after = Pt(6)
        r = p.add_run(b)
        r.bold = b.startswith("Re:")
        r.font.size = Pt(9.4)

    for para in LETTER_BODY:
        p = d.add_paragraph()
        p.paragraph_format.space_after = Pt(7)
        p.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        p.add_run(para.format(role="[Job Title]", company="[Company Name]")).font.size = Pt(9.6)

    p = d.add_paragraph()
    p.paragraph_format.space_after = Pt(16)
    p.add_run("Yours sincerely,").font.size = Pt(9.6)
    p = d.add_paragraph()
    r = p.add_run("Snehasish Roy")
    r.bold = True
    r.font.size = Pt(9.4)
    p = d.add_paragraph()
    p.add_run("+91 95478 66427  \u00b7  snehasishroy95@gmail.com").font.size = Pt(9.4)
    d.save(path)


if __name__ == "__main__":
    for v, fname in FILES:
        pdf = os.path.join(OUT, fname + ".pdf")
        fs = fit_pdf(v, pdf)
        build_docx(v, os.path.join(OUT, fname + ".docx"), fs)
        print("built %-32s page-1 at %.1fpt" % (fname, fs))

    n = build_cover_pdf(os.path.join(OUT, "05_Cover_Letter_Luxembourg.pdf"))
    build_cover_docx(os.path.join(OUT, "05_Cover_Letter_Luxembourg.docx"))
    print("built 05_Cover_Letter_Luxembourg       %d page(s)" % n)
