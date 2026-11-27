import secrets

import psutil
from fastapi import FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from .config import settings
from .ollama import OllamaClient
from .storage import EncryptedStorage

app = FastAPI(title="JOBN API", docs_url=None, redoc_url=None)
app.add_middleware(CORSMiddleware, allow_origins=[settings.web_origin], allow_credentials=True, allow_methods=["GET"], allow_headers=["X-JOBN-Session"])
storage, ollama, token = EncryptedStorage(settings.data_dir), OllamaClient(settings.ollama_url), secrets.token_urlsafe(32)

@app.on_event("startup")
def startup(): storage.unlock()

@app.on_event("shutdown")
def shutdown(): storage.lock()

@app.get("/health")
def health(): return {"status":"ok"}

@app.get("/api/session")
def session(): return {"token":token}

@app.get("/api/status")
async def status(x_jobn_session: str = Header(default="")):
    if not secrets.compare_digest(x_jobn_session, token): raise HTTPException(401, "invalid local session")
    available = await ollama.available(); models = await ollama.models() if available else []
    memory = psutil.virtual_memory(); blockers = []
    if not storage.unlocked: blockers.append("encrypted storage locked")
    if not available: blockers.append("Ollama unavailable")
    missing = [model for model in ("qwen3:1.7b", "nomic-embed-text:latest") if model not in models]
    if missing: blockers.append("missing models: " + ", ".join(missing))
    return {"backend":"ok","storage":{"encrypted":True,"unlocked":storage.unlocked,"vector_backend":"encrypted_blob_numpy"},"ollama":{"available":available,"models":models,"sequential":True},"hardware":{"ram_total_gib":round(memory.total/2**30,1),"ram_available_gib":round(memory.available/2**30,1)},"mode":settings.mode,"ready":not blockers,"blockers":blockers}
