"""A second source beside BSE: the company's own investor pages.

Given the company's website, find its investor pages (only on its own domain), list the
PDFs there (annual reports, results, presentations, transcripts, ratings, mergers,
management changes) and save them into the same library, with the same clean `.md`.

Rules, built in:
- Honest: a plain FilingForge User-Agent, robots.txt obeyed, one request at a time, at
  normal speed. A busy answer (429/503) is retried after the wait the site asks for (capped).
- A refusal (401/403, a CAPTCHA or bot-check page, or still busy after retries) ends that
  site for this run.
  Nothing is retried another way and no CAPTCHA is ever solved.
- Only the company's own domain and the file hosts it uses are fetched. Exchange-hosted
  files (BSE, NSE, MSEI) are written down as links and never fetched here: the BSE
  source already brings those in.
- HTTPS and public addresses only (the same checks as issuer links), size-capped.
- A file already in the library (same bytes) is not saved twice.
- A filing date is used only when the title states a full day; otherwise it is "undated".
"""
from __future__ import annotations

import hashlib
import html
import json
import re
import time
import urllib.parse as up
import urllib.robotparser
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

import httpx

from .converter import pdf_to_markdown
from .models import Filing
from .organiser import _atomic_write_text, already_have, record_seen, save_filing, save_markdown
from .progress import ProgressCallback, ProgressEvent, emit

MAX_PAGES, MAX_FILES = 40, 400
BUSY_RETRIES, MAX_RETRY_AFTER = 2, 30.0   # a 429/503 is retried twice, waiting as asked (capped)
USER_AGENT = "FilingForge (open-source filing library; +https://github.com/nandanpugalia/FilingForge)"
LEDGER = ".filingforge_website.json"   # hidden per-company record of links already read

EXCHANGES = ("bseindia.com", "nseindia.com", "msei.in")
FILE_HOSTS = ("amazonaws.com", "cloudfront.net", "azureedge.net", "blob.core.windows.net", "wp.com",
              "digitaloceanspaces.com")
FOLLOW = re.compile(r"investor|annual|financial|result|presentation|transcript|earning|rating|merger|"
                    r"amalgamation|announcement|disclosure|shareholder", re.I)
SKIP_PAGE = re.compile(r"subsidiar|annual[-_ ]?return|buy[-_ ]?back|faq|grievance|career|product", re.I)
REFUSAL = re.compile(r"captcha|cf-chl|challenge-platform|attention required|access denied|request blocked|"
                     r"are you a robot|unusual traffic|bot detection|enable cookies to continue", re.I)
REFUSAL_STATUS = (401, 403, 429, 503)
KINDS = [("", r"mgt[-_ ]?7|annual[-_ ]?return|policy|code[-_ ]of|subsidiar|iepf|unclaimed"),
         ("transcript", r"transcript"),
         ("presentation", r"presentation|investor[-_ ]*day"),
         ("results", r"result|financial[-_ ]*statement|press[-_ ]*release"),
         ("annual report", r"annual[-_ ]*report|integrated[-_ ]*report|(?<![a-z])AR[-_ ]?(?:FY)?20\d\d"),
         ("rating", r"credit[-_ ]*rating|rating[-_ ]*(?:rationale|intimation|letter)"),
         ("merger", r"amalgamation|merger|demerger|scheme[-_ ]of[-_ ]arrangement"),
         ("management change", r"resignation|appointment|cessation")]
# The four main kinds land in the same folders as their BSE copies; the rest get their own.
FOLDERS = {"annual report": "annual-reports", "results": "quarterly", "presentation": "investor-ppts",
           "transcript": "concalls", "rating": "credit-ratings", "merger": "mergers",
           "management change": "management-changes"}
LABELS = {"annual report": "Annual Reports", "results": "Financial Results",
          "presentation": "Investor Presentations", "transcript": "Concall Transcripts",
          "rating": "Credit Ratings", "merger": "Mergers & Schemes", "management change": "Management Changes"}
MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()


@dataclass
class Page:
    outcome: str          # ok | refused | error
    body: bytes = b""
    reason: str = ""


Get = Callable[[str, str], Page]     # (url, "html" | "pdf") -> Page


def kind(text: str) -> str:
    for name, rx in KINDS:
        if re.search(rx, text, re.I):
            return name
    return ""


def public_date(text: str) -> str:
    """A full day stated in the title, or nothing. Never guessed from a month, a year or today."""
    t = text.lower()
    found = []
    if m := re.search(r"(?<!\d)(20\d\d)(0[1-9]|1[0-2])([0-2]\d|3[01])(?!\d)", t):
        found = [(m[1], m[2], m[3])]
    elif m := re.search(r"(?<!\d)([0-3]?\d)[-_./](0?[1-9]|1[0-2])[-_./](20\d\d)(?!\d)", t):
        found = [(m[3], m[2], m[1])]
    elif m := re.search(rf"({'|'.join(MONTHS)})[a-z]*[-_ .]+([0-3]?\d)(?:\s?(?:st|nd|rd|th))?[-_ .,]+(20\d\d)", t):
        found = [(m[3], MONTHS.index(m[1]) + 1, m[2])]
    elif m := re.search(rf"(?<!\d)([0-3]?\d)(?:\s?(?:st|nd|rd|th))?[-_ .]+({'|'.join(MONTHS)})[a-z]*[-_ .,]+(20\d\d)", t):
        found = [(m[3], MONTHS.index(m[2]) + 1, m[1])]
    for y, mo, d in found:
        try:
            return datetime(int(y), int(mo), int(d)).date().isoformat()
        except ValueError:
            pass
    return ""


def too_old(text: str, oldest_year: int) -> bool:
    """True only when every year the name mentions is before `oldest_year`."""
    years = [int(y) for y in re.findall(r"(?<!\d)((?:19|20)\d\d)(?!\d)", text)]
    years += [2000 + int(y) for y in re.findall(r"fy[-_ ]?'?(\d\d)(?!\d)", text, re.I)]
    years += [int(a[:2] + b) for a, b in re.findall(r"(?<!\d)(20\d\d)[-_](\d\d)(?!\d)", text)]
    return bool(years) and max(years) < oldest_year


def domain(host: str) -> str:
    parts = host.lower().split(":")[0].split(".")
    n = 3 if len(parts) > 2 and parts[-2] in ("co", "com", "net", "org") and len(parts[-1]) == 2 else 2
    return ".".join(parts[-n:])


def exchange(host: str) -> bool:
    host = host.lower().split(":")[0]
    return any(host == x or host.endswith("." + x) for x in EXCHANGES)


def normalise_website(website: str) -> str:
    """'acme.com' / 'http://acme.com' -> 'https://acme.com/'. Raises ValueError if it isn't a site."""
    w = (website or "").strip()
    if not w:
        raise ValueError("empty website")
    if "//" not in w:
        w = "https://" + w
    u = up.urlsplit(w)
    if u.scheme not in ("http", "https") or not u.hostname or "." not in u.hostname:
        raise ValueError(f"not a website: {website!r}")
    if exchange(u.hostname):
        raise ValueError("an exchange website, not the company's own")
    return up.urlunsplit(("https", u.netloc.lower(), u.path or "/", u.query, ""))


def links(body: str, base: str):
    for href, text in re.findall(r'<a\b[^>]*?href\s*=\s*["\']([^"\'#]+)["\'][^>]*>(.*?)</a>', body, re.S | re.I):
        yield up.urljoin(base, html.unescape(href.strip())).replace(" ", "%20"), " ".join(
            re.sub(r"<[^>]+>", " ", html.unescape(text)).split())


class PoliteFetcher:
    """One site, one request at a time, robots.txt obeyed, refusals reported, never disguised."""

    def __init__(self, start: str, *, client: Optional[httpx.Client] = None,
                 sleep: Callable[[float], None] = time.sleep):
        from .linked_documents.safety import fetch_public_document
        self._fetch_public_document = fetch_public_document
        self._client = client or httpx.Client(timeout=httpx.Timeout(30.0, connect=10.0))
        self._own_client = client is None
        self._own = domain(up.urlsplit(start).hostname or "")
        self._sleep = sleep
        self._robots: Optional[urllib.robotparser.RobotFileParser] = None
        self._start = start

    def _allowed_host(self, host: str) -> bool:
        return not exchange(host) and (domain(host) == self._own or host.endswith(FILE_HOSTS))

    def _raw(self, url: str, expected: str, scan: bool = True) -> Page:
        for attempt in range(BUSY_RETRIES + 1):
            try:
                doc = self._fetch_public_document(self._client, url, expected=expected,
                                                  allow_host=self._allowed_host, user_agent=USER_AGENT)
                break
            except httpx.HTTPStatusError as e:
                code = e.response.status_code
                if code in (429, 503) and attempt < BUSY_RETRIES:
                    asked = str(e.response.headers.get("Retry-After") or "").strip()
                    self._sleep(min(float(asked), MAX_RETRY_AFTER) if asked.isdigit() else 2.0 * (attempt + 1))
                    continue
                return Page("refused" if code in REFUSAL_STATUS else "error", reason=f"HTTP {code}")
            except (httpx.HTTPError, ValueError, OSError) as e:
                return Page("error", reason=type(e).__name__)
        if scan and expected == "html" and REFUSAL.search(doc.body[:20000].decode("utf-8", "replace")):
            return Page("refused", reason="bot check page")
        return Page("ok", doc.body)

    def _robots_ok(self, url: str) -> bool:
        if self._robots is None:
            self._robots = urllib.robotparser.RobotFileParser()
            # robots.txt is not scanned for bot-check words: it often names "/captcha" paths itself
            r = self._raw(up.urljoin(self._start, "/robots.txt"), "html", scan=False)
            self._robots.parse(r.body.decode("utf-8", "replace").splitlines() if r.outcome == "ok" else [])
            if r.outcome == "refused":          # robots.txt itself refused: read nothing from this site
                self._robots.disallow_all = True
        return self._robots.can_fetch("FilingForge", url)

    def __call__(self, url: str, expected: str) -> Page:
        if not self._robots_ok(url):
            return Page("refused", reason="robots.txt asks automated readers not to")
        return self._raw(url, expected)

    def close(self) -> None:
        if self._own_client:
            self._client.close()


def _ledger(company: Path) -> dict:
    try:
        data = json.loads((company / LEDGER).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) and isinstance(data.get("links"), dict) else {"links": {}}
    except (OSError, ValueError):
        return {"links": {}}


def _held_hashes(company: Path) -> set[str]:
    """sha256 of every PDF already in this company's library (the BSE copies included)."""
    out = set()
    for pdf in company.rglob("*.pdf"):
        h = hashlib.sha256()
        try:
            with pdf.open("rb") as f:
                for chunk in iter(lambda: f.read(1 << 20), b""):
                    h.update(chunk)
        except OSError:
            continue
        out.add(h.hexdigest())
    return out


@dataclass
class WebsiteResult:
    status: str                 # done | refused | unreachable | cancelled
    saved: list[str]
    skipped: int = 0
    failed: int = 0
    reason: str = ""


def collect_investor_pages(company: Path, website: str, *, get: Optional[Get] = None,
                           on_progress: ProgressCallback = None,
                           should_cancel: Optional[Callable[[], bool]] = None,
                           oldest_year: int = 2011) -> WebsiteResult:
    """Read the company's own investor pages and save their PDFs into `company`.

    `get(url, expected)` is the network seam (tests inject one); by default a PoliteFetcher.
    Every link read (or deliberately not read, with the reason) goes in a hidden ledger, so
    a refresh fetches nothing twice.
    """
    company = Path(company)
    start = normalise_website(website)
    own = domain(up.urlsplit(start).hostname or "")
    fetcher = None
    if get is None:
        get = fetcher = PoliteFetcher(start)
    ledger = _ledger(company)
    seen_links: dict = ledger["links"]
    held: Optional[set[str]] = None
    res = WebsiteResult("done", [])

    def note(url: str, why: str) -> None:
        seen_links.setdefault(url, why)

    def cancelled() -> bool:
        if should_cancel is not None and should_cancel():
            res.status = "cancelled"
            return True
        return False

    try:
        emit(on_progress, ProgressEvent("website", 0, 1, f"Reading {own} for investor pages…"))
        queue, visited, files = [start], set(), {}
        while queue and len(visited) < MAX_PAGES:
            if cancelled():
                return res
            page = queue.pop(0)
            if page in visited:
                continue
            visited.add(page)
            r = get(page, "html")
            if r.outcome == "refused":
                res.status, res.reason = "refused", r.reason
                return res
            if r.outcome != "ok":
                if page == start:
                    res.status, res.reason = "unreachable", r.reason
                    return res
                continue
            for link, text in links(r.body.decode("utf-8", "replace"), page):
                u = up.urlsplit(link)
                if u.scheme not in ("http", "https") or not u.hostname:
                    continue
                host = u.hostname.lower()
                if u.scheme == "http":      # same address over HTTPS; a site without it is skipped
                    link = up.urlunsplit(("https",) + tuple(u)[1:])
                name = up.unquote(u.path.rsplit("/", 1)[-1])
                if u.path.lower().endswith(".pdf"):
                    label = kind(name + " " + text) or kind(up.unquote(page))
                    if not label or too_old(name + " " + text, oldest_year):
                        continue
                    if exchange(host):
                        note(link, "exchange file: link only")
                    elif domain(host) != own and not host.endswith(FILE_HOSTS):
                        note(link, "another website")
                    else:
                        files.setdefault(link, (name, text, label))
                elif (domain(host) == own and FOLLOW.search(u.path + " " + text)
                      and not SKIP_PAGE.search(u.path + " " + text)):
                    queue.append(link)

        # Over the cap: not written down, so the next refresh carries on where this one stopped.
        todo = [x for x in files if x not in seen_links][:MAX_FILES]
        for i, link in enumerate(todo, 1):
            if cancelled():
                return res
            name, text, label = files[link]
            title = text or name
            emit(on_progress, ProgressEvent("website", i, len(todo), f"From {own}: {title[:80]}"))
            r = get(link, "pdf")
            if r.outcome == "refused":
                res.status, res.reason = "refused", r.reason
                return res
            if r.outcome != "ok":           # not written down: a later refresh tries it again
                res.failed += 1
                continue
            if r.body[:5] != b"%PDF-":
                note(link, "not a PDF")
                res.failed += 1
                continue
            sha = hashlib.sha256(r.body).hexdigest()
            if held is None:
                held = _held_hashes(company)
            filing = Filing(news_id=f"web-{sha[:20]}", date=public_date(name + " " + text), headline=title,
                            attachment=link, folder=FOLDERS[label], category=f"{LABELS[label]} (company website)")
            if sha in held or already_have(company, filing):
                note(link, "same file already in the library")
                res.skipped += 1
                continue
            try:
                pdf_path = save_filing(company, filing, r.body)
                save_markdown(pdf_path, pdf_to_markdown(pdf_path, filing))
            except OSError:
                res.failed += 1
                continue
            record_seen(company, filing)
            held.add(sha)
            note(link, "saved")
            res.saved.append(filing.news_id)
        return res
    finally:
        ledger["website"] = start
        company.mkdir(parents=True, exist_ok=True)
        _atomic_write_text(company / LEDGER, json.dumps(ledger, indent=1, sort_keys=True))
        if fetcher is not None:
            fetcher.close()
