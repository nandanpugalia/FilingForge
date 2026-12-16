"""Merging BSE's two filing sources into one listing.

Announcements carry everything from ~2010 but only carry annual reports from
2015 (LODR Reg. 34(1)). The archive carries annual reports from 1997. A library
wants both, with the overlap counted once.
"""
import httpx

from engine.bse_client import BSEClient
from engine.fetcher import list_all_filings
from engine.models import CURATED_BY_KEY

AR_SPEC = CURATED_BY_KEY["annual_report"]
RESULTS_SPEC = CURATED_BY_KEY["results"]

ANN_ROWS = {"Table": [
    {"NEWSID": "ann-ar-2026", "DissemDT": "2026-06-19T10:00:00", "HEADLINE": "Annual Report 2026",
     "ATTACHMENTNAME": "shared-2026.pdf", "CATEGORYNAME": "Others",
     "SUBCATNAME": "Reg. 34 (1) Annual Report"},
    {"NEWSID": "ann-res", "DissemDT": "2026-05-01T10:00:00", "HEADLINE": "Q4 Results",
     "ATTACHMENTNAME": "res.pdf", "CATEGORYNAME": "Result", "SUBCATNAME": "Financial Results"},
]}

AR_ROWS = {"Table": [
    # Same document the announcements feed already offers, as a full URL.
    {"Scripcode": "500495", "Year": "2026", "Fld_AuthoriseDate": "2026-06-19T10:00:00",
     "PDFDownload": "https://www.bseindia.com/xml-data/corpfiling/AttachHis/shared-2026.pdf"},
    # Pre-2015: exists ONLY in the archive.
    {"Scripcode": "500495", "Year": "2003", "Fld_AuthoriseDate": None,
     "PDFDownload": "https://www.bseindia.com/HIS_ANN_RPT/HISTANNR/2003/X-500495-MARCH-2003.PDF"},
]}


def _client(ann=ANN_ROWS, archive=AR_ROWS, archive_status=200):
    def handler(req):
        if "AnnualReport_New" in str(req.url):
            return httpx.Response(archive_status, json=archive)
        return httpx.Response(200, json=ann if int(dict(req.url.params)["pageno"]) == 1 else {"Table": []})
    return BSEClient(transport=httpx.MockTransport(handler), rate_delay=0, retry_backoff=0)


def test_keeps_the_announcement_filings():
    out = list_all_filings("500495", [AR_SPEC, RESULTS_SPEC], 5, _client())
    assert "ann-res" in {f.news_id for f in out}


def test_adds_pre_2015_reports_that_only_the_archive_has():
    out = list_all_filings("500495", [AR_SPEC], 25, _client())
    assert "AR-500495-2003" in {f.news_id for f in out}


def test_counts_a_report_in_both_sources_once():
    out = list_all_filings("500495", [AR_SPEC], 25, _client())
    reports_2026 = [f for f in out if "2026" in f.headline]
    assert len(reports_2026) == 1


def test_prefers_the_announcement_id_so_existing_libraries_do_not_redownload():
    # already_have() keys on news_id. If the archive entry won, every existing
    # user would re-fetch an annual report they already have.
    out = list_all_filings("500495", [AR_SPEC], 25, _client())
    assert "ann-ar-2026" in {f.news_id for f in out}
    assert "AR-500495-2026" not in {f.news_id for f in out}


def test_does_not_touch_the_archive_when_annual_reports_are_not_selected():
    seen = []

    def handler(req):
        seen.append(str(req.url))
        if "AnnualReport_New" in str(req.url):
            return httpx.Response(200, json=AR_ROWS)
        return httpx.Response(200, json=ANN_ROWS if int(dict(req.url.params)["pageno"]) == 1 else {"Table": []})

    client = BSEClient(transport=httpx.MockTransport(handler), rate_delay=0, retry_backoff=0)
    list_all_filings("500495", [RESULTS_SPEC], 5, client)
    assert not any("AnnualReport_New" in u for u in seen)


def test_everything_mode_still_reads_the_archive():
    out = list_all_filings("500495", [], 25, _client(), everything=True)
    assert "AR-500495-2003" in {f.news_id for f in out}


def test_counts_a_report_once_even_when_bse_gives_it_two_attachment_ids():
    # Found in beta on Escorts FY2020-FY2023: BSE serves the SAME annual report
    # from its two systems under DIFFERENT attachment GUIDs, so matching on the
    # attachment alone lets a duplicate through. The filing DATE is identical to
    # the day in every observed case, and is the stable identity.
    ann = {"Table": [
        {"NEWSID": "ann-ar-2020", "DissemDT": "2020-08-02T10:00:00",
         "HEADLINE": "This is to inform you that the Seventy Fourth Annual General Meeting",
         "ATTACHMENTNAME": "f0868fee-guid-a.pdf", "CATEGORYNAME": "Others",
         "SUBCATNAME": "Reg. 34 (1) Annual Report"},
    ]}
    archive = {"Table": [
        {"Scripcode": "500495", "Year": "2020", "Fld_AuthoriseDate": "2020-08-02T00:00:00",
         "PDFDownload": "https://www.bseindia.com/bseplus/AnnualReport/500495/DIFFERENT-guid-b.pdf"},
    ]}
    out = list_all_filings("500495", [AR_SPEC], 25, _client(ann=ann, archive=archive))
    assert len(out) == 1
    assert out[0].news_id == "ann-ar-2020"   # announcement wins → no re-download


def test_the_archive_still_supplies_a_year_the_announcements_lack():
    # The date-dedupe must not swallow genuinely archive-only years.
    out = list_all_filings("500495", [AR_SPEC], 25, _client())
    assert "AR-500495-2003" in {f.news_id for f in out}


def test_an_unavailable_archive_does_not_lose_the_announcements():
    # Some scrips 404 the archive endpoint. That must degrade, not fail the pull.
    client = BSEClient(
        transport=_client(archive_status=500)._client._transport,
        rate_delay=0,
        retry_backoff=0,
    )
    out = list_all_filings("500495", [AR_SPEC, RESULTS_SPEC], 25, client)
    assert {"ann-ar-2026", "ann-res"} <= {f.news_id for f in out}


def test_a_library_filled_from_the_archive_does_not_download_the_report_again(tmp_path):
    # A library first built from the archive holds AR-<scrip>-<year>; the listing now
    # prefers the announcement id, so that id is carried as an alias and counts as held.
    from engine.models import Filing
    from engine.organiser import already_have, record_seen

    out = list_all_filings("500495", [AR_SPEC], 25, _client())
    report = next(f for f in out if f.news_id == "ann-ar-2026")
    assert report.aliases == ("AR-500495-2026",)
    record_seen(tmp_path, Filing("AR-500495-2026", "2026-06-19", "Annual Report 2026", "x.pdf",
                                 "annual-reports", "Annual Reports"))
    assert already_have(tmp_path, report)
    assert not any(f.aliases for f in out if f.news_id != "ann-ar-2026")
