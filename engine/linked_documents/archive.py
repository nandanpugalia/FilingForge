"""The Web Archive's copies of a filed link that has died (Internet Archive, Wayback Machine).

A PDF link is read from the copy nearest the filing date. A page is read from copies taken on or
after the filing date, never before: a copy from before the filing cannot list the document.
"""
from __future__ import annotations

import json
from datetime import date, timedelta
from urllib.parse import quote

from .models import HttpDocument

ARCHIVE = "https://web.archive.org"
CAPTURE_WINDOW_DAYS = 180
MAX_CAPTURES = 5


def archived_url(url: str, when: date | str) -> str:
    """The archived bytes as first captured (`id_`: links and content left as the site served)."""
    stamp = when if isinstance(when, str) else when.strftime("%Y%m%d")
    return f"{ARCHIVE}/web/{stamp}id_/{url}"


def capture_list_url(url: str, filed: date) -> str:
    end = filed + timedelta(days=CAPTURE_WINDOW_DAYS)
    return (
        f"{ARCHIVE}/cdx/search/cdx?url={quote(url, safe='')}&from={filed:%Y%m%d}&to={end:%Y%m%d}"
        f"&filter=statuscode:200&fl=timestamp&output=json&limit={MAX_CAPTURES}"
    )


def capture_stamps(listing: HttpDocument) -> list[str]:
    rows = json.loads(listing.body or b"[]")
    return [str(row[0]) for row in rows[1:] if row and str(row[0]).isdigit()]
