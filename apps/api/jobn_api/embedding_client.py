import ipaddress
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx

from .local_ai_runtime import LOCAL_MODEL_LOCK


class EmbeddingError(RuntimeError):
    pass


@dataclass(frozen=True)
class EmbeddingIdentity:
    provider: str
    model_name: str
    model_digest: str

    @property
    def value(self) -> str:
        return f"{self.provider}:{self.model_name}@{self.model_digest}"


class LocalEmbeddingClient:
    def __init__(
        self,
        base_url: str,
        model: str = "nomic-embed-text:latest",
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        parsed = urlsplit(base_url)
        try:
            address = ipaddress.ip_address(parsed.hostname or "")
        except ValueError as exc:
            raise ValueError("Embedding endpoint must use a loopback IP address") from exc
        if parsed.scheme != "http" or not address.is_loopback:
            raise ValueError("Embedding endpoint must be loopback HTTP")
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.transport = transport

    async def identity(self) -> EmbeddingIdentity:
        async with httpx.AsyncClient(timeout=5, transport=self.transport) as client:
            response = await client.get(f"{self.base_url}/api/tags")
            response.raise_for_status()
        models = response.json().get("models", [])
        match = next((item for item in models if item.get("name") == self.model), None)
        if match is None:
            raise EmbeddingError(f"Embedding model is not installed: {self.model}")
        return EmbeddingIdentity("ollama-local", self.model, str(match.get("digest") or "unknown"))

    async def embed(self, text: str) -> list[float]:
        bounded = text[:40_000]
        if not bounded:
            raise EmbeddingError("Embedding input is empty")
        async with LOCAL_MODEL_LOCK:
            async with httpx.AsyncClient(timeout=180, transport=self.transport) as client:
                response = await client.post(
                    f"{self.base_url}/api/embed",
                    json={
                        "model": self.model,
                        "input": bounded,
                        "truncate": True,
                        "keep_alive": "0",
                    },
                )
                response.raise_for_status()
            embeddings = response.json().get("embeddings")
            if not isinstance(embeddings, list) or len(embeddings) != 1:
                raise EmbeddingError("Ollama returned an invalid embedding response")
            vector = embeddings[0]
            if not isinstance(vector, list) or not vector:
                raise EmbeddingError("Ollama returned an empty embedding")
            try:
                return [float(value) for value in vector]
            except (TypeError, ValueError) as exc:
                raise EmbeddingError("Ollama returned a non-numeric embedding") from exc
