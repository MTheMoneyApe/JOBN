import asyncio
import time

import httpx

from .local_ai_runtime import validate_loopback_ollama_url


class OllamaClient:
    def __init__(self, base_url: str):
        self.base_url = validate_loopback_ollama_url(base_url)
        self.lock = asyncio.Lock()

    async def models(self):
        async with httpx.AsyncClient(timeout=5) as client:
            response = await client.get(f"{self.base_url}/api/tags")
            response.raise_for_status()
            return [item["name"] for item in response.json().get("models", [])]

    async def available(self):
        try:
            await self.models()
            return True
        except (httpx.HTTPError, OSError):
            return False

    async def infer(self, model: str, prompt: str, *, json_mode: bool = False):
        async with self.lock:
            started = time.perf_counter()
            request = {
                "model": model,
                "prompt": prompt,
                "stream": False,
                "keep_alive": 0,
            }
            if json_mode:
                request.update({"format": "json", "think": False})
            async with httpx.AsyncClient(timeout=300) as client:
                response = await client.post(
                    f"{self.base_url}/api/generate",
                    json=request,
                )
                response.raise_for_status()
            payload = response.json()
            payload["elapsed_seconds"] = time.perf_counter() - started
            return payload

    async def unload(self, model: str):
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.post(
                f"{self.base_url}/api/generate", json={"model": model, "keep_alive": 0}
            )
            response.raise_for_status()
