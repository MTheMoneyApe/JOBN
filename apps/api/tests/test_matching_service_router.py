from dataclasses import dataclass

from fastapi import FastAPI
from fastapi.testclient import TestClient

from jobn_api.embedding_client import EmbeddingIdentity
from jobn_api.local_requirement_client import RequirementExtractionError
from jobn_api.matching_models import (
    CandidateSnapshot,
    JobSnapshot,
    PreferenceSnapshot,
    RequirementAnalysis,
    RequirementEvidence,
)
from jobn_api.matching_router import create_matching_router
from jobn_api.matching_service import MatchingService


class FakeRepository:
    def __init__(self):
        self.profile_cache = None
        self.job_cache = None
        self.matches = []

    def candidate(self, profile_id):
        return CandidateSnapshot(profile_id=profile_id, technical_skills=["Python"])

    def preferences(self, _profile_id):
        return PreferenceSnapshot(workplace_modes=["remote"])

    def jobs(self, *, limit, open_only):
        assert limit <= 100 and open_only is True
        return [
            JobSnapshot(
                id="job-1",
                title="Python Engineer",
                company="Acme",
                description="Required skills: Python",
                workplace_type="remote",
                status="open",
                content_hash="source-hash",
                provenance_state="direct_ats_verified",
            )
        ]

    def cached_embedding_identity(self, *_args):
        return self.profile_cache

    def embedding_model(self, *_args):
        return "model-1"

    def cached_embedding(self, *_args):
        return self.job_cache

    def store_embedding(self, table, _column, _entity, model_id, _hash, vector):
        if table == "profile_embeddings":
            self.profile_cache = (model_id, vector)
        else:
            self.job_cache = vector

    def save_analysis(self, *_args):
        return None

    def save_match(self, result):
        self.matches = [result]

    def list_matches(self, *_args, **_kwargs):
        return [item.model_dump(mode="json") for item in self.matches]

    def get_match(self, _profile_id, job_id):
        return next(
            item.model_dump(mode="json") for item in self.matches if item.job_id == job_id
        )


@dataclass
class FakeEmbedder:
    calls: int = 0

    async def identity(self):
        return EmbeddingIdentity("ollama-local", "nomic", "digest")

    async def embed(self, _text):
        self.calls += 1
        return [1.0, 0.0]


async def no_auth():
    return None


def test_service_reuses_unchanged_profile_and_job_embedding_cache():
    repository = FakeRepository()
    embedder = FakeEmbedder()
    service = MatchingService(repository, embedder)
    import asyncio

    first = asyncio.run(service.refresh("profile-1", 10))
    second = asyncio.run(service.refresh("profile-1", 10))
    assert first[0].score == 100
    assert second[0].score == 100
    assert embedder.calls == 2
    assert len(repository.matches) == 1


@dataclass
class FakeRequirementAnalyzer:
    calls: int = 0
    fail: bool = False

    async def analyze(self, description):
        self.calls += 1
        if self.fail:
            raise RequirementExtractionError("local analyzer unavailable")
        return RequirementAnalysis(
            required_skills=["Rust"],
            evidence=[
                RequirementEvidence(
                    kind="required_skill",
                    value="Rust",
                    excerpt="Rust",
                )
            ],
            analyzer_identity="fake-local",
        )


def test_service_uses_requirement_assist_only_when_deterministic_is_empty():
    import asyncio

    analyzer = FakeRequirementAnalyzer()
    service = MatchingService(FakeRepository(), requirement_analyzer=analyzer)

    assisted = asyncio.run(service._requirements("Rust"))
    deterministic = asyncio.run(service._requirements("Required skills: Python"))

    assert assisted.required_skills == ["Rust"]
    assert assisted.analyzer_identity == "fake-local"
    assert deterministic.required_skills == ["Python"]
    assert analyzer.calls == 1


def test_service_requirement_assist_failure_falls_back_to_deterministic():
    import asyncio

    analyzer = FakeRequirementAnalyzer(fail=True)
    service = MatchingService(FakeRepository(), requirement_analyzer=analyzer)

    result = asyncio.run(service._requirements("General engineering role"))

    assert result.required_skills == []
    assert result.preferred_skills == []
    assert result.analyzer_identity == "deterministic-v1"
    assert analyzer.calls == 1


def test_service_reduced_mode_and_additive_router_contract():
    repository = FakeRepository()
    service = MatchingService(repository)
    app = FastAPI()
    app.include_router(create_matching_router(service, no_auth))
    with TestClient(app) as client:
        status = client.get("/api/v1/matching/status")
        assert status.json() == {
            "mode": "deterministic",
            "semantic_available": False,
            "requirement_assist_enabled": False,
        }
        refreshed = client.post("/api/v1/profiles/profile-1/matches/refresh?limit=10")
        assert refreshed.status_code == 200
        result = refreshed.json()[0]
        assert result["semantic"]["state"] == "unknown"
        assert result["score_is_probability"] is False
        listed = client.get(
            "/api/v1/profiles/profile-1/matches?minimum_score=0&"
            "minimum_evidence_coverage=0"
        )
        assert listed.status_code == 200
        assert listed.json()[0]["job_id"] == "job-1"
        detail = client.get("/api/v1/profiles/profile-1/matches/job-1")
        assert detail.status_code == 200
        assert detail.json()["provenance_state"] == "direct_ats_verified"
