"""List + download BSE filings (endpoints confirmed in spike). Pure over the BSEClient seam."""
from __future__ import annotations
import re
from dataclasses import replace
from datetime import date, timedelta
from .bse_client import BSEClient
from .errors import BSEUnavailableError, DownloadError, FilingForgeError
from .models import Filing, CategorySpec, CURATED_BY_KEY, slug

ANN_URL = "https://api.bseindia.com/BseIndiaAPI/api/AnnSubCategoryGetData/w"
_PDF_BASES = [   # SPIKE FINDING: AttachHis serves real %PDF; AttachLive is stale (HTML). Try both.
    "https://www.bseindia.com/xml-data/corpfiling/AttachHis/",
    "https://www.bseindia.com/xml-data/corpfiling/AttachLive/",
]
_MAX_PAGES = 50
_LINKED_DOCUMENT_SPECS = tuple(
    CURATED_BY_KEY[key] for key in ("annual_report", "results", "investor_ppt", "concall")
)

# BSE's SECOND filing source. Annual reports only reach the announcements feed
# from 2015, when LODR Reg. 34(1) started requiring them; this archive carries
# them from 1997, for delisted companies as well as live ones. It is what takes
# a library's coverage back two decades.
AR_URL = "https://api.bseindia.com/BseIndiaAPI/api/AnnualReport_New/w"


def _results_outcome(row: dict) -> bool:
    """Many companies file quarterly results only as a board-meeting outcome (NEPHROPLUS 2026)."""
    if (row.get("CATEGORYNAME") or "").strip() != "Board Meeting" or \
            (row.get("SUBCATNAME") or "").strip() != "Outcome of Board Meeting":
        return False
    return bool(re.search(r"financial\s+results", f"{row.get('HEADLINE') or ''} {row.get('MORE') or ''}", re.I))


def _classify(row: dict, specs: list[CategorySpec], everything: bool):
    """Return (folder, category_label) if this row should be kept, else None."""
    cat = (row.get("CATEGORYNAME") or "").strip()
    sub = (row.get("SUBCATNAME") or "").strip()
    results = CURATED_BY_KEY["results"]
    if (everything or results in specs) and _results_outcome(row):
        return (results.folder, results.label)
    if everything:
        # Keep the four substantive linked-document types in their canonical
        # folders even when every other filing is grouped by BSE category. The
        # library's cover-letter detector is deliberately scoped by these folders.
        for spec in _LINKED_DOCUMENT_SPECS:
            if spec.matches(cat, sub):
                return (spec.folder, spec.label)
        return (slug(cat), cat or "Other")
    for spec in specs:
        if spec.matches(cat, sub):
            return (spec.folder, spec.label)
    return None


_WINDOW_DAYS = 365  # Longer requests can silently return no BSE announcements.


class ListingCancelled(Exception):
    """The user pressed Stop while filings were still being listed."""


def _check_cancel(should_cancel) -> None:
    if should_cancel is not None and should_cancel():
        raise ListingCancelled()


def list_filings(scrip_code: str, specs: list[CategorySpec], years: int, client: BSEClient,
                 *, everything: bool = False, should_cancel=None) -> list[Filing]:
    """Fetch the selected history in BSE-safe windows, newest first.

    Inclusive windows share their boundary day so no date is skipped. BSE news
    IDs deduplicate that overlap and preserve existing-library refresh identity.
    A failed window propagates its error rather than returning incomplete history.
    """
    end = date.today()
    floor = end - timedelta(days=365 * years)
    filings: dict[str, Filing] = {}
    while end > floor:
        start = max(floor, end - timedelta(days=_WINDOW_DAYS))
        for filing in _list_window(scrip_code, specs, start, end, client,
                                   everything=everything, should_cancel=should_cancel):
            filings.setdefault(filing.news_id, filing)
        end = start
    return sorted(filings.values(), key=lambda f: f.date, reverse=True)


def _list_window(scrip_code: str, specs: list[CategorySpec], start: date, end: date,
                 client: BSEClient, *, everything: bool, should_cancel=None) -> list[Filing]:
    base = {"strCat": "-1", "subcategory": "-1", "strSearch": "P", "strType": "C",
            "strScrip": str(scrip_code),
            "strPrevDate": start.strftime("%Y%m%d"), "strToDate": end.strftime("%Y%m%d")}
    out: list[Filing] = []
    from_outcome: set[str] = set()
    scanned = 0
    total = None
    for pageno in range(1, _MAX_PAGES + 1):
        _check_cancel(should_cancel)          # Stop works between pages, not only between downloads
        payload = client.get_json(ANN_URL, {**base, "pageno": str(pageno)}, require_table=True)
        rows = payload["Table"] or []
        reported = _reported_total(payload)
        if reported is not None:
            total = reported
        if not rows:
            break
        scanned += len(rows)
        for row in rows:
            hit = _classify(row, specs, everything)
            if hit is not None and _results_outcome(row):
                from_outcome.add(str(row.get("NEWSID") or row.get("ATTACHMENTNAME")))
            if hit is None:
                continue
            att = (row.get("ATTACHMENTNAME") or "").strip()
            if not att:
                continue
            folder, category = hit
            out.append(Filing(
                news_id=str(row.get("NEWSID") or att),
                date=_announcement_date(row),
                headline=(row.get("HEADLINE") or row.get("NEWSSUB") or "").strip(),
                attachment=att, folder=folder, category=category,
            ))
        if total is not None:
            if scanned >= total:
                break
        elif len(rows) < 10:
            break
    else:
        if total is None:            # every page full and no count to check against: never call it complete
            raise BSEUnavailableError(f"BSE listing at {ANN_URL} ran past {_MAX_PAGES} pages",
                                      endpoint=ANN_URL, page=_MAX_PAGES)
    if total is not None and scanned < total:
        raise BSEUnavailableError(f"incomplete BSE listing at {ANN_URL} page {pageno}: "
                                  f"received {scanned} of {total} rows", endpoint=ANN_URL, page=pageno)
    # a board outcome is kept as results only when no Financial Results filing came the same day
    filed = {f.date for f in out if f.folder == "quarterly" and f.news_id not in from_outcome}
    return [f for f in out if not (f.news_id in from_outcome and f.date in filed)]


def _reported_total(payload: dict) -> int | None:
    try:
        total = int(payload["Table1"][0]["ROWCNT"])
    except (KeyError, IndexError, TypeError, ValueError):
        return None
    return total if total >= 0 else None


def _announcement_date(row: dict) -> str:
    for key in ("DissemDT", "NEWS_DT", "DT_TM"):
        value = row.get(key)
        if isinstance(value, str):
            try:
                return date.fromisoformat(value[:10]).isoformat()
            except ValueError:
                continue
    return ""


def list_annual_reports(scrip_code: str, client: BSEClient, *, years: int | None = None) -> list[Filing]:
    """Every annual report BSE has archived for a scrip, newest financial year first.

    Unlike the announcements feed this hands back a FULL pdf URL, in one of three
    shapes depending on the era the report was filed in — so the URL is carried
    through as the attachment and `download_filing` fetches it directly.

    `years` caps how far back to read; omit it to take the whole archive.
    """
    rows = client.get_json(AR_URL, {"scripcode": str(scrip_code)}, require_table=True)["Table"] or []
    latest = max((_ar_year(r) for r in rows), default=0)
    cutoff = latest - years + 1 if years else None

    out: list[Filing] = []
    for row in rows:
        url = (row.get("PDFDownload") or "").strip()
        year = _ar_year(row)
        if not url or not year:
            continue
        if cutoff is not None and year < cutoff:
            continue
        out.append(Filing(
            news_id=f"AR-{scrip_code}-{year}",
            date=_ar_date(row, year),
            headline=f"Annual Report {year}",
            attachment=url, folder="annual-reports", category="Annual Reports",
        ))
    out.sort(key=lambda f: f.date, reverse=True)
    return out


def list_all_filings(scrip_code: str, specs: list[CategorySpec], years: int,
                     client: BSEClient, *, everything: bool = False, should_cancel=None) -> list[Filing]:
    """Both BSE filing sources as one listing, the overlap counted once.

    Announcements only carry annual reports from 2015 (LODR Reg. 34(1)); the
    archive carries them from 1997. Where a report is in both, the ANNOUNCEMENT
    entry wins — `already_have` keys on news_id, so preferring the archive's id
    would make every existing library re-download reports it already holds.

    The archive is only read when annual reports are actually wanted, and an
    archive outage degrades to announcements-only rather than failing the pull.
    """
    filings = list_filings(scrip_code, specs, years, client, everything=everything,
                           should_cancel=should_cancel)
    if not (everything or any(s.key == "annual_report" for s in specs)):
        return filings

    have_attachments = {_attachment_id(f.attachment) for f in filings}
    # BSE serves the same annual report from its two systems under DIFFERENT
    # attachment GUIDs for some years (seen on Escorts FY2020-FY2023), so the
    # attachment alone is not enough. The filing date is identical to the day in
    # every observed overlap, and is the stable identity.
    have_dates = {f.date for f in filings if f.folder == "annual-reports"}
    _check_cancel(should_cancel)
    try:
        archived = list_annual_reports(scrip_code, client, years=years)
    except FilingForgeError:
        return filings                      # archive down → keep what we have
    twins: dict[str, str] = {}           # announcement key -> the archive id for the same report
    for f in archived:
        if _attachment_id(f.attachment) in have_attachments:
            twins[_attachment_id(f.attachment)] = f.news_id
        elif f.date in have_dates:
            twins[f.date] = f.news_id
        else:
            filings.append(f)
    # A library first filled from the archive saved these reports under the archive id;
    # carrying it as an alias stops a refresh downloading the same report again.
    return [replace(f, aliases=(twin,)) if f.folder == "annual-reports" and not f.news_id.startswith("AR-")
            and (twin := twins.get(_attachment_id(f.attachment)) or twins.get(f.date)) else f
            for f in filings]


def _attachment_id(attachment: str) -> str:
    """Last path segment, lowercased — the one thing both sources share for the
    same document (a bare filename in announcements, the tail of a full URL in
    the archive)."""
    return attachment.rsplit("/", 1)[-1].strip().lower()


def _ar_year(row: dict) -> int:
    try:
        return int(str(row.get("Year") or "").strip())
    except ValueError:
        return 0


def _ar_date(row: dict, year: int) -> str:
    """BSE leaves Fld_AuthoriseDate null on the oldest reports. The date only drives
    ordering and the filename prefix — the year itself is in the headline — so the
    Indian financial-year end is a safe stand-in when the real one is missing."""
    authorised = (row.get("Fld_AuthoriseDate") or "").strip()
    return authorised[:10] if len(authorised) >= 10 else f"{year}-03-31"


def download_filing(filing: Filing, client: BSEClient) -> bytes:
    """Return validated PDF bytes. Verifies the %PDF magic.

    Announcement attachments are bare filenames and are tried against AttachHis
    then AttachLive; annual-report attachments already carry their own absolute
    URL and are fetched as-is. Raises DownloadError (friendly) if no real PDF.
    """
    if filing.attachment.startswith(("http://", "https://")):
        content = client.get_bytes(filing.attachment)
        if content[:5] == b"%PDF-":
            return content
        raise DownloadError(filing.headline or filing.attachment)
    unavailable = None
    for base in _PDF_BASES:
        try:
            content = client.get_bytes(base + filing.attachment)
        except BSEUnavailableError as error:
            unavailable = error
            continue
        if content[:5] == b"%PDF-":
            return content
    if unavailable is not None:
        raise unavailable
    raise DownloadError(filing.headline or filing.attachment)


def filing_attachment_url(filing: Filing) -> str:
    """Canonical URL for provenance and for opening the original BSE notice."""
    if filing.attachment.startswith(("http://", "https://")):
        return filing.attachment
    return _PDF_BASES[0] + filing.attachment
