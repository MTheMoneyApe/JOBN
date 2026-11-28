import httpx
import pytest

from jobn_api.job_adapters import GreenhouseAdapter, canonical_url, sanitize_html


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
