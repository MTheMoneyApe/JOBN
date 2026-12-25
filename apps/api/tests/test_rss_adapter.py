import httpx
import pytest

from jobn_api.feed_safety import FeedSafetyError, validate_public_feed_url
from jobn_api.job_adapters import (
    AdapterError,
    RssAtomAdapter,
    parse_feed_xml,
    sanitize_html,
)

RSS_FEED = b"""<?xml version="1.0"?>
<rss version="2.0">
  <channel>
    <title>Acme Careers</title>
    <item>
      <title>Backend Engineer</title>
      <link>https://jobs.example.com/backend</link>
      <guid>rss-1</guid>
      <description>&lt;p&gt;Build APIs&lt;/p&gt;&lt;script&gt;steal()&lt;/script&gt;</description>
      <category>Engineering</category>
    </item>
    <item>
      <title>Backend Engineer</title>
      <link>https://jobs.example.com/backend</link>
      <guid>rss-1-dup</guid>
      <description>Duplicate listing</description>
    </item>
  </channel>
</rss>
"""

ATOM_FEED = b"""<?xml version="1.0"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>Atom Board</title>
  <entry>
    <title>Platform Engineer</title>
    <id>atom-1</id>
    <link rel="alternate" href="https://jobs.example.com/platform"/>
    <summary type="html">&lt;p&gt;Remote role&lt;/p&gt;&lt;img src=x onerror=alert(1)&gt;</summary>
  </entry>
</feed>
"""

XXE_FEED = b"""<?xml version="1.0"?>
<!DOCTYPE rss [
  <!ENTITY xxe SYSTEM "file:///etc/passwd">
]>
<rss version="2.0"><channel><title>&xxe;</title></channel></rss>
"""


def public_resolver(hostname: str) -> list[str]:
    assert hostname == "feeds.example.com"
    return ["1.1.1.1"]


def test_ssrf_rejects_loopback_private_link_local_and_metadata_hosts():
    blocked = [
        "http://127.0.0.1/feed.xml",
        "http://localhost/feed.xml",
        "https://192.168.1.20/rss",
        "http://10.0.0.8/atom",
        "http://169.254.169.254/latest/meta-data",
        "http://[::1]/feed.xml",
        "http://metadata.google.internal/computeMetadata/v1/",
        "file:///etc/passwd",
        "https://user:pass@feeds.example.com/jobs.xml",
    ]
    for url in blocked:
        with pytest.raises(FeedSafetyError):
            validate_public_feed_url(url, resolver=lambda _host: ["1.1.1.1"])


def test_ssrf_rejects_hostname_that_resolves_to_private_ip():
    with pytest.raises(FeedSafetyError, match="non-public"):
        validate_public_feed_url(
            "https://feeds.example.com/jobs.xml",
            resolver=lambda _host: ["10.1.2.3"],
        )


def test_public_feed_url_is_accepted_when_resolution_is_global():
    assert (
        validate_public_feed_url(
            "https://feeds.example.com/jobs.xml", resolver=public_resolver
        )
        == "https://feeds.example.com/jobs.xml"
    )


def test_rss_and_atom_parsing_sanitizes_untrusted_html_and_deduplicates():
    rss_jobs = parse_feed_xml(RSS_FEED, source_type="rss", label="Acme")
    assert len(rss_jobs) == 1
    assert rss_jobs[0].title == "Backend Engineer"
    assert rss_jobs[0].description == "Build APIs"
    assert "<script>" not in (rss_jobs[0].description or "")
    assert rss_jobs[0].provenance_state == "rss_feed_sanitized"
    atom_jobs = parse_feed_xml(ATOM_FEED, source_type="atom", label="Atom")
    assert atom_jobs[0].title == "Platform Engineer"
    assert atom_jobs[0].description == "Remote role"
    assert "onerror" not in (atom_jobs[0].description or "")
    assert atom_jobs[0].public_job_url == "https://jobs.example.com/platform"
    assert atom_jobs[0].provenance_state == "atom_feed_sanitized"


def test_malformed_xml_and_xxe_payloads_are_rejected():
    with pytest.raises(AdapterError, match="malformed"):
        parse_feed_xml(b"<rss><channel><item></rss>", source_type="rss", label="X")
    with pytest.raises(AdapterError, match="DTD or entity"):
        parse_feed_xml(XXE_FEED, source_type="rss", label="X")
    with pytest.raises(AdapterError, match="forbidden"):
        parse_feed_xml(
            b'<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY x "y">]><rss></rss>',
            source_type="rss",
            label="X",
        )


def test_sanitize_html_strips_event_handlers_from_feed_text():
    assert sanitize_html('<img src=x onerror=alert(1)><b>Safe</b>') == "Safe"


@pytest.mark.asyncio
async def test_rss_adapter_fetches_public_feed_and_rejects_private_redirect():
    def handler(request: httpx.Request):
        if str(request.url) == "https://feeds.example.com/jobs.xml":
            return httpx.Response(200, content=RSS_FEED, headers={"content-type": "application/rss+xml"})
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        jobs = await RssAtomAdapter(
            "https://feeds.example.com/jobs.xml",
            "Acme",
            client,
            resolver=public_resolver,
        ).discover()
    assert len(jobs) == 1
    assert jobs[0].company == "Acme Careers"

    def redirect_handler(request: httpx.Request):
        if "feeds.example.com" in str(request.url):
            return httpx.Response(302, headers={"location": "http://127.0.0.1/secret.xml"})
        return httpx.Response(200, content=RSS_FEED)

    async with httpx.AsyncClient(transport=httpx.MockTransport(redirect_handler)) as client:
        with pytest.raises(AdapterError, match="non-public"):
            await RssAtomAdapter(
                "https://feeds.example.com/jobs.xml",
                "Acme",
                client,
                resolver=public_resolver,
            ).discover()


@pytest.mark.asyncio
async def test_rss_adapter_rejects_oversize_and_private_literal_urls():
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda _request: httpx.Response(
                200,
                content=b"x" * 100,
                headers={"content-length": str(3 * 1024 * 1024)},
            )
        )
    ) as client:
        with pytest.raises(AdapterError, match="size limit"):
            await RssAtomAdapter(
                "https://feeds.example.com/jobs.xml",
                "Acme",
                client,
                resolver=public_resolver,
            ).discover()

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _request: httpx.Response(200, content=RSS_FEED))
    ) as client:
        with pytest.raises(AdapterError, match="non-public"):
            await RssAtomAdapter("http://127.0.0.1/feed.xml", "Local", client).discover()
