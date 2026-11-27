import asyncio
import os

import pytest

from jobn_api.ollama import OllamaClient


@pytest.mark.integration
@pytest.mark.skipif(os.getenv("RUN_OLLAMA_INTEGRATION") != "1", reason="live Ollama opt-in")
def test_live_ollama_and_sequential_queue():
    async def run():
        client = OllamaClient(os.getenv("OLLAMA_URL", "http://127.0.0.1:11434")); assert await client.available()
        results = await asyncio.gather(client.infer("qwen3:1.7b", "Reply only OK"), client.infer("qwen3:1.7b", "Reply only OK")); assert len(results) == 2
    asyncio.run(run())
