import json

import httpx
import pytest

from jobn_api.job_adapters import (
    AdapterError,
    AshbyAdapter,
    FirecrawlAdapter,
    GreenhouseAdapter,
    LeverAdapter,
    RateLimitedError,
    SuperteamAdapter,
    canonical_url,
    sanitize_html,
)


def test_html_sanitization_and_canonical_url():
    assert sanitize_html("<p>Hello</p><script>steal()</script><iframe>x</iframe>") == "Hello"
    assert canonical_url("HTTPS://Example.COM/jobs/1/#fragment") == "https://example.com/jobs/1"
    assert canonical_url("javascript:alert(1)") is None


@pytest.mark.asyncio
async def test_greenhouse_normalization_uses_only_public_fields():
    def handler(request: httpx.Request):
        assert request.url.params["content"] == "true"
        return httpx.Response(
            200,
            json={
                "jobs": [
                    {
                        "id": 123,
                        "title": "Engineer",
                        "content": "<p>Build safely</p><script>bad()</script>",
                        "location": {"name": "Remote"},
                        "departments": [{"name": "Product"}],
                        "absolute_url": "https://boards.example/jobs/123",
                        "updated_at": "2026-11-28T10:00:00Z",
                    }
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        jobs = await GreenhouseAdapter("example", "Example", client).discover()
    assert len(jobs) == 1
    assert jobs[0].description == "Build safely"
    assert jobs[0].workplace_type == "remote"
    assert jobs[0].provenance_state == "direct_ats_verified"


@pytest.mark.asyncio
async def test_lever_normalization_preserves_requirement_lists_as_bullets():
    payload = [
        {
            "id": "l-support",
            "text": "Customer Support",
            "categories": {"location": "Bhutan", "commitment": "Full-time"},
            "descriptionPlain": "Support global crypto users.",
            "lists": [
                {
                    "text": "Requirements",
                    "content": "<li>2 years of experience as Customer Service in any industry.</li>"
                    "<li>Proficient in verbal and written in English languages.</li>",
                },
                {
                    "text": "Nice to Haves",
                    "content": "<li>Has identity verification (KYC) experience.</li>",
                },
            ],
            "additionalPlain": "Human hiring decisions remain final.",
            "workplaceType": "remote",
        }
    ]

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _request: httpx.Response(200, json=payload))
    ) as client:
        jobs = await LeverAdapter("btse", "BTSE", client).discover()

    description = jobs[0].description or ""
    assert "Support global crypto users." in description
    assert "Requirements:\n- 2 years of experience as Customer Service in any industry." in description
    assert "- Proficient in verbal and written in English languages." in description
    assert "Nice to Haves:\n- Has identity verification (KYC) experience." in description
    assert description.endswith("Human hiring decisions remain final.")
    assert jobs[0].workplace_type == "remote"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("adapter", "payload", "title"),
    [
        (
            lambda client: LeverAdapter("acme", "Acme", client),
            [{"id": "l1", "text": "Lever Engineer", "categories": {}, "createdAt": 1_785_824_225_174}],
            "Lever Engineer",
        ),
        (
            lambda client: AshbyAdapter("acme", "Acme", client),
            {"jobs": [{"id": "a1", "title": "Ashby Engineer"}]},
            "Ashby Engineer",
        ),
    ],
)
async def test_direct_adapter_normalization(adapter, payload, title):
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _request: httpx.Response(200, json=payload))
    ) as client:
        jobs = await adapter(client).discover()
    assert jobs[0].title == title
    assert jobs[0].provenance_state == "direct_ats_verified"
    if title == "Lever Engineer":
        assert jobs[0].published_at == "2026-08-04T06:17:05.174000+00:00"


@pytest.mark.asyncio
async def test_superteam_normalization_uses_authorized_agent_route():
    def handler(request: httpx.Request):
        assert request.url.path == "/api/agents/listings/live"
        assert request.headers["Authorization"] == "Bearer credential"
        return httpx.Response(
            200,
            json={"data": [{"id": "s1", "title": "Solana Engineer", "url": "https://earn.example/s1"}]},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        jobs = await SuperteamAdapter(
            "live", "Superteam", client, "credential", "https://earn.example"
        ).discover()
    assert jobs[0].provenance_state == "superteam_agent_verified"


@pytest.mark.asyncio
async def test_firecrawl_v2_search_privacy_boundary_and_normalization():
    def handler(request: httpx.Request):
        assert request.url.path == "/v2/search"
        payload = json.loads(request.content)
        assert payload == {
            "query": "Rust engineer jobs Paris remote",
            "limit": 2,
            "sources": [{"type": "web"}],
        }
        serialized = request.content.decode()
        for private_value in ("email", "phone", "resume", "profile", "Ada"):
            assert private_value not in serialized
        return httpx.Response(
            200,
            json={
                "success": True,
                "data": {
                    "web": [
                        {
                            "url": "https://example.com/jobs/1",
                            "title": "Rust Engineer",
                            "description": "<p>Build</p><script>bad()</script>",
                        }
                    ]
                },
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        jobs = await FirecrawlAdapter(client, None, "https://api.firecrawl.dev/v2").discover_query(
            "Rust engineer", "Paris", True, 2
        )
    assert jobs[0].description == "Build"
    assert jobs[0].provenance_state == "firecrawl_web_discovered"


@pytest.mark.asyncio
async def test_malformed_timeout_and_rate_limit_are_explicit(monkeypatch):
    async def no_wait(_seconds):
        return None

    monkeypatch.setattr("jobn_api.job_adapters.asyncio.sleep", no_wait)
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _request: httpx.Response(200, json={}))
    ) as client:
        with pytest.raises(AdapterError, match="missing jobs"):
            await GreenhouseAdapter("x", "X", client).discover()

    def timeout(_request):
        raise httpx.ReadTimeout("timeout")

    async with httpx.AsyncClient(transport=httpx.MockTransport(timeout)) as client:
        with pytest.raises(AdapterError, match="unavailable"):
            await GreenhouseAdapter("x", "X", client).discover()
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _request: httpx.Response(429))
    ) as client:
        with pytest.raises(RateLimitedError):
            await GreenhouseAdapter("x", "X", client).discover()
