"""Builds small real files of every type, and hostile ones."""

import io
import zipfile

from docx import Document
from openpyxl import Workbook
from pptx import Presentation
from pptx.util import Inches
from reportlab.pdfgen import canvas


def pdf(*pages: str, password: str | None = None) -> bytes:
    out = io.BytesIO()
    c = canvas.Canvas(out, encrypt=password)
    for page in pages:
        for i, line in enumerate(page.split("\n")):
            c.drawString(72, 760 - 16 * i, line)
        c.showPage()
    c.save()
    return out.getvalue()


def docx() -> bytes:
    d, out = Document(), io.BytesIO()
    d.add_heading("Tedarik sözleşmesi", 1)
    d.add_paragraph("Taraflardan her biri sözleşmeyi 90 gün önceden yazılı bildirimle feshedebilir.")
    d.add_heading("Ödeme", 2)
    d.add_paragraph("Faturalar 30 gün içinde ödenir. Gecikme halinde aylık faiz uygulanır.")
    t = d.add_table(2, 2)
    for i, v in enumerate(("Kalem", "Tutar", "Bakım", "1.200 TL")):
        t.cell(i // 2, i % 2).text = v
    d.add_heading("Fesih", 1)
    d.add_paragraph("Erken fesih yüzde 4 bedel gerektirir.")
    d.save(out)
    return out.getvalue()


def xlsx() -> bytes:
    b, out = Workbook(), io.BytesIO()
    b.active.title = "Lieferanten"
    for row in (
        ["Name", "Betrag", "Fällig"],
        ["Nordwind", 1200, "2027-06-30"],
        [None, None, None],
        ["Süd", 80.5, None],
    ):
        b.active.append(row)
    b.create_sheet("Leer")
    b.save(out)
    return out.getvalue()


def pptx() -> bytes:
    p, out = Presentation(), io.BytesIO()
    s = p.slides.add_slide(p.slide_layouts[5])
    s.shapes.title.text = "Итоги квартала"
    s.shapes.add_textbox(
        Inches(1), Inches(2), Inches(5), Inches(1)
    ).text_frame.text = "Выручка выросла на двенадцать процентов."
    s.notes_slide.notes_text_frame.text = "Подробности в приложении."
    p.save(out)
    return out.getvalue()


def with_entry(office: bytes, name: str, data: bytes, method: int = zipfile.ZIP_DEFLATED) -> bytes:
    out = io.BytesIO(office)
    with zipfile.ZipFile(out, "a", method) as z:
        z.writestr(name, data)
    return out.getvalue()


def external_entity() -> bytes:
    """A Word file that tries to read a file of the server into the document."""
    source, out = zipfile.ZipFile(io.BytesIO(docx())), io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for item in source.infolist():
            data = source.read(item)
            if item.filename == "word/document.xml":
                data = data.replace(
                    b"<w:document", b'<!DOCTYPE x [<!ENTITY leak SYSTEM "file:///etc/passwd">]><w:document', 1
                ).replace(b"Erken fesih", b"&leak; Erken fesih")
            z.writestr(item, data)
    return out.getvalue()
