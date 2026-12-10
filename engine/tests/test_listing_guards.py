"""Listing guards: Stop works while filings are still being listed, and a listing that
fills every page without a row count is never reported as complete."""
import httpx
import pytest

from engine.bse_client import BSEClient
from engine.errors import BSEUnavailableError
from engine.fetcher import ListingCancelled, list_filings
from engine.library import build_library
from engine.models import CURATED_BY_KEY

RESULTS = CURATED_BY_KEY["results"]


def _rows(n):
    return [{"NEWSID": f"n{i}", "DissemDT": "2026-01-01T10:00:00", "HEADLINE": "Results",
             "ATTACHMENTNAME": f"a{i}.pdf", "CATEGORYNAME": "Result", "SUBCATNAME": "Financial Results"}
            for i in range(n)]


def test_stop_during_listing_ends_the_listing_between_pages():
    asked = []

    def handler(req):
        asked.append(req.url.params["pageno"])
        return httpx.Response(200, json={"Table": _rows(50)})

    stop = iter([False, False, True])
    client = BSEClient(transport=httpx.MockTransport(handler), rate_delay=0)
    with pytest.raises(ListingCancelled):
        list_filings("500001", [RESULTS], 1, client, should_cancel=lambda: next(stop))
    assert asked == ["1", "2"]


def test_a_build_stopped_while_listing_is_reported_cancelled_not_failed(tmp_path):
    client = BSEClient(transport=httpx.MockTransport(
        lambda req: httpx.Response(200, json={"Table": _rows(50)})), rate_delay=0)
    res = build_library("500001", "ACME", tmp_path, [RESULTS], 1, client, should_cancel=lambda: True)
    assert res.cancelled and res.downloaded == [] and res.failed == []
    assert (tmp_path / "ACME" / "INDEX.md").exists()


def test_every_page_full_with_no_row_count_is_an_error_not_a_complete_list():
    client = BSEClient(transport=httpx.MockTransport(
        lambda req: httpx.Response(200, json={"Table": _rows(50)})), rate_delay=0)
    with pytest.raises(BSEUnavailableError):
        list_filings("500001", [RESULTS], 1, client)
