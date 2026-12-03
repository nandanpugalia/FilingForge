from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import replace
from typing import Literal
from urllib.parse import parse_qs, urlsplit

import httpx
from pypdf.errors import PdfReadError

from .archive import archived_url, capture_list_url, capture_stamps
from .adapters import adapter_request, parse_adapter_candidates
from .candidates import parse_html_candidates, select_unique_candidate
from .evidence import external_https_links, extract_pdf_evidence, is_linked_cover_letter
from .models import DocumentContext, HttpDocument, Resolution
from .safety import HostUnresolved, UnsafeUrl, validate_public_https_url

Fetch = Callable[[str, Literal["html", "pdf", "json"]], HttpDocument]
Validate = Callable[[str], str]


def resolve_document(
    context: DocumentContext,
    original_pdf: bytes,
    *,
    fetch: Fetch,
    validate: Validate = validate_public_https_url,
) -> Resolution:
    try:
        original_evidence = extract_pdf_evidence(original_pdf)
    except (PdfReadError, ValueError, OSError) as exc:
        return Resolution(status="unresolved", reason=f"original PDF is unreadable: {type(exc).__name__}")

    if not is_linked_cover_letter(context, original_evidence):
        return Resolution(
            status="substantive",
            reason="original BSE attachment is substantive",
            source_url=context.source_url,
            pdf=original_pdf,
        )

    links = external_https_links(original_evidence)
    if len(links) != 1:
        return Resolution(status="unresolved", reason="cover letter does not contain one unique external link")
    landing_url = links[0]
    live, archive_may_help = _resolve_live(context, original_evidence.text, landing_url, fetch, validate)
    if live.status == "resolved" or not archive_may_help:
        return live
    return _resolve_from_archive(context, original_evidence.text, landing_url, fetch, validate) or live


def _resolve_live(
    context: DocumentContext, cover_text: str, landing_url: str, fetch: Fetch, validate: Validate
) -> tuple[Resolution, bool]:
    """The issuer's own site, and whether the Web Archive may still hold what it no longer serves.

    Never for a link that is unsafe (a private address): only a dead or unreadable one."""
    try:
        validate(landing_url)
    except UnsafeUrl as exc:
        return (Resolution(status="unresolved", reason=f"unsafe external link: {exc}"),
                isinstance(exc, HostUnresolved))

    if _looks_like_pdf(landing_url):
        return _pdf_with_archive_hint(context, landing_url, fetch)

    try:
        adapter = adapter_request(landing_url)
        if adapter is not None:
            request_url, expected = adapter
            validate(request_url)
            landing = fetch(request_url, expected)
            hostname = (urlsplit(landing_url).hostname or "").lower().rstrip(".")
            choices = parse_adapter_candidates(hostname, landing)
        else:
            landing = fetch(landing_url, "html")
            choices = parse_html_candidates(landing.body, landing.url)
    except UnsafeUrl as exc:
        return (Resolution(status="unresolved", reason=f"unsafe landing resource: {exc}", action_url=landing_url),
                isinstance(exc, HostUnresolved))
    except (httpx.HTTPError, json.JSONDecodeError, KeyError, ValueError) as exc:
        return (Resolution(status="unresolved", reason=f"landing resource could not be read: {type(exc).__name__}", action_url=landing_url),
                True)

    selected = select_unique_candidate(context, cover_text, choices)
    if selected is None:
        return (Resolution(status="unresolved", reason="could not select one unique replacement PDF",
                           action_url=landing_url),
                True)
    try:
        validate(selected.url)
    except UnsafeUrl as exc:
        return (Resolution(status="unresolved", reason=f"unsafe replacement link: {exc}", action_url=landing_url),
                isinstance(exc, HostUnresolved))
    return _pdf_with_archive_hint(context, selected.url, fetch)


def _pdf_with_archive_hint(context: DocumentContext, url: str, fetch: Fetch) -> tuple[Resolution, bool]:
    found = _fetch_and_validate_pdf(context, url, fetch)
    dead = found.reason.startswith(("replacement download failed", "replacement is not a PDF"))
    return found, found.status == "unresolved" and dead


def _resolve_from_archive(
    context: DocumentContext, cover_text: str, landing_url: str, fetch: Fetch, validate: Validate
) -> Resolution | None:
    """The filed link as the Web Archive kept it; None when it kept nothing usable."""
    if _looks_like_pdf(landing_url):
        return _archived_pdf(context, landing_url, fetch, validate)
    try:
        listing_url = capture_list_url(landing_url, context.filing_date)
        validate(listing_url)
        stamps = capture_stamps(fetch(listing_url, "json"))
    except (httpx.HTTPError, json.JSONDecodeError, KeyError, TypeError, ValueError):
        return None
    for stamp in stamps:
        try:
            page = fetch(archived_url(landing_url, stamp), "html")
        except (httpx.HTTPError, KeyError, ValueError):
            continue
        # the archived page's links are the issuer's own (`id_`), so they join to the issuer's URL
        selected = select_unique_candidate(context, cover_text, parse_html_candidates(page.body, landing_url))
        if selected is None:
            continue
        try:
            validate(selected.url)
        except HostUnresolved:
            pass
        except UnsafeUrl:
            return None
        else:
            live = _fetch_and_validate_pdf(context, selected.url, fetch)
            if live.status == "resolved":
                return replace(live, reason=f"resolved from the Web Archive copy of the issuer's page ({stamp[:8]})")
        found = _archived_pdf(context, selected.url, fetch, validate)
        if found is not None:
            return found
    return None


def _archived_pdf(context: DocumentContext, url: str, fetch: Fetch, validate: Validate) -> Resolution | None:
    copy = archived_url(url, context.filing_date)
    try:
        validate(copy)
    except UnsafeUrl:
        return None
    found = _fetch_and_validate_pdf(context, copy, fetch)
    if found.status != "resolved":
        return None
    return replace(found, reason="resolved from the Web Archive copy of the filed link")


def _fetch_and_validate_pdf(context: DocumentContext, url: str, fetch: Fetch) -> Resolution:
    try:
        document = fetch(url, "pdf")
    except (httpx.HTTPError, KeyError, ValueError) as exc:
        return Resolution(status="unresolved", reason=f"replacement download failed: {type(exc).__name__}", action_url=url)
    if not document.body.startswith(b"%PDF-"):
        return Resolution(status="unresolved", reason="replacement is not a PDF", action_url=url)
    try:
        replacement_evidence = extract_pdf_evidence(document.body)
    except (PdfReadError, ValueError, OSError) as exc:
        return Resolution(status="unresolved", reason=f"replacement PDF is unreadable: {type(exc).__name__}", action_url=url)
    if is_linked_cover_letter(context, replacement_evidence):
        return Resolution(status="unresolved", reason="replacement is another cover letter", action_url=url)
    return Resolution(
        status="resolved",
        reason="resolved substantive PDF from issuer website",
        source_url=document.url,
        pdf=document.body,
    )


def _looks_like_pdf(url: str) -> bool:
    parsed = urlsplit(url)
    if parsed.path.lower().endswith(".pdf"):
        return True
    return any(
        value.lower().endswith(".pdf")
        for values in parse_qs(parsed.query).values()
        for value in values
    )
