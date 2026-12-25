"""SSRF-safe validation and fetching for public RSS/Atom job feeds."""

from __future__ import annotations

import ipaddress
import socket
from collections.abc import Callable
from urllib.parse import urljoin, urlsplit

import httpx

MAX_FEED_BYTES = 2 * 1024 * 1024
MAX_FEED_REDIRECTS = 3
FEED_TIMEOUT_SECONDS = 15.0

Resolver = Callable[[str], list[str]]

_BLOCKED_HOSTS = {
    "localhost",
    "localhost.localdomain",
    "metadata",
    "metadata.google.internal",
    "metadata.goog",
    "instance-data",
}


class FeedSafetyError(ValueError):
    """Raised when a feed URL is not a public HTTP(S) destination."""


def resolve_host(hostname: str) -> list[str]:
    try:
        results = socket.getaddrinfo(hostname, None, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise FeedSafetyError("feed host could not be resolved") from exc
    addresses: list[str] = []
    for item in results:
        address = item[4][0]
        if address not in addresses:
            addresses.append(address)
    if not addresses:
        raise FeedSafetyError("feed host could not be resolved")
    return addresses


def _is_blocked_ip(value: str) -> bool:
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return True
    if address.version == 6 and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    return not address.is_global


def _reject_blocked_hostname(hostname: str) -> None:
    host = hostname.strip(".").casefold()
    if not host:
        raise FeedSafetyError("feed URL must include a public host")
    if host in _BLOCKED_HOSTS or host.endswith((".localhost", ".local")):
        raise FeedSafetyError("feed URL host is not a public destination")
    if host.endswith((".internal", ".lan")):
        raise FeedSafetyError("feed URL host is not a public destination")


def validate_public_feed_url(url: str, *, resolver: Resolver | None = None) -> str:
    if not isinstance(url, str) or not url.strip():
        raise FeedSafetyError("feed URL is required")
    candidate = url.strip()
    parsed = urlsplit(candidate)
    if parsed.scheme not in {"http", "https"}:
        raise FeedSafetyError("feed URL must use HTTP or HTTPS")
    if parsed.username is not None or parsed.password is not None:
        raise FeedSafetyError("feed URL must not include credentials")
    hostname = parsed.hostname
    if not hostname:
        raise FeedSafetyError("feed URL must include a public host")
    _reject_blocked_hostname(hostname)
    try:
        literal = ipaddress.ip_address(hostname)
    except ValueError:
        literal = None
    if literal is not None:
        if _is_blocked_ip(str(literal)):
            raise FeedSafetyError("feed URL resolves to a non-public address")
        return candidate
    lookup = resolver or resolve_host
    addresses = lookup(hostname)
    if not addresses:
        raise FeedSafetyError("feed host could not be resolved")
    for address in addresses:
        if _is_blocked_ip(address):
            raise FeedSafetyError("feed URL resolves to a non-public address")
    return candidate


async def fetch_public_feed(
    client: httpx.AsyncClient,
    url: str,
    *,
    resolver: Resolver | None = None,
    max_bytes: int = MAX_FEED_BYTES,
    max_redirects: int = MAX_FEED_REDIRECTS,
) -> bytes:
    current = validate_public_feed_url(url, resolver=resolver)
    for _ in range(max_redirects + 1):
        try:
            response = await client.request(
                "GET",
                current,
                follow_redirects=False,
                timeout=FEED_TIMEOUT_SECONDS,
                headers={
                    "Accept": (
                        "application/rss+xml, application/atom+xml, "
                        "application/xml, text/xml;q=0.9, */*;q=0.1"
                    )
                },
            )
        except (httpx.TimeoutException, httpx.NetworkError) as exc:
            raise FeedSafetyError("feed is unavailable") from exc
        if response.status_code in {301, 302, 303, 307, 308}:
            location = response.headers.get("location")
            if not location:
                raise FeedSafetyError("feed redirect is missing a location")
            current = validate_public_feed_url(urljoin(current, location), resolver=resolver)
            continue
        if response.status_code >= 400:
            raise FeedSafetyError("feed returned an invalid response")
        declared = response.headers.get("content-length")
        if declared and declared.isdigit() and int(declared) > max_bytes:
            raise FeedSafetyError("feed response exceeds size limit")
        body = response.content
        if len(body) > max_bytes:
            raise FeedSafetyError("feed response exceeds size limit")
        return body
    raise FeedSafetyError("feed redirected too many times")
