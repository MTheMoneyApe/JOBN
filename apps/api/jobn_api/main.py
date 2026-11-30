import secrets
from contextlib import asynccontextmanager
from typing import Annotated

import httpx
import psutil
from fastapi import (
    Depends,
    FastAPI,
    File,
    Header,
    HTTPException,
    Query,
    Response,
    UploadFile,
    status,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse
from starlette.formparsers import MultiPartParser
from starlette.types import ASGIApp, Receive, Scope, Send

from .application_router import create_application_router
from .application_service import ApplicationService
from .config import Settings, settings
from .document_router import create_document_router
from .document_service import DocumentService
from .elevenlabs_client import ElevenLabsClient, ElevenLabsConfigurationError
from .embedding_client import LocalEmbeddingClient
from .extraction import (
    ExtractionError,
    build_profile_draft,
    extract_with_ollama,
    store_deterministic_facts,
)
from .job_adapters import AdapterError
from .job_discovery import DiscoveryService
from .job_models import FirecrawlDiscoverRequest, JobSourceCreate, JobSourceUpdate
from .job_repository import JobRepository
from .local_application_client import LocalApplicationClient
from .local_document_client import LocalDocumentClient
from .local_requirement_client import LocalRequirementClient
from .matching_repository import MatchingRepository
from .matching_router import create_matching_router
from .matching_service import MatchingService
from .models import (
    ExtractRequest,
    FactCreate,
    FactResponse,
    FactUpdate,
    Preferences,
    ProfileCreate,
    ProfileDraftResponse,
    ProfileUpdate,
)
from .ollama import OllamaClient
from .repository import DuplicateResumeError, NotFoundError, Repository
from .resume_parser import ResumeValidationError, parse_resume
from .storage import EncryptedStorage, StorageLockedError
from .voice_briefing_service import VoiceBriefingService
from .voice_delivery_router import create_voice_delivery_router
from .voice_delivery_service import VoiceDeliveryService
from .voice_router import create_voice_router
from .vonage_client import VonageConfigurationError, VonageVoiceClient


class UploadTooLargeError(RuntimeError):
    pass


class ResumeUploadLimitMiddleware:
    def __init__(self, app: ASGIApp, max_body_bytes: int):
        self.app = app
        self.max_body_bytes = max_body_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get("path", "")
        is_resume_upload = (
            scope["type"] == "http"
            and scope.get("method") == "POST"
            and (
                path.endswith("/resumes/import")
                or path == "/api/v1/profile-drafts/from-resume"
            )
        )
        if not is_resume_upload:
            await self.app(scope, receive, send)
            return

        headers = dict(scope.get("headers", []))
        declared_length = headers.get(b"content-length")
        if (
            declared_length
            and declared_length.isdigit()
            and int(declared_length) > self.max_body_bytes
        ):
            await self._reject(scope, receive, send)
            return

        received = 0

        async def limited_receive():
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_body_bytes:
                    raise UploadTooLargeError
            return message

        try:
            await self.app(scope, limited_receive, send)
        except UploadTooLargeError:
            await self._reject(scope, receive, send)

    @staticmethod
    async def _reject(scope: Scope, receive: Receive, send: Send) -> None:
        response = JSONResponse(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            content={
                "error": {
                    "code": "resume_too_large",
                    "message": "Resume upload exceeds the configured request limit",
                }
            },
        )
        await response(scope, receive, send)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    storage.unlock()
    try:
        yield
    finally:
        storage.lock()


def _cors_web_origins(primary: str) -> list[str]:
    normalized = primary.rstrip("/")
    aliases = {
        "http://127.0.0.1:3000": "http://localhost:3000",
        "http://localhost:3000": "http://127.0.0.1:3000",
    }
    origins = [normalized]
    alias = aliases.get(normalized)
    if alias:
        origins.append(alias)
    return origins


CORS_WEB_ORIGINS = _cors_web_origins(settings.web_origin)
UPLOAD_BODY_LIMIT = settings.max_resume_bytes + 64 * 1024
MultiPartParser.spool_max_size = UPLOAD_BODY_LIMIT
app = FastAPI(title="JOBN API", docs_url=None, redoc_url=None, lifespan=lifespan)
app.add_middleware(ResumeUploadLimitMiddleware, max_body_bytes=UPLOAD_BODY_LIMIT)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"])
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_WEB_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Content-Type", "X-JOBN-Session", "X-JOBN-Confirm"],
    allow_private_network=True,
)
storage, ollama, token = (
    EncryptedStorage(settings.data_dir),
    OllamaClient(settings.ollama_url),
    secrets.token_urlsafe(32),
)
repository = Repository(storage)
job_repository = JobRepository(storage)
discovery = DiscoveryService(job_repository, settings)
matching_repository = MatchingRepository(storage)
matching_service = MatchingService(
    matching_repository,
    LocalEmbeddingClient(settings.ollama_url),
    requirement_analyzer=(
        LocalRequirementClient(settings.ollama_url, settings.extraction_model)
        if settings.matching_requirement_ai_enabled
        else None
    ),
)
document_service = DocumentService(
    storage,
    local_client=LocalDocumentClient(settings.ollama_url),
)
application_service = ApplicationService(
    storage,
    local_client=LocalApplicationClient(settings.ollama_url),
)


def build_optional_elevenlabs_client(
    app_settings: Settings,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> ElevenLabsClient | None:
    """
    Build an optional ElevenLabs client strictly when opted-in (`JOBN_ELEVENLABS_ENABLED=true`)
    and valid credentials/model are provided. Missing or invalid configuration degrades cleanly
    to `None` (transcript-only mode) without blocking startup or making network calls.
    """
    if not app_settings.elevenlabs_enabled:
        return None
    raw_api_key = (
        app_settings.elevenlabs_api_key.get_secret_value()
        if app_settings.elevenlabs_api_key is not None
        else None
    )
    try:
        client = ElevenLabsClient(
            api_key=raw_api_key,
            voice_id=app_settings.elevenlabs_voice_id,
            model_id=app_settings.elevenlabs_model_id,
            transport=transport,
        )
    except ElevenLabsConfigurationError:
        return None
    return client if client.is_configured else None


voice_briefing_service = VoiceBriefingService(
    storage,
    elevenlabs_client=build_optional_elevenlabs_client(settings),
)


def build_optional_vonage_client(
    app_settings: Settings,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> VonageVoiceClient | None:
    """
    Build an optional Vonage voice client strictly when opted-in (`JOBN_VONAGE_ENABLED=true`)
    and valid credentials are provided. Missing or invalid configuration degrades cleanly to
    `None` (phone delivery unavailable) without blocking startup or making network calls.
    """
    if not app_settings.vonage_enabled:
        return None
    raw_private_key = (
        app_settings.vonage_private_key.get_secret_value()
        if app_settings.vonage_private_key is not None
        else None
    )
    try:
        client = VonageVoiceClient(
            application_id=app_settings.vonage_application_id,
            private_key=raw_private_key,
            virtual_number=app_settings.vonage_virtual_number,
            transport=transport,
        )
    except VonageConfigurationError:
        return None
    return client if client.is_configured else None


voice_delivery_service = VoiceDeliveryService(
    voice_briefing_service,
    vonage_client=build_optional_vonage_client(settings),
)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/api/session")
def session():
    return {"token": token}


def require_session(x_jobn_session: str = Header(default="")) -> None:
    if not secrets.compare_digest(x_jobn_session, token):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid local session")


def require_storage(_: Annotated[None, Depends(require_session)]) -> None:
    if not storage.unlocked:
        raise HTTPException(status.HTTP_423_LOCKED, "encrypted storage is locked")


Secured = Annotated[None, Depends(require_storage)]
app.include_router(create_matching_router(matching_service, require_storage))
app.include_router(create_document_router(document_service, require_storage))
app.include_router(create_application_router(application_service, require_storage))
app.include_router(create_voice_router(voice_briefing_service, require_storage))
app.include_router(create_voice_delivery_router(voice_delivery_service, require_storage))


def require_confirmation(value: str, expected: str) -> None:
    if not secrets.compare_digest(value, expected):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"explicit confirmation required: X-JOBN-Confirm: {expected}",
        )


@app.exception_handler(NotFoundError)
async def not_found_handler(_request, exception: NotFoundError):
    return _error_response(status.HTTP_404_NOT_FOUND, "not_found", str(exception))


@app.exception_handler(DuplicateResumeError)
async def duplicate_handler(_request, exception: DuplicateResumeError):
    return _error_response(status.HTTP_409_CONFLICT, "duplicate_resume", str(exception))


@app.exception_handler(ResumeValidationError)
async def resume_validation_handler(_request, exception: ResumeValidationError):
    return _error_response(status.HTTP_422_UNPROCESSABLE_ENTITY, "invalid_resume", str(exception))


@app.exception_handler(StorageLockedError)
async def locked_handler(_request, _exception: StorageLockedError):
    return _error_response(status.HTTP_423_LOCKED, "storage_locked", "Encrypted storage is locked")


@app.exception_handler(AdapterError)
async def adapter_handler(_request, exception: AdapterError):
    return _error_response(status.HTTP_503_SERVICE_UNAVAILABLE, "source_unavailable", str(exception))


def _error_response(status_code: int, code: str, message: str):
    from fastapi.responses import JSONResponse

    return JSONResponse(
        status_code=status_code, content={"error": {"code": code, "message": message}}
    )


@app.get("/api/status")
async def system_status(_: Annotated[None, Depends(require_session)]):
    available = await ollama.available()
    models = await ollama.models() if available else []
    memory = psutil.virtual_memory()
    blockers = []
    if not storage.unlocked:
        blockers.append("encrypted storage locked")
    if not available:
        blockers.append("Ollama unavailable")
    missing = [model for model in ("qwen3:1.7b", "nomic-embed-text:latest") if model not in models]
    if missing:
        blockers.append("missing models: " + ", ".join(missing))
    return {
        "backend": "ok",
        "storage": {
            "encrypted": True,
            "unlocked": storage.unlocked,
            "vector_backend": "encrypted_blob_numpy",
        },
        "ollama": {"available": available, "models": models, "sequential": True},
        "hardware": {
            "ram_total_gib": round(memory.total / 2**30, 1),
            "ram_available_gib": round(memory.available / 2**30, 1),
        },
        "mode": settings.mode,
        "ready": not blockers,
        "blockers": blockers,
    }


@app.get("/api/v1/storage/status")
def storage_status(_: Annotated[None, Depends(require_session)]):
    return {"encrypted": True, "unlocked": storage.unlocked}


@app.post("/api/v1/storage/lock")
def lock_storage(_: Annotated[None, Depends(require_session)]):
    storage.lock()
    return {"encrypted": True, "unlocked": False}


@app.post("/api/v1/storage/unlock")
def unlock_storage(_: Annotated[None, Depends(require_session)]):
    storage.unlock()
    return {"encrypted": True, "unlocked": True}


@app.get("/api/v1/profiles")
def list_profiles(_: Secured):
    return repository.list_profiles()


@app.post(
    "/api/v1/profile-drafts/from-resume",
    response_model=ProfileDraftResponse,
)
async def draft_profile_from_resume(
    _: Secured,
    document: Annotated[UploadFile, File()],
):
    content = await document.read(settings.max_resume_bytes + 1)
    parsed = parse_resume(content, document.filename, settings.max_resume_bytes)
    if not parsed.extractable:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "resume contains no extractable text",
        )
    return build_profile_draft(
        parsed.text,
        file_name=parsed.file_name,
        media_type=parsed.media_type,
        sha256=parsed.sha256,
    )


@app.post("/api/v1/profiles", status_code=status.HTTP_201_CREATED)
def create_profile(profile: ProfileCreate, _: Secured):
    return repository.create_profile(profile)


@app.get("/api/v1/profiles/{profile_id}")
def get_profile(profile_id: str, _: Secured):
    return repository.get_profile(profile_id)


@app.patch("/api/v1/profiles/{profile_id}")
def update_profile(profile_id: str, update: ProfileUpdate, _: Secured):
    return repository.update_profile(profile_id, update)


@app.delete("/api/v1/profiles/{profile_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_profile(
    profile_id: str,
    _: Secured,
    x_jobn_confirm: str = Header(default=""),
):
    require_confirmation(x_jobn_confirm, "delete-profile")
    repository.delete_profile(profile_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@app.get("/api/v1/profiles/{profile_id}/export")
def export_profile(profile_id: str, _: Secured):
    return repository.export_profile(profile_id)


@app.get("/api/v1/profiles/{profile_id}/preferences")
def get_preferences(profile_id: str, _: Secured):
    return repository.get_preferences(profile_id)


@app.put("/api/v1/profiles/{profile_id}/preferences")
def put_preferences(profile_id: str, preferences: Preferences, _: Secured):
    return repository.put_preferences(profile_id, preferences)


@app.get("/api/v1/profiles/{profile_id}/resumes")
def list_resumes(profile_id: str, _: Secured):
    return repository.list_resumes(profile_id)


@app.post(
    "/api/v1/profiles/{profile_id}/resumes/import",
    status_code=status.HTTP_201_CREATED,
)
async def import_resume(
    profile_id: str,
    _: Secured,
    document: Annotated[UploadFile, File()],
):
    content = await document.read(settings.max_resume_bytes + 1)
    parsed = parse_resume(content, document.filename, settings.max_resume_bytes)
    return repository.create_resume(
        profile_id,
        parsed.file_name,
        parsed.media_type,
        parsed.sha256,
        content,
        parsed.text,
        parsed.extractable,
    )


@app.get("/api/v1/resumes/{resume_id}")
def get_resume(resume_id: str, _: Secured):
    return repository.get_resume(resume_id)


@app.post("/api/v1/resumes/{resume_id}/activate")
def activate_resume(resume_id: str, _: Secured):
    return repository.activate_resume(resume_id)


@app.delete("/api/v1/resumes/{resume_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_resume(
    resume_id: str,
    _: Secured,
    x_jobn_confirm: str = Header(default=""),
):
    require_confirmation(x_jobn_confirm, "delete-resume")
    repository.delete_resume(resume_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@app.post("/api/v1/resumes/{resume_id}/extract", response_model=list[FactResponse])
async def extract_resume(resume_id: str, request: ExtractRequest, _: Secured):
    resume = repository.get_resume(resume_id)
    if not resume.extractable:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "resume contains no extractable text"
        )
    if request.use_ai:
        try:
            return await extract_with_ollama(
                repository,
                ollama,
                resume.profile_id,
                resume.id,
                resume.extracted_text,
                settings.extraction_model,
            )
        except ExtractionError as exception:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exception)) from exception
    return store_deterministic_facts(
        repository, resume.profile_id, resume.id, resume.extracted_text
    )


@app.get("/api/v1/profiles/{profile_id}/facts")
def list_facts(profile_id: str, _: Secured):
    return repository.list_facts(profile_id)


@app.post(
    "/api/v1/profiles/{profile_id}/facts",
    status_code=status.HTTP_201_CREATED,
)
def create_fact(profile_id: str, fact: FactCreate, _: Secured):
    return repository.create_fact(profile_id, fact)


@app.patch("/api/v1/facts/{fact_id}")
def update_fact(fact_id: str, update: FactUpdate, _: Secured):
    return repository.update_fact(fact_id, update)


@app.post("/api/v1/facts/{fact_id}/confirm")
def confirm_fact(fact_id: str, _: Secured):
    from .models import ReviewState

    return repository.set_fact_state(fact_id, ReviewState.confirmed)


@app.post("/api/v1/facts/{fact_id}/reject")
def reject_fact(fact_id: str, _: Secured):
    from .models import ReviewState

    return repository.set_fact_state(fact_id, ReviewState.rejected)


@app.delete("/api/v1/facts/{fact_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_fact(
    fact_id: str,
    _: Secured,
    x_jobn_confirm: str = Header(default=""),
):
    require_confirmation(x_jobn_confirm, "delete-fact")
    repository.delete_fact(fact_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@app.get("/api/v1/job-sources")
def list_job_sources(_: Secured):
    return job_repository.list_sources()


@app.post("/api/v1/job-sources", status_code=status.HTTP_201_CREATED)
def create_job_source(source: JobSourceCreate, _: Secured):
    return job_repository.create_source(source)


@app.patch("/api/v1/job-sources/{source_id}")
def update_job_source(source_id: str, update: JobSourceUpdate, _: Secured):
    return job_repository.update_source(source_id, update)


@app.delete("/api/v1/job-sources/{source_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_job_source(source_id: str, _: Secured):
    job_repository.delete_source(source_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@app.post("/api/v1/job-sources/{source_id}/sync")
async def sync_job_source(source_id: str, _: Secured):
    return await discovery.sync_source(source_id)


@app.post("/api/v1/jobs/discover")
async def discover_jobs(_: Secured):
    return {"sources": await discovery.sync_enabled()}


@app.post("/api/v1/jobs/discover/firecrawl")
async def discover_jobs_firecrawl(
    request: FirecrawlDiscoverRequest,
    _: Secured,
    x_jobn_confirm: str = Header(default=""),
):
    require_confirmation(x_jobn_confirm, "external-search")
    return await discovery.firecrawl(request.query, request.location, request.remote, request.limit)


@app.get("/api/v1/jobs")
def list_jobs(
    _: Secured,
    text: Annotated[str | None, Query(max_length=300)] = None,
    company: Annotated[str | None, Query(max_length=200)] = None,
    location: Annotated[str | None, Query(max_length=200)] = None,
    country: Annotated[str | None, Query(max_length=100)] = None,
    workplace_type: Annotated[str | None, Query(pattern="^(remote|hybrid|onsite|unknown)$")] = None,
    employment_type: Annotated[str | None, Query(max_length=100)] = None,
    source: Annotated[str | None, Query(max_length=30)] = None,
    min_compensation: Annotated[float | None, Query(ge=0)] = None,
    freshness_days: Annotated[int | None, Query(ge=0, le=3650)] = None,
    job_status: Annotated[str | None, Query(alias="status", pattern="^(open|closed|unknown)$")] = None,
):
    return job_repository.list_jobs(
        text=text,
        company=company,
        location=location,
        country=country,
        workplace_type=workplace_type,
        employment_type=employment_type,
        source=source,
        min_compensation=min_compensation,
        freshness_days=freshness_days,
        status=job_status,
    )


@app.get("/api/v1/jobs/{job_id}")
def get_job(job_id: str, _: Secured):
    return job_repository.get_job(job_id)


@app.get("/api/v1/job-sync-runs")
def list_job_sync_runs(_: Secured):
    return job_repository.list_runs()
