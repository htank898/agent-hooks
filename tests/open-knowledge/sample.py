"""Build a small, made-up folder tree with real Word, Excel, PowerPoint and PDF files in it."""
import functools
import os
import sys
from pathlib import Path

if os.name == "nt":  # the tests compare whole files, so their own line endings must not depend on the system
    Path.write_text = functools.partialmethod(Path.write_text, newline="\n")


def build(root):
    def text(path, content):
        path = root / path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    text("notes.txt", "Harbor Bakery opens a second shop in Maplewood in March 2027.\nLead: Priya Nair.\n")
    text("shops/maplewood/permits/checklist.md", "# Permit checklist\n\n- Health permit: filed 2 Nov\n- Sign permit: "
         "not filed\n")
    text("shops/maplewood/permits/.env", "TOKEN=abc")
    text("shops/maplewood/permits/api_credentials.key", "s3cr3t-value")
    (root / "shops/maplewood/permits/front.jpg").write_bytes(b"\xff\xd8\xff\x00\x00fake")
    text("suppliers/README.md", "Ask Tom before you change a supplier.\n")
    text("suppliers/flour.csv", "mill,price_per_kg\nRiver Mill,0.92\nStone & Co,1.10\n")
    (root / "archive/2019").mkdir(parents=True)
    text("node_modules/x/index.js", "module.exports = 1")
    lease(root / "shops/maplewood/lease/Lease draft 2.docx")
    budget(root / "shops/maplewood/budget.xlsx")
    pitch(root / "shops/pitch.pptx")
    pdf(root / "suppliers/oven quote.pdf", ["Oven quote from Bright Kitchens. Total 14,200 dollars, valid to 31 Jan.", ""])
    pdf(root / "suppliers/scan.pdf", [""])
    (root / "suppliers/broken.docx").write_bytes(b"not a real document")


def lease(path):
    import docx
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = docx.Document()
    doc.sections[0].header.paragraphs[0].text = "DRAFT 2, not signed"
    doc.add_heading("Lease for 12 Elm Street", 1)
    doc.add_paragraph("The rent is 3,400 dollars a month, due on the first day.")
    doc.add_heading("Ending the lease", 2)
    last = doc.add_paragraph("Either side may end the lease with 90 days notice.")
    table = doc.add_table(rows=2, cols=2)
    for cell, value in zip([c for r in table.rows for c in r.cells], ["Year", "Rent", "2027", "3,400"]):
        cell.text = value
    doc.add_comment(last.runs, text="Landlord asked for 120 days", author="Priya")
    doc.save(path)


def budget(path):
    import openpyxl
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = "Fit-out"
    for row in [["Item", "Cost"], ["Oven", 14200], ["Counter | glass", 5100], ["Total", "=SUM(B2:B3)"]]:
        sheet.append(row)
    book.create_sheet("Old").sheet_state = "hidden"
    book.save(path)


def pitch(path):
    import pptx
    deck = pptx.Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[1])
    slide.shapes.title.text = "Why Maplewood"
    slide.placeholders[1].text = "No bakery within two miles"
    slide.notes_slide.notes_text_frame.text = "Mention the farmers market"
    deck.save(path)


def pdf(path, pages):
    from reportlab.pdfgen import canvas
    path.parent.mkdir(parents=True, exist_ok=True)
    out = canvas.Canvas(str(path))
    for page in pages:
        if page:
            out.drawString(72, 720, page)
        out.showPage()
    out.save()


if __name__ == "__main__":
    build(Path(sys.argv[1]))
