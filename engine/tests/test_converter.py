from pathlib import Path
from pypdf import PdfWriter, get_configuration
from pypdf.errors import LimitReachedError
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
import engine.converter as conv
from engine.converter import pdf_to_markdown
from engine.models import Filing
from engine.tests.conftest import FIXTURES


def _f():
    return Filing(news_id="ar-1", date="2025-07-01", headline="Annual Report 2024-25",
                  attachment="ar1.pdf", folder="annual-reports", category="Annual Reports")


def test_markdown_has_frontmatter_with_provenance():
    md = pdf_to_markdown(FIXTURES / "minimal.pdf", _f())
    assert md.startswith("---\n")
    assert "headline: Annual Report 2024-25" in md
    assert "date: 2025-07-01" in md
    assert "source_pdf: ar1.pdf" in md
    assert "category: Annual Reports" in md


def test_corrupt_pdf_yields_frontmatter_and_empty_body_not_crash(tmp_path):
    bad = tmp_path / "bad.pdf"; bad.write_bytes(b"not a pdf at all")
    md = pdf_to_markdown(bad, _f())
    assert md.startswith("---\n")            # never raises; body just empty/marked
    assert "could not be extracted" in md.lower()


# --- honesty about scanned / low-text PDFs (we do NOT OCR; we flag) ---

def test_good_text_is_marked_extracted_ok(monkeypatch):
    monkeypatch.setattr(conv, "_extract_text", lambda p: "Tanla Platforms reported revenue growth " * 5)
    md = pdf_to_markdown(Path("x.pdf"), _f())
    assert "extracted: ok" in md
    assert "Tanla Platforms reported" in md


def test_thin_extraction_is_flagged_as_scanned_not_passed_as_content(monkeypatch):
    # a scanned page can leak a few junk chars; that must not masquerade as a full filing
    monkeypatch.setattr(conv, "_extract_text", lambda p: "Page 1")
    md = pdf_to_markdown(Path("x.pdf"), _f())
    assert "extracted: thin" in md
    assert "scanned" in md.lower()           # honest marker
    assert "Page 1" in md                    # but the little we found is still preserved


def test_empty_extraction_status_and_marker(monkeypatch):
    monkeypatch.setattr(conv, "_extract_text", lambda p: "")
    md = pdf_to_markdown(Path("x.pdf"), _f())
    assert "extracted: empty" in md
    assert "scanned" in md.lower()


def test_failed_extraction_status_and_marker(monkeypatch):
    monkeypatch.setattr(conv, "_extract_text", lambda p: None)
    md = pdf_to_markdown(Path("x.pdf"), _f())
    assert "extracted: failed" in md
    assert "could not be extracted" in md.lower()


def test_garbled_extraction_is_flagged_not_passed_as_content(monkeypatch):
    # pypdf emits mojibake for fancy-font slide decks (embedded fonts, no Unicode map).
    # That non-linguistic noise must NOT reach the AI as if it were the filing's text.
    monkeypatch.setattr(conv, "_extract_text",
                        lambda p: "ÖËõÙ©ËéÝ Ë£ Ý¬¤ÅƴÙ¬ôÅ Ƥ ¾¬£Ýäû¾ ä©Ý ©ô Ý©ÖÅÙÙä¬ôÝ \x02\x01 ÖÙÝÅä" * 4)
    md = pdf_to_markdown(Path("x.pdf"), _f())
    assert "extracted: garbled" in md
    assert "couldn't be read" in md.lower()


def test_clean_english_text_is_not_garbled(monkeypatch):
    # a normal text PDF (concalls, annual reports) sits ~0.99 ASCII — must stay "ok"
    monkeypatch.setattr(conv, "_extract_text",
                        lambda p: "Titan Company reported strong revenue growth across its jewellery and watches segments. " * 4)
    md = pdf_to_markdown(Path("x.pdf"), _f())
    assert "extracted: ok" in md


def test_strip_garbled_lines_drops_mojibake_keeps_clean_text():
    # a mostly-good slide deck (clean text + a few fancy-font mojibake lines): keep the signal,
    # drop the noise, so the AI isn't handed garbage in the middle of a real document.
    raw = ("Many People see us as a Jewellery Company\n"
           "ÖËõÙ©ËéÝ Ë£ Ý¬¤ÅƴÙ¬ôÅ Ƥ ¾¬£Ýäû¾ ä©Ý ©ô Ý©ÖÅ\n"
           "Watches Division grew in the premium segment\n"
           "\x02\x01Å¤¤¬Å¤ ä© éÝäËÄÙ Åô¬¬Å¤ õ¬ä© ä©Äƨ\n"
           "FY26 total income crossed seventy six thousand crore")
    out = conv._strip_garbled_lines(raw)
    assert "Many People see us as a Jewellery Company" in out
    assert "Watches Division grew" in out
    assert "FY26 total income crossed" in out
    assert "ÖËõÙ" not in out and "Å¤¤¬Å¤" not in out   # the mojibake lines are gone


def test_each_page_gets_a_marker_so_skills_can_cite_the_page(monkeypatch):
    class Page:
        def __init__(self, t): self.t = t
        def extract_text(self): return self.t
    class Reader:
        def __init__(self, _): self.pages = [Page("Revenue rose 12%"), Page(""), Page("Auditor: X & Co")]
    monkeypatch.setattr(conv, "PdfReader", Reader)
    text = conv._extract_text(Path("x.pdf"))
    # the blank page 2 is skipped, but page 3 keeps its real number
    assert text == "<!-- page 1 -->\nRevenue rose 12%\n\n<!-- page 3 -->\nAuditor: X & Co"


def test_a_thin_scan_is_still_thin_even_with_page_markers(monkeypatch):
    monkeypatch.setattr(conv, "_extract_text", lambda p: "<!-- page 1 -->\nPage 1\n\n<!-- page 2 -->\nx")
    assert "extracted: thin" in pdf_to_markdown(Path("x.pdf"), _f())


class _Page:
    def __init__(self, text): self.text = text
    def extract_text(self):
        if self.text is None:
            raise LimitReachedError("too many tokens")
        return self.text


def _reader(*texts):
    class Reader:
        def __init__(self, _): self.pages = [_Page(t) for t in texts]
    return Reader


def test_one_unreadable_page_does_not_cost_the_other_pages(monkeypatch):
    monkeypatch.setattr(conv, "PdfReader", _reader("Revenue rose 12%", None))
    assert conv._extract_text(Path("x.pdf")) == (
        "<!-- page 1 -->\nRevenue rose 12%\n\n<!-- page 2 could not be read -->")


def test_a_pdf_with_no_readable_page_is_marked_failed(monkeypatch):
    monkeypatch.setattr(conv, "PdfReader", _reader(None, None))
    assert "extracted: failed" in pdf_to_markdown(Path("x.pdf"), _f())


def test_a_figure_beside_a_label_keeps_its_gap(tmp_path):
    # The figure sits a few points above its label, as beside a two-line label in a table. pypdf 4
    # then dropped the gap and made a figure that is not in the filing ("2025-26431.66").
    writer = PdfWriter()
    page = writer.add_blank_page(width=400, height=200)
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                             NameObject("/Subtype"): NameObject("/Type1"),
                             NameObject("/BaseFont"): NameObject("/Helvetica")})
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 10 Tf 1 0 0 1 20 100 Tm (Interim Dividend FY 2025-26) Tj "
                    b"1 0 0 1 170 104 Tm (431.66) Tj 1 0 0 1 220 104 Tm (40.94) Tj ET")
    page[NameObject("/Contents")] = writer._add_object(stream)
    pdf = tmp_path / "table.pdf"
    writer.write(pdf)
    assert "FY 2025-26 431.66 40.94" in conv._extract_text(pdf)


def test_a_dense_newspaper_page_is_allowed_more_steps_than_the_library_default(monkeypatch):
    # Tanla's 28 Oct 2026 postal-ballot notice: 4,638 characters behind more than 2 million steps.
    seen = []
    class Page:
        def extract_text(self):
            seen.append(get_configuration().stream_parsing_work_maximum_count)
            return "Notice is hereby given"
    monkeypatch.setattr(conv, "PdfReader", lambda _: type("R", (), {"pages": [Page()]}))
    conv._extract_text(Path("x.pdf"))
    assert seen == [conv.MAX_PAGE_STEPS]
