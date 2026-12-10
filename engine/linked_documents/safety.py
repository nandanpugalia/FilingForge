from __future__ import annotations

import ipaddress
import socket
from collections.abc import Callable, Iterable
from typing import Literal
from urllib.parse import urljoin, urlsplit

import httpx

from .models import HttpDocument

HTML_MAX_BYTES = 3 * 1024 * 1024
PDF_MAX_BYTES = 100 * 1024 * 1024
_REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
_USER_AGENT = "FilingForge/0.1 linked-document"


class UnsafeUrl(ValueError):
    pass


class HostUnresolved(UnsafeUrl):
    """The host is gone from DNS: a dead link, not a dangerous one (the archive may hold it)."""


class ResponseTooLarge(ValueError):
    pass


class TooManyRedirects(ValueError):
    pass


def resolve_host(host: str) -> tuple[str, ...]:
    addresses = {item[4][0] for item in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)}
    return tuple(sorted(addresses))


def validate_public_https_url(
    url: str,
    *,
    resolve: Callable[[str], Iterable[str]] = resolve_host,
) -> str:
    try:
        parsed = urlsplit(url)
        host = parsed.hostname
        port = parsed.port
    except ValueError as exc:
        raise UnsafeUrl("malformed URL") from exc

    if parsed.scheme.lower() != "https":
        raise UnsafeUrl("only HTTPS is allowed")
    if parsed.username is not None or parsed.password is not None:
        raise UnsafeUrl("credentials are not allowed in URLs")
    if not host:
        raise UnsafeUrl("hostname is required")
    if port not in (None, 443):
        raise UnsafeUrl("only the standard HTTPS port is allowed")

    normalized_host = host.lower().rstrip(".")
    if normalized_host == "localhost" or normalized_host.endswith((".localhost", ".local")):
        raise UnsafeUrl("local hostnames are not allowed")

    try:
        literal = ipaddress.ip_address(normalized_host)
    except ValueError:
        try:
            addresses = tuple(resolve(normalized_host))
        except OSError as exc:
            raise HostUnresolved("hostname could not be resolved") from exc
        if not addresses:
            raise HostUnresolved("hostname did not resolve")
    else:
        addresses = (str(literal),)

    for address in addresses:
        try:
            parsed_address = ipaddress.ip_address(address)
        except ValueError as exc:
            raise UnsafeUrl("resolver returned an invalid address") from exc
        if not _is_public(parsed_address):
            raise UnsafeUrl("hostname resolves to a non-public address")
    return url


def _is_public(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return (
        address.is_global
        and not address.is_multicast
        and not address.is_reserved
        and not address.is_unspecified
    )


def _check_peer(client: httpx.Client, response: httpx.Response) -> None:
    """Refuse if the socket we actually connected to is not public (DNS can change between
    the pre-check and the connect). Skipped when the transport does not report a peer."""
    # shortcut: uses httpx's private _transport_for_url; through a proxy the peer is the
    # proxy itself, so only the pre-check applies there. Revisit if httpx renames it.
    transport_for_url = getattr(client, "_transport_for_url", None)
    if transport_for_url is not None and transport_for_url(response.request.url) is not client._transport:
        return
    try:
        peer = response.extensions["network_stream"].get_extra_info("server_addr")
    except Exception:
        return
    if not peer:
        return
    try:
        address = ipaddress.ip_address(peer[0])
    except ValueError as exc:
        raise UnsafeUrl("connected to an invalid address") from exc
    if not _is_public(address):
        raise UnsafeUrl("connected to a non-public address")


def fetch_public_document(
    client: httpx.Client,
    url: str,
    *,
    expected: Literal["html", "pdf", "json"],
    max_redirects: int = 3,
    resolve: Callable[[str], Iterable[str]] = resolve_host,
    allow_host: Callable[[str], bool] | None = None,
    user_agent: str = _USER_AGENT,
) -> HttpDocument:
    current = url
    maximum = PDF_MAX_BYTES if expected == "pdf" else HTML_MAX_BYTES

    for redirect_count in range(max_redirects + 1):
        validate_public_https_url(current, resolve=resolve)
        if allow_host is not None and not allow_host((urlsplit(current).hostname or "").lower()):
            raise UnsafeUrl("host not allowed")
        request = client.build_request("GET", current, headers={"User-Agent": user_agent})
        response = client.send(request, stream=True)
        try:
            _check_peer(client, response)
            if response.status_code in _REDIRECT_STATUSES:
                location = response.headers.get("Location")
                if not location:
                    response.raise_for_status()
                if redirect_count == max_redirects:
                    raise TooManyRedirects(f"more than {max_redirects} redirects")
                current = urljoin(current, location)
                continue

            response.raise_for_status()
            declared = response.headers.get("Content-Length")
            if declared is not None and int(declared) > maximum:
                raise ResponseTooLarge(f"response exceeds {maximum} bytes")

            body = bytearray()
            for chunk in response.iter_bytes(chunk_size=64 * 1024):
                body.extend(chunk)
                if len(body) > maximum:
                    raise ResponseTooLarge(f"response exceeds {maximum} bytes")
            return HttpDocument(
                url=str(response.url),
                content_type=response.headers.get("Content-Type", "").split(";", 1)[0].lower(),
                body=bytes(body),
            )
        finally:
            response.close()

    raise TooManyRedirects(f"more than {max_redirects} redirects")
