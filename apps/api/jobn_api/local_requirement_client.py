import ipaddress
import json
from urllib.parse import urlsplit

import httpx
from pydantic import ValidationError

from .local_ai_runtime import LOCAL_MODEL_LOCK
from .matching_models import RequirementAnalysis
from .requirement_analysis import untrusted_job_prompt


class RequirementExtractionError(RuntimeError):
    pass


class LocalRequirementClient:
    def __init__(
        self,
        base_url: str,
        model: str = "qwen3:1.7b",
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        parsed = urlsplit(base_url)
        try:
            address = ipaddress.ip_address(parsed.hostname or "")
        except ValueError as exc:
            raise ValueError("Requirement endpoint must use a loopback IP address") from exc
        if parsed.scheme != "http" or not address.is_loopback:
            raise ValueError("Requirement endpoint must be loopback HTTP")
        self.base_url, self.model = base_url.rstrip("/"), model
        self.transport = transport

    async def analyze(self, description: str) -> RequirementAnalysis:
        prompt = untrusted_job_prompt(description)
        async with LOCAL_MODEL_LOCK:
            async with httpx.AsyncClient(timeout=300, transport=self.transport) as client:
                response = await client.post(
                    f"{self.base_url}/api/generate",
                    json={
                        "model": self.model,
                        "prompt": prompt,
                        "format": "json",
                        "think": False,
                        "stream": False,
                        "keep_alive": 0,
                    },
                )
                response.raise_for_status()
            try:
                payload = json.loads(response.json()["response"])
                analysis = RequirementAnalysis.model_validate(payload)
            except (KeyError, ValueError, TypeError, ValidationError) as exc:
                raise RequirementExtractionError("Invalid local requirement extraction") from exc
        for item in analysis.evidence:
            if item.excerpt not in description:
                raise RequirementExtractionError("Requirement evidence is not present in job text")
            if item.value.casefold() not in item.excerpt.casefold():
                raise RequirementExtractionError("Requirement value is not supported by its evidence")

        required_evidence = {
            item.value.casefold()
            for item in analysis.evidence
            if item.kind == "required_skill"
        }
        preferred_evidence = {
            item.value.casefold()
            for item in analysis.evidence
            if item.kind == "preferred_skill"
        }
        if any(item.casefold() not in required_evidence for item in analysis.required_skills):
            raise RequirementExtractionError("Required skill lacks exact evidence")
        if any(item.casefold() not in preferred_evidence for item in analysis.preferred_skills):
            raise RequirementExtractionError("Preferred skill lacks exact evidence")

        analysis.analyzer_identity = f"ollama-local:{self.model}"
        return analysis
