"""The company-website pass inside a library build, and what library.json remembers."""
import json

import httpx
import pytest

from engine.bse_client import BSEClient
from engine.errors import FilingForgeError
from engine.investor_pages import Page
from engine.library import build_library, refresh_library
from engine.models import CURATED_BY_KEY
from engine.organiser import company_dir

RESULTS = CURATED_BY_KEY["results"]


def _bse():
    return BSEClient(transport=httpx.MockTransport(lambda req: httpx.Response(200, json={"Table": []})),
                     rate_delay=0)


def _site():
    pages = {"https://acme.com/": b'<a href="/q2-results-2026.pdf">Results</a>',
             "https://acme.com/q2-results-2026.pdf": b"%PDF-1.4 q2"}
    asked = []

    def get(url, expected):
        asked.append(url)
        return Page("ok", pages[url]) if url in pages else Page("error", reason="HTTP 404")
    get.asked = asked
    return get


def test_a_build_with_a_website_saves_its_files_and_remembers_code_and_site(tmp_path):
    res = build_library("500001", "ACME", tmp_path, [RESULTS], 1, _bse(), website="acme.com", website_get=_site())
    assert len(res.downloaded) == 1 and res.website == {"status": "done", "saved": 1, "reason": ""}
    config = json.loads((tmp_path / "ACME" / "library.json").read_text())
    assert config["scrip_code"] == "500001" and config["website"] == "acme.com"
    assert "## Quarterly" in (tmp_path / "ACME" / "INDEX.md").read_text()


def test_a_refresh_reads_the_saved_website_again_without_being_told(tmp_path):
    build_library("500001", "ACME", tmp_path, [RESULTS], 1, _bse(), website="acme.com", website_get=_site())
    again = _site()
    res = refresh_library(tmp_path / "ACME", "500001", [RESULTS], 1, _bse(), website_get=again)
    assert again.asked == ["https://acme.com/"] and res.website["status"] == "done"


def test_a_bad_website_address_leaves_the_bse_library_intact(tmp_path):
    res = build_library("500001", "ACME", tmp_path, [RESULTS], 1, _bse(), website="not a site")
    assert res.website["status"] == "invalid"
    config = json.loads((tmp_path / "ACME" / "library.json").read_text())
    assert "website" not in config and (tmp_path / "ACME" / "INDEX.md").exists()


def test_no_website_means_no_website_pass(tmp_path):
    res = build_library("500001", "ACME", tmp_path, [RESULTS], 1, _bse())
    assert res.website is None


@pytest.mark.parametrize("bad", ["..", "!!!", "", "/"])
def test_a_folder_name_that_cleans_to_nothing_is_refused(tmp_path, bad):
    with pytest.raises(FilingForgeError):
        company_dir(tmp_path, bad)
    assert company_dir(tmp_path, "m&m").name == "MM"


def test_a_website_pass_that_crashes_still_leaves_the_library_indexed(tmp_path):
    def boom(url, expected):
        raise RuntimeError("odd site")
    res = build_library("500001", "ACME", tmp_path, [RESULTS], 1, _bse(), website="acme.com", website_get=boom)
    assert res.website["status"] == "failed"
    assert (tmp_path / "ACME" / "INDEX.md").exists() and (tmp_path / "ACME" / "library.json").exists()


def test_the_website_goes_first_and_bse_skips_a_file_the_site_already_gave(tmp_path):
    from engine.tests.test_library import AR, _full_client
    order = []
    bse = _full_client()
    real_get = bse._get
    bse._get = lambda *a, **k: (order.append("bse"), real_get(*a, **k))[1]
    pages = {"https://acme.com/": b'<a href="/annual-report-2024-25.pdf">Annual Report 2024-25</a>',
             "https://acme.com/annual-report-2024-25.pdf": b"%PDF-1.7 one"}   # same bytes as BSE's ar-1

    def get(url, expected):
        order.append("site")
        return Page("ok", pages[url]) if url in pages else Page("error", reason="HTTP 404")

    res = build_library("532790", "TANLA", tmp_path, [AR], 5, bse, website="acme.com", website_get=get)
    assert order.index("site") < order.index("bse")
    assert "ar-1" in res.skipped and "ar-2" in res.downloaded
    assert len(list((tmp_path / "TANLA").rglob("*.pdf"))) == 2
    again = refresh_library(tmp_path / "TANLA", "532790", [AR], 5, _full_client(), website_get=get)
    assert again.downloaded == [] and len(list((tmp_path / "TANLA").rglob("*.pdf"))) == 2
