import asyncio
import json

import httpx
import pytest

from jobn_api.embedding_client import EmbeddingError, LocalEmbeddingClient
from jobn_api.local_requirement_client import (
    LocalRequirementClient,
    RequirementExtractionError,
)


def test_local_clients_reject_external_hosts():
    with pytest.raises(ValueError, match="loopback"):
        LocalEmbeddingClient("https://api.example.com")
    with pytest.raises(ValueError, match="loopback"):
        LocalRequirementClient("https://api.example.com")


@pytest.mark.asyncio
async def test_embedding_uses_official_local_api_payload_and_dynamic_dimensions():
    def handler(request: httpx.Request):
        if request.url.path == "/api/tags":
            return httpx.Response(
                200,
                json={
                    "models": [
                        {"name": "nomic-embed-text:latest", "digest": "sha256:local"}
                    ]
                },
            )
        payload = json.loads(request.content)
        assert request.url.path == "/api/embed"
        assert payload == {
            "model": "nomic-embed-text:latest",
            "input": "local professional text",
            "truncate": True,
            "keep_alive": "0",
        }
        return httpx.Response(200, json={"embeddings": [[0.1, 0.2, 0.3]]})

    client = LocalEmbeddingClient(
        "http://127.0.0.1:11434", transport=httpx.MockTransport(handler)
    )
    identity = await client.identity()
    vector = await client.embed("local professional text")
    assert identity.value == "ollama-local:nomic-embed-text:latest@sha256:local"
    assert len(vector) == 3


@pytest.mark.asyncio
async def test_missing_or_invalid_embedding_is_explicit():
    missing = LocalEmbeddingClient(
        "http://127.0.0.1:11434",
        transport=httpx.MockTransport(
            lambda _request: httpx.Response(200, json={"models": []})
        ),
    )
    with pytest.raises(EmbeddingError, match="not installed"):
        await missing.identity()
    invalid = LocalEmbeddingClient(
        "http://127.0.0.1:11434",
        transport=httpx.MockTransport(
            lambda _request: httpx.Response(200, json={"embeddings": []})
        ),
    )
    with pytest.raises(EmbeddingError, match="invalid"):
        await invalid.embed("text")


@pytest.mark.asyncio
async def test_embedding_and_qwen_share_one_sequential_local_model_lock():
    active = 0
    maximum = 0

    async def handler(request: httpx.Request):
        nonlocal active, maximum
        active += 1
        maximum = max(maximum, active)
        await asyncio.sleep(0.01)
        active -= 1
        if request.url.path == "/api/embed":
            return httpx.Response(200, json={"embeddings": [[1.0, 0.0]]})
        return httpx.Response(
            200,
            json={
                "response": json.dumps(
                    {
                        "required_skills": ["Python"],
                        "preferred_skills": [],
                        "minimum_experience_years": None,
                        "evidence": [
                            {
                                "kind": "required_skill",
                                "value": "Python",
                                "excerpt": "Required skills: Python",
                            }
                        ],
                    }
                )
            },
        )

    transport = httpx.MockTransport(handler)
    embedding = LocalEmbeddingClient("http://127.0.0.1:11434", transport=transport)
    requirements = LocalRequirementClient("http://127.0.0.1:11434", transport=transport)
    vector, analysis = await asyncio.gather(
        embedding.embed("profile"),
        requirements.analyze("Required skills: Python"),
    )
    assert vector == [1.0, 0.0]
    assert analysis.required_skills == ["Python"]
    assert maximum == 1


@pytest.mark.asyncio
async def test_qwen_requirement_value_must_be_bound_to_excerpt():
    transport = httpx.MockTransport(
        lambda _request: httpx.Response(
            200,
            json={
                "response": json.dumps(
                    {
                        "required_skills": ["Rust"],
                        "evidence": [
                            {
                                "kind": "required_skill",
                                "value": "Rust",
                                "excerpt": "Required skills: Python",
                            }
                        ],
                    }
                )
            },
        )
    )
    client = LocalRequirementClient("http://127.0.0.1:11434", transport=transport)
    with pytest.raises(RequirementExtractionError, match="value is not supported"):
        await client.analyze("Required skills: Python")


@pytest.mark.asyncio
async def test_qwen_evidence_must_be_exact_job_text():
    transport = httpx.MockTransport(
        lambda _request: httpx.Response(
            200,
            json={
                "response": json.dumps(
                    {
                        "required_skills": ["Rust"],
                        "evidence": [
                            {
                                "kind": "required_skill",
                                "value": "Rust",
                                "excerpt": "Required skills: Rust",
                            }
                        ],
                    }
                )
            },
        )
    )
    client = LocalRequirementClient("http://127.0.0.1:11434", transport=transport)
    with pytest.raises(RequirementExtractionError, match="not present"):
        await client.analyze("Required skills: Python")
