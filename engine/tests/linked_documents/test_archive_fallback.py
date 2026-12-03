"""A filed link that has died is read from the Web Archive copy made around the filing.

Real cases (3 Dec 2026): Indian Hotels' Q1 FY23 letter links a host that no longer resolves;
Escorts' links a page that now times out; L&T's links an archive page whose live view shows
only the current year, while copies taken after the filing list the FY24 transcripts.
"""
import json
from datetime import date

import httpx

from engine.linked_documents import resolver
from engine.linked_documents.candidates import parse_html_candidates
from engine.linked_documents.models import DocumentContext, HttpDocument
from engine.linked_documents.safety import HostUnresolved, UnsafeUrl

from .test_resolver import cover_pdf, make_pdf


def concall(filed: date, headline: str = "Transcript of Earnings Call Q2 FY24") -> DocumentContext:
    return DocumentContext(
        company="Example Limited",
        folder="concalls",
        filing_date=filed,
        headline=headline,
        source_url="https://www.bseindia.com/original.pdf",
    )


def letter(link: str) -> bytes:
    return cover_pdf(
        link,
        "BSE Limited pursuant to Regulation 30 the transcript of the Earnings Call for the quarter "
        "ended September 30, 2023 is available at the following link",
    )


def web(documents: dict[str, HttpDocument], dead: tuple[str, ...] = ()):
    calls: list[str] = []

    def fetch(url: str, expected: str) -> HttpDocument:
        calls.append(url)
        if any(url.startswith(prefix) for prefix in dead) or url not in documents:
            raise httpx.ConnectTimeout("timed out")
        return documents[url]

    return fetch, calls


def allow(url: str) -> str:
    return url


TRANSCRIPT = make_pdf("Earnings Conference Call transcript", pages=20)


def test_onclick_url_with_spaces_is_read_whole():
    html = (
        b"<span>Q2FY27</span><a href=\"#\" onclick=\"fnDownloadpdf('https://ir.example.com/upload/"
        b"FY2027 Q2FY27 Earnings Call Transcript.pdf')\">Download</a>"
    )
    parsed = parse_html_candidates(html, "https://ir.example.com/Transcripts.aspx")
    assert [c.url for c in parsed] == [
        "https://ir.example.com/upload/FY2027%20Q2FY27%20Earnings%20Call%20Transcript.pdf"
    ]


def test_dead_host_pdf_link_is_read_from_the_archive_copy_of_the_filing_date():
    link = "https://gone.example.com/files/Transcript_Q2_FY24.pdf"

    def validate(url: str) -> str:
        if url.startswith("https://gone.example.com"):
            raise HostUnresolved("hostname could not be resolved")
        return url

    archived = f"https://web.archive.org/web/20231103id_/{link}"
    fetch, calls = web({archived: HttpDocument(archived, "application/pdf", TRANSCRIPT)})

    result = resolver.resolve_document(concall(date(2023, 11, 3)), letter(link), fetch=fetch,
                                       validate=validate)

    assert result.status == "resolved"
    assert result.pdf == TRANSCRIPT
    assert result.source_url == archived
    assert "Web Archive" in result.reason
    assert calls == [archived]


def test_a_private_address_is_never_tried_in_the_archive():
    link = "https://internal.example.com/Transcript_Q2_FY24.pdf"

    def validate(url: str) -> str:
        raise UnsafeUrl("hostname resolves to a non-public address")

    fetch, calls = web({})
    result = resolver.resolve_document(concall(date(2023, 11, 3)), letter(link), fetch=fetch,
                                       validate=validate)

    assert result.status == "unresolved"
    assert calls == []


def cdx(url: str, *stamps: str) -> HttpDocument:
    rows = [["timestamp", "original"]] + [[s, url] for s in stamps]
    return HttpDocument("https://web.archive.org/cdx", "application/json", json.dumps(rows).encode())


def test_timed_out_page_is_read_from_a_capture_after_the_filing_then_the_archived_pdf():
    landing = "https://www.issuer.example.com/investors/overview.html"
    pdf = "https://www.issuer.example.com/templates/Q2FY24-Concall-Transcript.pdf"
    capture = f"https://web.archive.org/web/20231110101629id_/{landing}"
    html = b'<a href="/templates/Q2FY24-Concall-Transcript.pdf">Q2FY24 Concall Transcript</a>'
    archived_pdf = f"https://web.archive.org/web/20231103id_/{pdf}"
    fetch, calls = web(
        {
            resolver.capture_list_url(landing, date(2023, 11, 3)): cdx(landing, "20231110101629"),
            capture: HttpDocument(capture, "text/html", html),
            archived_pdf: HttpDocument(archived_pdf, "application/pdf", TRANSCRIPT),
        },
        dead=("https://www.issuer.example.com",),
    )

    result = resolver.resolve_document(concall(date(2023, 11, 3)), letter(landing), fetch=fetch,
                                       validate=allow)

    assert result.status == "resolved"
    assert result.source_url == archived_pdf
    assert calls[0] == landing and pdf in calls and calls[-1] == archived_pdf


def test_live_page_without_the_quarter_falls_to_later_captures_and_the_live_pdf():
    landing = "https://ir.example.com/Transcripts-Archives.aspx"
    pdf = "https://ir.example.com/upload/FY2024 Transcript Q2FY24.pdf"
    live_html = (b"<a onclick=\"fnDownloadpdf('https://ir.example.com/upload/"
                 b"FY2027 Q2FY27 Earnings Call Transcript.pdf')\">Q2FY27 Transcript</a>")
    first = f"https://web.archive.org/web/20240112083534id_/{landing}"
    second = f"https://web.archive.org/web/20240303055411id_/{landing}"
    second_html = (b"<span>Q2FY24 Transcript</span><a onclick=\"fnDownloadpdf('" + pdf.encode()
                   + b"')\">Download</a>")
    encoded = pdf.replace(" ", "%20")
    fetch, calls = web(
        {
            landing: HttpDocument(landing, "text/html", live_html),
            resolver.capture_list_url(landing, date(2023, 11, 3)):
                cdx(landing, "20240112083534", "20240303055411"),
            first: HttpDocument(first, "text/html", b"<p>no links in this copy</p>"),
            second: HttpDocument(second, "text/html", second_html),
            encoded: HttpDocument(encoded, "application/pdf", TRANSCRIPT),
        }
    )

    result = resolver.resolve_document(concall(date(2023, 11, 3)), letter(landing), fetch=fetch,
                                       validate=allow)

    assert result.status == "resolved"
    assert result.source_url == encoded
    assert "Web Archive" in result.reason


def test_archive_that_has_nothing_keeps_the_live_reason():
    landing = "https://ir.example.com/Transcripts-Archives.aspx"
    fetch, _calls = web(
        {
            landing: HttpDocument(landing, "text/html", b"<p>nothing</p>"),
            resolver.capture_list_url(landing, date(2023, 11, 3)): cdx(landing),
        }
    )

    result = resolver.resolve_document(concall(date(2023, 11, 3)), letter(landing), fetch=fetch,
                                       validate=allow)

    assert result.status == "unresolved"
    assert result.reason == "could not select one unique replacement PDF"
    assert result.action_url == landing


def test_period_read_from_quarter_and_half_year_and_from_a_month_without_a_day():
    from engine.linked_documents.candidates import infer_period_tokens

    lt = concall(date(2026, 11, 2), "Transcript of Q2 / H1 FY27 Earnings Call")
    assert "q2fy27" in infer_period_tokens(lt, "")
    escorts = concall(date(2022, 8, 5), "Weblink of Earning Call Transcript")
    assert "q1fy23" in infer_period_tokens(
        escorts, "the earning performance of Quarter ended June 2022 has been uploaded"
    )
