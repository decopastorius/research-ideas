"""Highlights and comments in PDFs are copied into the project's lab notebook."""
import os
import time
from datetime import datetime

from fpdf import FPDF
from pypdf import PdfReader, PdfWriter
from pypdf.annotations import Highlight, Text
from pypdf.generic import ArrayObject, FloatObject, NameObject, TextStringObject

from research_tracker import activity, pdfnotes
from research_tracker.store import Store

MM = 72 / 25.4


def make_pdf(path):
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=12)
    pdf.text(20, 30, "Ketamine reduced vasopressor needs in septic shock.")
    pdf.text(20, 40, "Liver enzymes rose after 72 hours of infusion.")
    pdf.add_page()
    pdf.text(20, 30, "Second page.")
    pdf.output(str(path))
    start = 20 + pdf.get_string_width("Ketamine ")
    width = pdf.get_string_width("reduced vasopressor")
    return pdf.h, start, width


def annotate(path, page_h, start, width, comment=""):
    reader = PdfReader(str(path))
    writer = PdfWriter()
    writer.append(reader)
    x0, x1 = start * MM, (start + width) * MM
    y0, y1 = (page_h - 30) * MM - 3, (page_h - 30) * MM + 9
    hl = Highlight(rect=(x0, y0, x1, y1), quad_points=ArrayObject([FloatObject(v) for v in (x0, y1, x1, y1, x0, y0, x1, y0)]))
    hl[NameObject("/M")] = TextStringObject("D:20261201091400-05'00'")
    if comment:
        hl[NameObject("/Contents")] = TextStringObject(comment)
    writer.add_annotation(page_number=0, annotation=hl)
    note = Text(rect=(400, 700, 420, 720), text="Check this against Perbet 2018")
    note[NameObject("/M")] = TextStringObject("D:20261201093000-05'00'")
    writer.add_annotation(page_number=1, annotation=note)
    with open(path, "wb") as f:
        writer.write(f)


def setup(tmp_path, lab=True):
    root = tmp_path / "root"
    root.mkdir()
    store = Store([str(root)], "Me")
    key = store.create_project("P")
    if lab:
        (root / key / pdfnotes.LAB_NOTEBOOK).mkdir(parents=True)
    (root / key / "02_literature").mkdir()
    return store, store.project(key), root / key


def test_notes_copied_once_to_the_days_lab_notebook(tmp_path, monkeypatch):
    monkeypatch.setenv("TZ", "America/Toronto")
    time.tzset()
    store, proj, p = setup(tmp_path)
    pdf = p / "02_literature" / "Amer 2021.pdf"
    h, start, width = make_pdf(pdf)
    assert pdfnotes.capture(proj, "02_literature/Amer 2021.pdf") == 0  # no notes yet
    annotate(pdf, h, start, width, comment="Key finding for H1")
    notes = pdfnotes.read_annotations(str(pdf))
    assert [(n["kind"], n["page"]) for n in notes] == [("Highlight", 1), ("Note", 2)]
    assert notes[0]["quote"] == "reduced vasopressor"
    assert notes[0]["when"] == datetime(2026, 12, 1, 9, 14)

    assert pdfnotes.capture(proj, "02_literature/Amer 2021.pdf", now=datetime(2026, 12, 1, 10, 0)) == 2
    text = (p / pdfnotes.LAB_NOTEBOOK / "2026-12-01_reading-notes.md").read_text()
    assert text.startswith("# 2026-12-01 — Reading notes")
    assert "## Amer 2021.pdf" in text
    assert '- 09:14 Highlight, p. 1: "reduced vasopressor"\n  - Comment: Key finding for H1' in text
    assert "- 09:30 Note, p. 2\n  - Check this against Perbet 2018" in text
    # Saved again with nothing new: nothing added, and your own additions stay.
    with open(p / pdfnotes.LAB_NOTEBOOK / "2026-12-01_reading-notes.md", "a") as f:
        f.write("\nMy thought: compare with Perbet.\n")
    assert pdfnotes.capture(proj, "02_literature/Amer 2021.pdf") == 0
    assert (p / pdfnotes.LAB_NOTEBOOK / "2026-12-01_reading-notes.md").read_text().endswith("compare with Perbet.\n")


def test_saving_an_annotated_pdf_triggers_it(tmp_path):
    store, proj, p = setup(tmp_path, lab=False)
    pdf = p / "02_literature" / "Paper.pdf"
    h, start, width = make_pdf(pdf)
    w = activity.Watcher(str(tmp_path / "s.json"))
    w.scan_project(proj)
    annotate(pdf, h, start, width)
    later = time.time() + 30
    os.utime(pdf, (later, later))
    w.scan_project(proj)
    files = os.listdir(p / pdfnotes.FALLBACK)  # no lab notebook folder in this project
    assert files == ["2026-12-01_reading-notes.md"]
    assert not pdfnotes.capture(proj, "02_literature/missing.pdf")  # unreadable: nothing, no error
