"""The company-website source: investor pages on the company's own domain."""
import json

import httpx
import pytest

from engine import investor_pages as ip
from engine.indexer import build_index
from engine.investor_pages import Page


def site(pages):
    asked = []

    def get(url, expected):
        asked.append(url)
        v = pages.get(url)
        return v if isinstance(v, Page) else Page("ok", v) if v is not None else Page("error", reason="HTTP 404")

    get.asked = asked
    return get


def page(*links):
    return "".join(f'<a href="{h}">{t}</a>' for h, t in links).encode()


def pdf(tag):
    return b"%PDF-1.4 " + tag.encode()


def test_kinds_are_told_apart_and_returns_and_policies_are_not_wanted():
    assert ip.kind("marksans-annual-report-2025-26.pdf") == "annual report"
    assert ip.kind("FY27-Q2-Earnings-Call-Transcript.pdf") == "transcript"
    assert ip.kind("Q2FY27-Earnings-Presentation.pdf") == "presentation"
    assert ip.kind("standalone-results-dec-13.pdf") == "results"
    assert ip.kind("form_mgt_7.pdf") == "" and ip.kind("code-of-conduct.pdf") == ""


def test_public_date_only_when_the_title_states_a_full_day():
    assert ip.public_date("Press-Release-on-Oct-30-2026.pdf") == "2026-10-30"
    assert ip.public_date("IntimationSE20261105_for_meeting.pdf") == "2026-11-05"
    assert ip.public_date("outcome 05.11.2026") == "2026-11-05"
    assert ip.public_date("04 th August 2026 Submission of Annual Report") == "2026-08-04"
    assert ip.public_date("23 rd September 2025 Press Release") == "2025-09-23"
    assert ip.public_date("annual-report-2025-26.pdf") == "" and ip.public_date("report 2026/07") == ""


def test_old_years_are_left_out_and_undated_names_kept():
    assert ip.too_old("annual-report-2008-09.pdf", 2011) and ip.too_old("results FY09", 2011)
    assert not ip.too_old("annual-report-2011-12.pdf", 2011) and not ip.too_old("transcript.pdf", 2011)


def test_website_is_normalised_to_https_and_exchanges_are_refused():
    assert ip.normalise_website("acme.com") == "https://acme.com/"
    assert ip.normalise_website(" http://www.Acme.com/investors ") == "https://www.acme.com/investors"
    for bad in ("", "acme", "ftp://acme.com", "https://www.bseindia.com/"):
        with pytest.raises(ValueError):
            ip.normalise_website(bad)


def test_exchange_files_and_other_websites_are_never_fetched(tmp_path):
    home = "https://www.acme.com/"
    get = site({home: page(("/investors/", "Investors")),
                "https://www.acme.com/investors/": page(
                    ("https://www.bseindia.com/x/annual-report-2020.pdf", "Annual Report 2020"),
                    ("https://nsearchives.nseindia.com/y/transcript.pdf", "Transcript"),
                    ("https://elsewhere.org/annual-report-2021.pdf", "Annual Report"),
                    ("https://cdn.acme.com/annual-report-2022.pdf", "Annual Report 2022"),
                    ("/files/annual-report-2008.pdf", "Annual Report 2008"),
                    ("/subsidiary-annual-reports.html", "Subsidiaries")),
                "https://cdn.acme.com/annual-report-2022.pdf": pdf("ar22")})
    res = ip.collect_investor_pages(tmp_path, "www.acme.com", get=get)
    assert res.status == "done" and len(res.saved) == 1
    assert not [u for u in get.asked if "bseindia" in u or "nseindia" in u or "elsewhere" in u or "subsidiary" in u]
    saved = list((tmp_path / "annual-reports").rglob("*.pdf"))
    assert len(saved) == 1 and saved[0].parent.name == "undated"
    md = saved[0].with_suffix(".md").read_text()
    assert "source_pdf: https://cdn.acme.com/annual-report-2022.pdf" in md
    assert "category: Annual Reports (company website)" in md
    ledger = json.loads((tmp_path / ip.LEDGER).read_text())["links"]
    assert ledger["https://www.bseindia.com/x/annual-report-2020.pdf"] == "exchange file: link only"
    assert ledger["https://elsewhere.org/annual-report-2021.pdf"] == "another website"


def test_a_refusal_stops_that_site(tmp_path):
    get = site({"https://acme.com/": page(("/investors/", "Investors"), ("/results/", "Results")),
                "https://acme.com/investors/": Page("refused", reason="HTTP 403"),
                "https://acme.com/results/": page(("/a-results-2022.pdf", "Results"))})
    res = ip.collect_investor_pages(tmp_path, "acme.com", get=get)
    assert res.status == "refused" and res.reason == "HTTP 403"
    assert get.asked == ["https://acme.com/", "https://acme.com/investors/"]


def test_a_file_already_in_the_library_is_not_saved_again_and_a_rerun_fetches_nothing_twice(tmp_path):
    (tmp_path / "quarterly" / "2022").mkdir(parents=True)
    (tmp_path / "quarterly" / "2022" / "2022-05-01_bse-copy__1.pdf").write_bytes(pdf("held"))
    get = site({"https://acme.com/": page(("/a-results-2022.pdf", "Results"), ("/b-results-2023.pdf", "Results")),
                "https://acme.com/a-results-2022.pdf": pdf("held"), "https://acme.com/b-results-2023.pdf": pdf("new")})
    first = ip.collect_investor_pages(tmp_path, "acme.com", get=get)
    again = ip.collect_investor_pages(tmp_path, "acme.com", get=get)
    assert (len(first.saved), first.skipped) == (1, 1) and again.saved == []
    assert get.asked.count("https://acme.com/b-results-2023.pdf") == 1
    assert get.asked.count("https://acme.com/a-results-2022.pdf") == 1
    assert len(list(tmp_path.rglob("*.pdf"))) == 2


def test_a_network_error_is_tried_again_next_time_but_a_non_pdf_is_not(tmp_path):
    pages = {"https://acme.com/": page(("/a-results-2022.pdf", "Results"), ("/b-results-2023.pdf", "Results")),
             "https://acme.com/a-results-2022.pdf": Page("error", reason="ConnectTimeout"),
             "https://acme.com/b-results-2023.pdf": b"<html>login</html>"}
    get = site(pages)
    ip.collect_investor_pages(tmp_path, "acme.com", get=get)
    pages["https://acme.com/a-results-2022.pdf"] = pdf("a")
    res = ip.collect_investor_pages(tmp_path, "acme.com", get=get)
    assert len(res.saved) == 1 and get.asked.count("https://acme.com/b-results-2023.pdf") == 1


def test_stop_ends_the_run_and_keeps_what_was_saved(tmp_path):
    get = site({"https://acme.com/": page(("/a-results-2022.pdf", "Results"), ("/b-results-2023.pdf", "Results")),
                "https://acme.com/a-results-2022.pdf": pdf("a"), "https://acme.com/b-results-2023.pdf": pdf("b")})
    res = ip.collect_investor_pages(tmp_path, "acme.com", get=get,
                                    should_cancel=lambda: any(tmp_path.rglob("*.pdf")))
    assert res.status == "cancelled" and len(res.saved) == 1
    assert list(tmp_path.rglob("*.part")) == []


def test_dated_and_undated_website_files_read_cleanly_in_the_index(tmp_path):
    get = site({"https://acme.com/": page(("/Press-Release-results-Oct-30-2026.pdf", "Q2 results"),
                                           ("/annual-report.pdf", "Annual Report"))}
               | {"https://acme.com/Press-Release-results-Oct-30-2026.pdf": pdf("q2"),
                  "https://acme.com/annual-report.pdf": pdf("ar")})
    ip.collect_investor_pages(tmp_path, "acme.com", get=get)
    text = build_index(tmp_path, "ACME").read_text(encoding="utf-8")
    assert "**2026-10-30** — Financial results" in text
    assert "**undated** — Annual report" in text


# ---------------------------------------------------------------- the real fetcher, offline

def _fetcher(handler, **kw):
    client = httpx.Client(transport=httpx.MockTransport(handler))
    resolve = lambda host: ("93.184.216.34",)
    f = ip.PoliteFetcher("https://acme.com/", client=client, sleep=kw.get("sleep", lambda s: None))
    from engine.linked_documents import safety
    f._fetch_public_document = lambda *a, **k: safety.fetch_public_document(*a, resolve=resolve, **k)
    return f


def test_the_fetcher_is_honest_obeys_robots_and_reports_a_bot_check_as_a_refusal():
    seen = []

    def handler(req):
        seen.append((str(req.url), req.headers["user-agent"]))
        if req.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /private/\n")
        if req.url.path == "/check":
            return httpx.Response(200, text="<title>Attention Required</title> captcha")
        return httpx.Response(200, text="<a href='/x.pdf'>x</a>")

    f = _fetcher(handler)
    assert f("https://acme.com/investors", "html").outcome == "ok"
    assert f("https://acme.com/private/a", "html").outcome == "refused"
    assert f("https://acme.com/check", "html").outcome == "refused"
    assert all(ua == ip.USER_AGENT for _, ua in seen)
    assert not any("/private/" in u for u, _ in seen)


def test_the_fetcher_treats_403_as_a_refusal_and_404_as_an_error():
    def handler(req):
        return httpx.Response({"/robots.txt": 404, "/gone": 404}.get(req.url.path, 403))

    f = _fetcher(handler)
    assert f("https://acme.com/gone", "html").outcome == "error"
    assert f("https://acme.com/blocked", "html").outcome == "refused"


def test_the_fetcher_never_follows_a_redirect_to_an_exchange():
    def handler(req):
        if req.url.host == "acme.com" and req.url.path == "/ar.pdf":
            return httpx.Response(302, headers={"Location": "https://www.bseindia.com/ar.pdf"})
        if req.url.host.endswith("bseindia.com"):
            raise AssertionError("fetched an exchange")
        return httpx.Response(404)

    assert _fetcher(handler)("https://acme.com/ar.pdf", "pdf").outcome == "error"


def test_files_over_the_cap_are_left_for_the_next_run_not_forgotten(tmp_path, monkeypatch):
    monkeypatch.setattr(ip, "MAX_FILES", 1)
    get = site({"https://acme.com/": page(("/a-results-2022.pdf", "Results"), ("/b-results-2023.pdf", "Results")),
                "https://acme.com/a-results-2022.pdf": pdf("a"), "https://acme.com/b-results-2023.pdf": pdf("b")})
    first = ip.collect_investor_pages(tmp_path, "acme.com", get=get)
    second = ip.collect_investor_pages(tmp_path, "acme.com", get=get)
    assert len(first.saved) == 1 and len(second.saved) == 1
    assert len(list(tmp_path.rglob("*.pdf"))) == 2


def test_a_robots_txt_that_mentions_captcha_paths_does_not_block_the_site():
    def handler(req):
        if req.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /captcha/\nDisallow: /cdn-cgi/challenge-platform/\n")
        return httpx.Response(200, text="<a href='/x.pdf'>x</a>")

    f = _fetcher(handler)
    assert f("https://acme.com/investors", "html").outcome == "ok"
    assert f("https://acme.com/captcha/x", "html").outcome == "refused"


def test_a_busy_site_is_retried_after_the_wait_it_asks_for_then_given_up():
    calls, waits = [], []

    def handler(req):
        calls.append(req.url.path)
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        if req.url.path == "/once" and calls.count("/once") == 1:
            return httpx.Response(429, headers={"Retry-After": "3"})
        if req.url.path == "/always":
            return httpx.Response(503)
        return httpx.Response(200, text="<a href='/x.pdf'>x</a>")

    f = _fetcher(handler, sleep=waits.append)
    assert f("https://acme.com/once", "html").outcome == "ok" and waits == [3.0]
    assert f("https://acme.com/always", "html").outcome == "refused"
    assert calls.count("/always") == 3
