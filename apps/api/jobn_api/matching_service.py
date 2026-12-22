import httpx

from .embedding_client import EmbeddingError, LocalEmbeddingClient
from .local_requirement_client import LocalRequirementClient, RequirementExtractionError
from .matching_engine import score_match
from .matching_repository import MatchingRepository
from .matching_representation import candidate_text, content_hash, job_text
from .requirement_analysis import deterministic_requirements


class MatchingService:
    def __init__(
        self,
        repository: MatchingRepository,
        embedder: LocalEmbeddingClient | None = None,
        requirement_analyzer: LocalRequirementClient | None = None,
    ):
        self.repository = repository
        self.embedder = embedder
        self.requirement_analyzer = requirement_analyzer

    async def status(self) -> dict:
        if self.embedder is None:
            return {
                "mode": "deterministic",
                "semantic_available": False,
                "requirement_assist_enabled": self.requirement_analyzer is not None,
            }
        try:
            identity = await self.embedder.identity()
            return {
                "mode": "local_embedding",
                "semantic_available": True,
                "model": identity.model_name,
                "provider": identity.provider,
                "requirement_assist_enabled": self.requirement_analyzer is not None,
            }
        except (EmbeddingError, httpx.HTTPError, OSError):
            return {
                "mode": "deterministic",
                "semantic_available": False,
                "requirement_assist_enabled": self.requirement_analyzer is not None,
            }

    async def _requirements(self, description: str | None):
        deterministic = deterministic_requirements(description)
        if (
            self.requirement_analyzer is None
            or not description
            or deterministic.required_skills
            or deterministic.preferred_skills
        ):
            return deterministic
        try:
            return await self.requirement_analyzer.analyze(description)
        except (RequirementExtractionError, httpx.HTTPError, OSError):
            return deterministic

    async def refresh(self, profile_id: str, limit: int = 100) -> list:
        candidate = self.repository.candidate(profile_id)
        preferences = self.repository.preferences(profile_id)
        jobs = self.repository.jobs(limit=limit, open_only=True)
        profile_input = candidate_text(candidate)
        profile_hash = content_hash(profile_input)
        identity = None
        profile_vector = None
        model_id = None
        if self.embedder:
            try:
                identity = await self.embedder.identity()
                cached_identity = self.repository.cached_embedding_identity(
                    "profile_embeddings",
                    "profile_id",
                    profile_id,
                    identity.provider,
                    identity.model_name,
                    identity.model_digest,
                    profile_hash,
                )
                if cached_identity:
                    model_id, profile_vector = cached_identity
                else:
                    profile_vector = await self.embedder.embed(profile_input)
                    model_id = self.repository.embedding_model(
                        identity.provider,
                        identity.model_name,
                        identity.model_digest,
                        len(profile_vector),
                    )
                    self.repository.store_embedding(
                        "profile_embeddings",
                        "profile_id",
                        profile_id,
                        model_id,
                        profile_hash,
                        profile_vector,
                    )
            except (EmbeddingError, httpx.HTTPError, OSError):
                identity = profile_vector = model_id = None
        results = []
        for job in jobs:
            analysis = await self._requirements(job.description)
            job_input, job_vector = job_text(job), None
            job_hash = content_hash(job_input)
            self.repository.save_analysis(job.id, job_hash, analysis)
            if self.embedder and identity and model_id:
                try:
                    job_vector = self.repository.cached_embedding(
                        "job_embeddings", "job_id", job.id, model_id, job_hash
                    )
                    if job_vector is None:
                        job_vector = await self.embedder.embed(job_input)
                        if len(job_vector) != len(profile_vector or []):
                            raise ValueError("Embedding dimension mismatch")
                        self.repository.store_embedding(
                            "job_embeddings", "job_id", job.id, model_id, job_hash, job_vector
                        )
                except (EmbeddingError, httpx.HTTPError, OSError):
                    job_vector = None
            result = score_match(
                candidate,
                job,
                preferences,
                analysis,
                profile_vector,
                job_vector,
                identity.value if identity else None,
            )
            self.repository.save_match(result)
            results.append(result)
        return results
