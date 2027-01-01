"""ATS-friendly PDF and DOCX files: one column, standard headings, real text, no tables or images."""

import io
from functools import lru_cache
from pathlib import Path
from xml.sax.saxutils import escape

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import HRFlowable, ListFlowable, ListItem, Paragraph, SimpleDocTemplate, Spacer

_FONT_CANDIDATES = [
    (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ),
    ("C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/arialbd.ttf"),
    ("/System/Library/Fonts/Supplemental/Arial.ttf", "/System/Library/Fonts/Supplemental/Arial Bold.ttf"),
]


@lru_cache
def _fonts() -> tuple[str, str]:
    for regular, bold in _FONT_CANDIDATES:
        if Path(regular).is_file() and Path(bold).is_file():
            pdfmetrics.registerFont(TTFont("Body", regular))
            pdfmetrics.registerFont(TTFont("Body-Bold", bold))
            return "Body", "Body-Bold"
    return "Helvetica", "Helvetica-Bold"


def period(item: dict) -> str:
    start, end = item.get("start") or "", item.get("end") or ""
    if start and not end and item.get("current"):
        end = "Present"
    return " - ".join(p for p in (start, end) if p)


def blocks(content: dict) -> list[tuple[str, str]]:
    """Flatten a resume into (kind, text) pairs used by both formats."""
    contact = content.get("contact", {})
    out = [("name", contact.get("name") or "")]
    if content.get("headline"):
        out.append(("headline", content["headline"]))
    details = [contact.get(k) for k in ("email", "phone", "location")] + contact.get("links", [])
    out.append(("contact", " | ".join(d for d in details if d)))

    def heading(title):
        out.append(("heading", title))

    if content.get("summary"):
        heading("Summary")
        out.append(("text", content["summary"]))
    if content.get("skills"):
        heading("Skills")
        out.append(("text", ", ".join(content["skills"])))
    if content.get("experience"):
        heading("Experience")
        for e in content["experience"]:
            out.append(("title", ", ".join(x for x in (e["position"], e["company"], e.get("location")) if x)))
            if period(e):
                out.append(("meta", period(e)))
            out += [("bullet", b) for b in e.get("bullets", []) if b.strip()]
    if content.get("projects"):
        heading("Projects")
        for p in content["projects"]:
            out.append(("title", p["title"]))
            line = " | ".join(x for x in (", ".join(p.get("technologies", [])), p.get("url")) if x)
            if line:
                out.append(("meta", line))
            if p.get("description"):
                out.append(("text", p["description"]))
    if content.get("education"):
        heading("Education")
        for e in content["education"]:
            degree = f"{e['degree']}, {e['branch']}" if e.get("branch") else e["degree"]
            out.append(("title", f"{degree}, {e['university']}"))
            line = " | ".join(x for x in (period(e), f"Grade: {e['cgpa']}" if e.get("cgpa") else "") if x)
            if line:
                out.append(("meta", line))
            out += [("bullet", a) for a in e.get("achievements", [])]
    if content.get("certifications"):
        heading("Certifications")
        out += [("bullet", ", ".join(x for x in (c["name"], c.get("issuer"), c.get("date")) if x))
                for c in content["certifications"]]  # fmt: skip
    return out


def to_docx(content: dict) -> bytes:
    document = Document()
    normal = document.styles["Normal"]
    normal.font.name, normal.font.size = "Calibri", Pt(10.5)
    normal.paragraph_format.space_after = Pt(2)
    for section in document.sections:
        section.left_margin = section.right_margin = Pt(54)
        section.top_margin = section.bottom_margin = Pt(46)
    for kind, text in blocks(content):
        if kind == "heading":
            document.add_heading(text, level=1).paragraph_format.space_before = Pt(10)
        elif kind == "bullet":
            document.add_paragraph(text, style="List Bullet")
        elif kind == "name":
            document.add_heading(text, level=0).alignment = WD_ALIGN_PARAGRAPH.CENTER
        else:
            paragraph = document.add_paragraph()
            run = paragraph.add_run(text)
            run.bold = kind == "title"
            if kind in ("contact", "headline"):
                paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    document.core_properties.title = f"{content.get('contact', {}).get('name', '')} resume".strip()
    document.core_properties.author = content.get("contact", {}).get("name", "")
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def to_pdf(content: dict) -> bytes:
    regular, bold = _fonts()

    def style(name, **kw):
        return ParagraphStyle(name, **{"fontName": regular, "fontSize": 9.5, "leading": 13, **kw})

    styles = {
        "name": style("name", fontName=bold, fontSize=18, leading=22, alignment=TA_CENTER),
        "headline": style("headline", fontSize=10.5, alignment=TA_CENTER),
        "contact": style("contact", alignment=TA_CENTER, spaceAfter=4),
        "heading": style("heading", fontName=bold, fontSize=11.5, leading=15, spaceBefore=8),
        "title": style("title", fontName=bold, spaceBefore=4),
        "meta": style("meta", textColor="#444444"),
        "text": style("text"),
        "bullet": style("bullet"),
    }

    def clean(text: str) -> str:
        if regular == "Helvetica":
            text = text.encode("cp1252", "replace").decode("cp1252")
        return escape(text)

    story, bullets = [], []

    def flush():
        if bullets:
            items = [ListItem(Paragraph(clean(b), styles["bullet"]), leftIndent=12) for b in bullets]
            story.append(ListFlowable(items, bulletType="bullet", start="•", bulletFontSize=8, leftIndent=12))
            bullets.clear()

    for kind, text in blocks(content):
        if kind == "bullet":
            bullets.append(text)
            continue
        flush()
        if text:
            story.append(Paragraph(clean(text), styles[kind]))
        if kind == "heading":
            story += [HRFlowable(width="100%", thickness=0.5, color="#999999"), Spacer(1, 2)]
    flush()
    buffer = io.BytesIO()
    name = content.get("contact", {}).get("name", "")
    SimpleDocTemplate(
        buffer, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=15 * mm, bottomMargin=15 * mm,
        title=f"{name} resume".strip(), author=name,
    ).build(story)  # fmt: skip
    return buffer.getvalue()


def to_text(content: dict) -> str:
    return "\n".join(
        f"- {t}" if k == "bullet" else f"\n{t.upper()}" if k == "heading" else t for k, t in blocks(content)
    )
