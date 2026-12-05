"""The one-page resume PDF (fpdf2). The font goes down to 10 pt and no further; if it still
does not fit, the least relevant bullets are dropped and listed in report.txt."""

from pathlib import Path

from fpdf import FPDF

SIZES = (11, 10.5, 10)          # points; 10 is the floor
_FONTS = Path("C:/Windows/Fonts")


def _new_pdf():
    pdf = FPDF(format="A4")
    pdf.set_margins(13, 11, 13)
    pdf.set_auto_page_break(True, margin=10)
    if (_FONTS / "arial.ttf").exists():
        pdf.add_font("body", "", str(_FONTS / "arial.ttf"))
        pdf.add_font("body", "B", str(_FONTS / "arialbd.ttf"))
        return pdf, "body"
    return pdf, "helvetica"


def _render(doc, size):
    pdf, font = _new_pdf()
    pdf.add_page()
    height = size * 0.43

    def line(text, bold=False, points=size, gap=0.0):
        if font == "helvetica":                     # the built-in font has Latin-1 only
            text = text.replace("–", "-").replace("’", "'").encode("latin-1", "replace").decode("latin-1")
        pdf.set_font(font, "B" if bold else "", points)
        pdf.set_x(pdf.l_margin)
        pdf.multi_cell(0, points * 0.43, text, align="L", new_x="LMARGIN", new_y="NEXT")
        pdf.ln(gap)

    def heading(text):
        pdf.ln(1.2)
        line(text.upper(), bold=True)
        pdf.line(pdf.l_margin, pdf.get_y(), pdf.w - pdf.r_margin, pdf.get_y())
        pdf.ln(0.8)

    line(doc["name"], bold=True, points=size + 6)
    line(doc["headline"])
    pdf.set_font(font, "", size - 0.5)
    for number, (text, link) in enumerate(doc["contacts"]):
        text = ("  |  " if number else "") + text
        pdf.write(height, text, link)
    pdf.ln(height)
    heading("Summary")
    line(doc["summary"])
    heading("Technical skills")
    for group, items in doc["skills"].items():
        line(f"{group}: {', '.join(items)}")
    for title, blocks in (("Work experience", doc["experience"]), ("Projects", doc["projects"])):
        if not blocks:
            continue
        heading(title)
        for block in blocks:
            line(block["title"], bold=True)
            for sub in block.get("subtitles", []):
                line(sub)
            if block.get("link"):
                pdf.set_font(font, "", size - 0.5)
                pdf.write(height, block["link"].removeprefix("https://"), block["link"])
                pdf.ln(height)
            for _, text in block["bullets"]:
                line(f"• {text}" if font == "body" else f"- {text}")
            pdf.ln(0.6)
    if doc["education"]:
        heading("Education and certifications")
        for text in doc["education"]:
            line(text)
    return pdf


def build(doc, path, drop_order):
    """drop_order: bullet ids, least relevant first. Returns (font size, [dropped bullet texts])."""
    for size in SIZES:
        pdf = _render(doc, size)
        if len(pdf.pages) == 1:
            pdf.output(str(path))
            return size, []
    dropped = []
    for bullet in drop_order:
        for block in doc["experience"] + doc["projects"]:
            for item in list(block["bullets"]):
                if item[0] == bullet:
                    block["bullets"].remove(item)
                    dropped.append(item[1])
        pdf = _render(doc, SIZES[-1])
        if len(pdf.pages) == 1:
            break
    pdf.output(str(path))
    if len(pdf.pages) != 1:
        dropped.append("(WARNING: still longer than one page; shorten resume.json)")
    return SIZES[-1], dropped
