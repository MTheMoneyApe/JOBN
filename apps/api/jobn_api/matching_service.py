import httpx

from .embedding_client import EmbeddingError, LocalEmbeddingClient
from .local_requirement_client import LocalRequirementClient, RequirementExtractionError
from .matching_engine import score_match
from .matching_recommendations import build_recommendations, top_opportunities_summary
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

    def _annotate(self, match: dict) -> dict:
        item = dict(match)
        item.setdefault("stale", False)
        item.setdefault("stale_reasons", [])
        item["recommendations"] = build_recommendations(item)
        explanation = item.get("explanation")
        if isinstance(explanation, str):
            item.setdefault(
                "disclaimer",
                "Compatibility score, not a hiring probability or guarantee.",
            )
        else:
            item["disclaimer"] = "Compatibility score, not a hiring probability or guarantee."
        return item

    def list_matches(self, profile_id: str, **filters) -> list[dict]:
        return [self._annotate(item) for item in self.repository.list_matches(profile_id, **filters)]

    def get_match(self, profile_id: str, job_id: str) -> dict:
        return self._annotate(self.repository.get_match(profile_id, job_id))

    def overview(self, profile_id: str) -> dict:
        counts = (
            self.repository.overview_counts(profile_id)
            if hasattr(self.repository, "overview_counts")
            else {
                "stale_count": 0,
                "new_count": 0,
                "current_count": 0,
                "open_job_count": 0,
            }
        )
        matches = self.list_matches(
            profile_id,
            minimum_score=0,
            minimum_coverage=0,
            open_only=True,
            sort="score_desc",
        )
        return {
            **counts,
            "top_opportunities": top_opportunities_summary(matches),
            "disclaimer": "Compatibility score, not a hiring probability or guarantee.",
            "honesty": (
                "JOBN never invents missing skills or inflates experience. "
                "Unverified gaps stay unverified until you confirm real evidence."
            ),
        }

    async def refresh(self, profile_id: str, limit: int = 100, scope: str = "all") -> list:
        candidate = self.repository.candidate(profile_id)
        preferences = self.repository.preferences(profile_id)
        if scope == "stale_or_new" and hasattr(self.repository, "jobs_needing_refresh"):
            jobs = self.repository.jobs_needing_refresh(profile_id, limit=limit)
        else:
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
