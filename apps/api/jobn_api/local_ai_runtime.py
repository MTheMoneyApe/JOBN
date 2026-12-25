"""Shared local-AI runtime primitives for sequential Ollama usage.

All local inference and explicit model pulls serialize on ``LOCAL_MODEL_LOCK``.
JOBN never auto-pulls models and never talks to a non-loopback Ollama URL.
"""

from __future__ import annotations

import asyncio
import ipaddress
from urllib.parse import urlsplit

LOCAL_MODEL_LOCK = asyncio.Lock()

APPROVED_PULL_MODELS: tuple[str, ...] = (
    "qwen3:1.7b",
    "nomic-embed-text:latest",
)

REQUIRED_MODEL_ROLES: dict[str, str] = {
    "qwen3:1.7b": "generation",
    "nomic-embed-text:latest": "embedding",
}

LOOPBACK_HOSTNAMES = frozenset({"127.0.0.1", "localhost", "::1"})

OFFICIAL_OLLAMA_DOWNLOAD_URL = "https://ollama.com/download"

# Tight-memory thresholds for the 8 GB sequential hardware profile.
MIN_TOTAL_RAM_GIB_FOR_LOCAL_MODELS = 6.0
MIN_AVAILABLE_RAM_GIB_FOR_LOCAL_MODELS = 2.0


def validate_loopback_ollama_url(base_url: str) -> str:
    """Accept only loopback HTTP Ollama URLs (`127.0.0.1`, `localhost`, `::1`)."""
    if not isinstance(base_url, str) or not base_url.strip():
        raise ValueError("Ollama endpoint must be a loopback HTTP URL")
    parsed = urlsplit(base_url.strip())
    if parsed.username or parsed.password:
        raise ValueError("Ollama endpoint must not contain embedded credentials")
    hostname = (parsed.hostname or "").strip().lower()
    if parsed.scheme != "http" or hostname not in LOOPBACK_HOSTNAMES:
        raise ValueError("Ollama endpoint must be loopback HTTP")
    if hostname != "localhost":
        try:
            address = ipaddress.ip_address(hostname)
        except ValueError as exc:
            raise ValueError("Ollama endpoint must be loopback HTTP") from exc
        if not address.is_loopback:
            raise ValueError("Ollama endpoint must be loopback HTTP")
    if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
        raise ValueError("Ollama endpoint must be a loopback HTTP origin")
    return base_url.strip().rstrip("/")
