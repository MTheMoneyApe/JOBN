import asyncio
import re
import secrets
from collections.abc import Callable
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
    Request,
    Response,
    UploadFile,
    status,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, SecretStr
from starlette.formparsers import MultiPartParser
from starlette.types import ASGIApp, Receive, Scope, Send

from .application_router import create_application_router
from .application_service import ApplicationService
from .application_tracking_router import create_application_tracking_router
from .application_tracking_service import ApplicationTrackingService
from .backup import MAX_BACKUP_BYTES
from .burst_queue_router import create_burst_queue_router
from .burst_queue_service import BurstQueueService
from .career_agent_router import create_career_agent_router
from .career_agent_service import CareerAgentService
from .communications_router import create_communications_router
from .communications_service import CommunicationsService
from .config import Settings, settings
from .document_router import create_document_router
from .document_service import DocumentService
from .elevenlabs_client import ElevenLabsClient, ElevenLabsConfigurationError
from .embedding_client import LocalEmbeddingClient
from .extension_router import create_extension_router
from .extension_service import ExtensionAssistService
from .extraction import (
    ExtractionError,
    build_profile_draft,
    extract_with_ollama,
    store_deterministic_facts,
)
from .feed_safety import FeedSafetyError, validate_public_feed_url
from .job_adapters import AdapterError
from .job_discovery import DiscoveryService
from .job_models import (
    FirecrawlDiscoverRequest,
    JobCategory,
    JobListPage,
    JobProviderStatus,
    JobSourceCreate,
    JobSourceUpdate,
    SourceType,
    StarterPackSyncRequest,
)
from .job_repository import JobRepository
from .job_scheduler import JobSyncScheduler
from .licensing_router import create_licensing_router
from .licensing_service import LicensingService
from .local_application_client import LocalApplicationClient
from .local_career_agent_client import LocalCareerAgentClient
from .local_document_client import LocalDocumentClient
from .local_requirement_client import LocalRequirementClient
from .matching_repository import MatchingRepository
from .matching_router import create_matching_router
from .matching_service import MatchingService
from .mock_interview_call import MockInterviewCallService
from .mock_interview_router import create_mock_interview_router
from .mock_interview_service import MockInterviewService
from .mock_interview_tts import MockInterviewTtsService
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
from .ollama_runtime import OllamaRuntimeService
from .ollama_runtime_router import create_ollama_runtime_router
from .quest_router import create_quest_router
from .quest_service import QuestService
from .repository import DuplicateResumeError, NotFoundError, Repository
from .resume_parser import ResumeValidationError, parse_resume
from .storage import EncryptedStorage, StorageLockedError
from .storage_router import create_storage_router, map_unlock_error
from .system_router import create_system_router
from .voice_briefing_service import VoiceBriefingService
from .voice_delivery_router import create_voice_delivery_router
from .voice_delivery_service import VoiceDeliveryService
from .voice_router import create_voice_router
from .vonage_client import VonageConfigurationError, VonageVoiceClient

DESKTOP_TAURI_ORIGINS = (
    "http://tauri.localhost",
    "https://tauri.localhost",
    "tauri://localhost",
)
# Chrome/Brave/Edge unpacked or packed extension IDs are 32 chars in [a-p].
BROWSER_EXTENSION_ORIGIN_REGEX = r"^chrome-extension://[a-p]{32}$"
MIN_DESKTOP_TOKEN_LENGTH = 32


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


def is_browser_extension_origin(origin: str) -> bool:
    return bool(re.fullmatch(r"chrome-extension://[a-p]{32}", origin.rstrip("/")))


class DesktopOriginMiddleware:
    def __init__(self, app: ASGIApp, allowed_origins: list[str]):
        self.app = app
        self.allowed_origins = {origin.rstrip("/") for origin in allowed_origins if origin}

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            for header_name, header_value in scope.get("headers", []):
                if header_name.lower() == b"origin":
                    origin = header_value.decode("latin-1").strip().rstrip("/")
                    if origin not in self.allowed_origins and not is_browser_extension_origin(
                        origin
                    ):
                        response = JSONResponse(
                            status_code=status.HTTP_403_FORBIDDEN,
                            content={
                                "error": {
                                    "code": "forbidden_origin",
                                    "message": "Untrusted request origin",
                                }
                            },
                        )
                        await response(scope, receive, send)
                        return
        await self.app(scope, receive, send)


class ExtensionPrivateNetworkMiddleware:
    """Grant Chrome/Edge PNA only to unpacked extension origins in desktop mode.

    Starlette CORS rejects private-network preflights when the global flag is off,
    so desktop mode answers extension PNA preflights here and leaves Tauri denied.
    """

    allow_methods = "GET, POST, PUT, PATCH, DELETE"
    allow_headers = (
        "Accept, Accept-Language, Content-Language, Content-Type, X-JOBN-Confirm, X-JOBN-Session"
    )

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope.get("method") != "OPTIONS":
            await self.app(scope, receive, send)
            return

        origin = ""
        requested_method = ""
        requested_headers = ""
        wants_private_network = False
        for header_name, header_value in scope.get("headers", []):
            lowered = header_name.lower()
            decoded = header_value.decode("latin-1").strip()
            if lowered == b"origin":
                origin = decoded.rstrip("/")
            elif lowered == b"access-control-request-method":
                requested_method = decoded.upper()
            elif lowered == b"access-control-request-headers":
                requested_headers = decoded
            elif lowered == b"access-control-request-private-network":
                wants_private_network = decoded.lower() == "true"

        if not (wants_private_network and is_browser_extension_origin(origin)):
            await self.app(scope, receive, send)
            return

        allowed_methods = {item.strip() for item in self.allow_methods.split(",")}
        if requested_method and requested_method not in allowed_methods:
            await self.app(scope, receive, send)
            return

        response = Response(status_code=200)
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Access-Control-Allow-Methods"] = self.allow_methods
        response.headers["Access-Control-Allow-Headers"] = requested_headers or self.allow_headers
        response.headers["Access-Control-Allow-Private-Network"] = "true"
        response.headers["Access-Control-Max-Age"] = "600"
        response.headers["Vary"] = (
            "Origin, Access-Control-Request-Method, Access-Control-Request-Headers, "
            "Access-Control-Request-Private-Network"
        )
        await response(scope, receive, send)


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


def _desktop_cors_origins(app_settings: Settings) -> list[str]:
    origins = list(DESKTOP_TAURI_ORIGINS)
    if "web_origin" in app_settings.model_fields_set:
        configured = app_settings.web_origin.strip().rstrip("/")
        if configured and configured not in origins:
            origins.append(configured)
    return origins


def _resolve_desktop_token(app_settings: Settings) -> str:
    raw_token = (
        app_settings.desktop_token.get_secret_value()
        if app_settings.desktop_token is not None
        else ""
    )
    if len(raw_token) < MIN_DESKTOP_TOKEN_LENGTH:
        raise RuntimeError(
            "JOBN_DESKTOP_TOKEN must be set and at least 32 characters in desktop mode"
        )
    return raw_token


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


CORS_WEB_ORIGINS = _cors_web_origins(settings.web_origin)
UPLOAD_BODY_LIMIT = settings.max_resume_bytes + 64 * 1024
MultiPartParser.spool_max_size = UPLOAD_BODY_LIMIT
storage, ollama, token = (
    EncryptedStorage(settings.data_dir),
    OllamaClient(settings.ollama_url),
    secrets.token_urlsafe(32),
)
ollama_runtime = OllamaRuntimeService(settings.ollama_url)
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
application_tracking_service = ApplicationTrackingService(storage)
career_agent_service = CareerAgentService(
    storage,
    local_client=LocalCareerAgentClient(settings.ollama_url),
)
communications_service = CommunicationsService(storage)
licensing_service = LicensingService(storage, settings)
voice_briefing_service = VoiceBriefingService(
    storage,
    elevenlabs_client=build_optional_elevenlabs_client(settings),
)
voice_delivery_service = VoiceDeliveryService(
    voice_briefing_service,
    vonage_client=build_optional_vonage_client(settings),
)


def create_app(
    app_settings: Settings | None = None,
    *,
    on_ready: Callable[[], None] | None = None,
) -> FastAPI:
    use_module_globals = app_settings is None
    effective_settings = settings if app_settings is None else app_settings
    is_desktop = effective_settings.mode == "desktop"

    if is_desktop:
        resolved_token = _resolve_desktop_token(effective_settings)
    elif use_module_globals:
        resolved_token = token
    else:
        resolved_token = secrets.token_urlsafe(32)

    if use_module_globals:
        local_storage = storage
        local_ollama = ollama
        local_repository = repository
        local_job_repository = job_repository
        local_discovery = discovery
        local_matching_service = matching_service
        local_document_service = document_service
        local_application_service = application_service
        local_application_tracking_service = application_tracking_service
        local_career_agent_service = career_agent_service
        local_communications_service = communications_service
        local_licensing_service = licensing_service
        local_voice_briefing_service = voice_briefing_service
        local_voice_delivery_service = voice_delivery_service
        local_ollama_runtime = ollama_runtime
    else:
        local_storage = EncryptedStorage(effective_settings.data_dir)
        local_ollama = OllamaClient(effective_settings.ollama_url)
        local_ollama_runtime = OllamaRuntimeService(effective_settings.ollama_url)
        local_repository = Repository(local_storage)
        local_job_repository = JobRepository(local_storage)
        local_discovery = DiscoveryService(local_job_repository, effective_settings)
        local_matching_repository = MatchingRepository(local_storage)
        local_matching_service = MatchingService(
            local_matching_repository,
            LocalEmbeddingClient(effective_settings.ollama_url),
            requirement_analyzer=(
                LocalRequirementClient(
                    effective_settings.ollama_url,
                    effective_settings.extraction_model,
                )
                if effective_settings.matching_requirement_ai_enabled
                else None
            ),
        )
        local_document_service = DocumentService(
            local_storage,
            local_client=LocalDocumentClient(effective_settings.ollama_url),
        )
        local_application_service = ApplicationService(
            local_storage,
            local_client=LocalApplicationClient(effective_settings.ollama_url),
        )
        local_application_tracking_service = ApplicationTrackingService(local_storage)
        local_career_agent_service = CareerAgentService(
            local_storage,
            local_client=LocalCareerAgentClient(effective_settings.ollama_url),
        )
        local_communications_service = CommunicationsService(local_storage)
        local_licensing_service = LicensingService(local_storage, effective_settings)
        local_voice_briefing_service = VoiceBriefingService(
            local_storage,
            elevenlabs_client=build_optional_elevenlabs_client(effective_settings),
        )
        local_voice_delivery_service = VoiceDeliveryService(
            local_voice_briefing_service,
            vonage_client=build_optional_vonage_client(effective_settings),
        )

    def get_settings() -> Settings:
        return settings if use_module_globals else effective_settings

    def get_storage() -> EncryptedStorage:
        return storage if use_module_globals else local_storage

    def get_ollama() -> OllamaClient:
        return ollama if use_module_globals else local_ollama

    def get_repository() -> Repository:
        return repository if use_module_globals else local_repository

    def get_job_repository() -> JobRepository:
        return job_repository if use_module_globals else local_job_repository

    def get_application_service() -> ApplicationService:
        return application_service if use_module_globals else local_application_service

    def get_extension_assist() -> ExtensionAssistService:
        return ExtensionAssistService(
            get_application_service(),
            get_job_repository(),
            get_repository(),
        )

    def get_quest_service() -> QuestService:
        return QuestService(get_storage(), get_repository())

    def get_discovery() -> DiscoveryService:
        return discovery if use_module_globals else local_discovery

    def get_token() -> str:
        if use_module_globals and not is_desktop:
            return token
        return resolved_token

    @asynccontextmanager
    async def app_lifespan(_app: FastAPI):
        active_storage = get_storage()
        if active_storage.can_autounlock:
            active_storage.unlock()
        scheduler = JobSyncScheduler(get_storage(), get_job_repository(), get_discovery())
        _app.state.job_scheduler = scheduler
        scheduler_task = asyncio.create_task(scheduler.run_forever())
        if on_ready is not None:
            on_ready()
        try:
            yield
        finally:
            scheduler.stop()
            scheduler_task.cancel()
            try:
                await scheduler_task
            except asyncio.CancelledError:
                pass
            active_storage.lock()

    upload_body_limit = effective_settings.max_resume_bytes + 64 * 1024
    MultiPartParser.spool_max_size = max(upload_body_limit, MAX_BACKUP_BYTES + 64 * 1024)

    fastapi_app = FastAPI(
        title="JOBN API",
        docs_url=None,
        redoc_url=None,
        lifespan=app_lifespan,
    )
    fastapi_app.state.settings = effective_settings
    fastapi_app.state.storage = local_storage

    cors_origins = (
        _desktop_cors_origins(effective_settings)
        if is_desktop
        else _cors_web_origins(effective_settings.web_origin)
    )
    allowed_hosts = ["127.0.0.1", "localhost"] if is_desktop else ["127.0.0.1", "localhost", "testserver"]

    fastapi_app.add_middleware(ResumeUploadLimitMiddleware, max_body_bytes=upload_body_limit)
    fastapi_app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_origin_regex=BROWSER_EXTENSION_ORIGIN_REGEX,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Content-Type", "X-JOBN-Session", "X-JOBN-Confirm"],
        allow_private_network=not is_desktop,
    )
    if is_desktop:
        fastapi_app.add_middleware(ExtensionPrivateNetworkMiddleware)
        fastapi_app.add_middleware(DesktopOriginMiddleware, allowed_origins=cors_origins)
    fastapi_app.add_middleware(TrustedHostMiddleware, allowed_hosts=allowed_hosts)

    def require_session(x_jobn_session: str = Header(default="")) -> None:
        if not secrets.compare_digest(x_jobn_session, get_token()):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid local session")

    def require_storage(_: Annotated[None, Depends(require_session)]) -> None:
        if not get_storage().unlocked:
            raise HTTPException(status.HTTP_423_LOCKED, "encrypted storage is locked")

    Secured = Annotated[None, Depends(require_storage)]

    @fastapi_app.get("/health")
    def health():
        return {"status": "ok"}

    @fastapi_app.get("/api/session")
    def session():
        if is_desktop:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "session endpoint disabled")
        return {"token": get_token()}

    fastapi_app.include_router(create_matching_router(local_matching_service, require_storage))
    fastapi_app.include_router(create_document_router(local_document_service, require_storage))
    fastapi_app.include_router(create_application_router(local_application_service, require_storage))
    fastapi_app.include_router(
        create_application_tracking_router(local_application_tracking_service, require_storage)
    )
    fastapi_app.include_router(
        create_career_agent_router(local_career_agent_service, require_storage)
    )
    fastapi_app.include_router(
        create_communications_router(local_communications_service, require_storage)
    )
    fastapi_app.include_router(
        create_licensing_router(local_licensing_service, require_storage, require_session)
    )
    fastapi_app.include_router(
        create_extension_router(
            get_job_repository, get_extension_assist, require_storage
        )
    )
    fastapi_app.include_router(create_quest_router(get_quest_service, require_storage))
    fastapi_app.include_router(
        create_burst_queue_router(lambda: BurstQueueService(get_repository()), require_storage)
    )
    fastapi_app.include_router(
        create_mock_interview_router(
            lambda: MockInterviewService(get_repository()),
            require_storage,
            lambda: MockInterviewTtsService(
                MockInterviewService(get_repository()),
                fallback_client=build_optional_elevenlabs_client(get_settings()),
                model_id=get_settings().elevenlabs_model_id,
            ),
            lambda: MockInterviewCallService(
                MockInterviewService(get_repository()),
                fallback_client=build_optional_vonage_client(get_settings()),
            ),
        )
    )
    fastapi_app.include_router(create_voice_router(local_voice_briefing_service, require_storage))
    fastapi_app.include_router(
        create_voice_delivery_router(local_voice_delivery_service, require_storage)
    )
    fastapi_app.include_router(create_ollama_runtime_router(local_ollama_runtime, require_session))
    fastapi_app.include_router(
        create_storage_router(get_storage, require_session, require_storage)
    )
    fastapi_app.include_router(
        create_system_router(get_storage, require_session, require_storage)
    )

    @fastapi_app.exception_handler(NotFoundError)
    async def not_found_handler(_request, exception: NotFoundError):
        return _error_response(status.HTTP_404_NOT_FOUND, "not_found", str(exception))

    @fastapi_app.exception_handler(DuplicateResumeError)
    async def duplicate_handler(_request, exception: DuplicateResumeError):
        return _error_response(status.HTTP_409_CONFLICT, "duplicate_resume", str(exception))

    @fastapi_app.exception_handler(ResumeValidationError)
    async def resume_validation_handler(_request, exception: ResumeValidationError):
        return _error_response(status.HTTP_422_UNPROCESSABLE_ENTITY, "invalid_resume", str(exception))

    @fastapi_app.exception_handler(StorageLockedError)
    async def locked_handler(_request, _exception: StorageLockedError):
        return _error_response(status.HTTP_423_LOCKED, "storage_locked", "Encrypted storage is locked")

    @fastapi_app.exception_handler(AdapterError)
    async def adapter_handler(_request, exception: AdapterError):
        return _error_response(status.HTTP_503_SERVICE_UNAVAILABLE, "source_unavailable", str(exception))

    @fastapi_app.get("/api/status")
    async def system_status(_: Annotated[None, Depends(require_session)]):
        active_ollama = get_ollama()
        active_storage = get_storage()
        active_settings = get_settings()
        available = await active_ollama.available()
        models = await active_ollama.models() if available else []
        memory = psutil.virtual_memory()
        blockers = []
        if not active_storage.unlocked:
            blockers.append("encrypted storage locked")
        if not available:
            blockers.append("Ollama unavailable")
        missing = [model for model in ("qwen3:1.7b", "nomic-embed-text:latest") if model not in models]
        if missing:
            blockers.append("missing models: " + ", ".join(missing))
        return {
            "backend": "ok",
            "storage": {
                **active_storage.security_status(),
                "vector_backend": "encrypted_blob_numpy",
            },
            "ollama": {"available": available, "models": models, "sequential": True},
            "hardware": {
                "ram_total_gib": round(memory.total / 2**30, 1),
                "ram_available_gib": round(memory.available / 2**30, 1),
            },
            "mode": active_settings.mode,
            "data_dir": str(active_settings.data_dir.expanduser().resolve()),
            "ready": not blockers,
            "blockers": blockers,
        }

    class StorageUnlockRequest(BaseModel):
        model_config = ConfigDict(extra="forbid")
        passphrase: SecretStr | None = None

    @fastapi_app.get("/api/v1/storage/status")
    def storage_status(_: Annotated[None, Depends(require_session)]):
        return get_storage().security_status()

    @fastapi_app.post("/api/v1/storage/lock")
    def lock_storage(_: Annotated[None, Depends(require_session)]):
        get_storage().lock()
        return get_storage().security_status()

    @fastapi_app.post("/api/v1/storage/unlock")
    async def unlock_storage(
        request: Request,
        _: Annotated[None, Depends(require_session)],
    ):
        passphrase = None
        content_type = request.headers.get("content-type", "")
        if "application/json" in content_type:
            raw = await request.body()
            if raw:
                payload = StorageUnlockRequest.model_validate_json(raw)
                if payload.passphrase is not None:
                    passphrase = payload.passphrase.get_secret_value()
        try:
            get_storage().unlock(passphrase)
        except Exception as exc:
            mapped = map_unlock_error(exc)
            if mapped is None:
                raise
            status_code, code, message = mapped
            return JSONResponse(
                status_code=status_code,
                content={"error": {"code": code, "message": message}},
            )
        return get_storage().security_status()

    @fastapi_app.get("/api/v1/profiles")
    def list_profiles(_: Secured):
        return get_repository().list_profiles()

    @fastapi_app.post(
        "/api/v1/profile-drafts/from-resume",
        response_model=ProfileDraftResponse,
    )
    async def draft_profile_from_resume(
        _: Secured,
        document: Annotated[UploadFile, File()],
    ):
        active_settings = get_settings()
        content = await document.read(active_settings.max_resume_bytes + 1)
        parsed = parse_resume(content, document.filename, active_settings.max_resume_bytes)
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

    @fastapi_app.post("/api/v1/profiles", status_code=status.HTTP_201_CREATED)
    def create_profile(profile: ProfileCreate, _: Secured):
        return get_repository().create_profile(profile)

    @fastapi_app.get("/api/v1/profiles/{profile_id}")
    def get_profile(profile_id: str, _: Secured):
        return get_repository().get_profile(profile_id)

    @fastapi_app.patch("/api/v1/profiles/{profile_id}")
    def update_profile(profile_id: str, update: ProfileUpdate, _: Secured):
        return get_repository().update_profile(profile_id, update)

    @fastapi_app.delete("/api/v1/profiles/{profile_id}", status_code=status.HTTP_204_NO_CONTENT)
    def delete_profile(
        profile_id: str,
        _: Secured,
        x_jobn_confirm: str = Header(default=""),
    ):
        require_confirmation(x_jobn_confirm, "delete-profile")
        get_repository().delete_profile(profile_id)
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @fastapi_app.get("/api/v1/profiles/{profile_id}/export")
    def export_profile(profile_id: str, _: Secured):
        return get_repository().export_profile(profile_id)

    @fastapi_app.get("/api/v1/profiles/{profile_id}/preferences")
    def get_preferences(profile_id: str, _: Secured):
        return get_repository().get_preferences(profile_id)

    @fastapi_app.put("/api/v1/profiles/{profile_id}/preferences")
    def put_preferences(profile_id: str, preferences: Preferences, _: Secured):
        return get_repository().put_preferences(profile_id, preferences)

    @fastapi_app.get("/api/v1/profiles/{profile_id}/resumes")
    def list_resumes(profile_id: str, _: Secured):
        return get_repository().list_resumes(profile_id)

    @fastapi_app.post(
        "/api/v1/profiles/{profile_id}/resumes/import",
        status_code=status.HTTP_201_CREATED,
    )
    async def import_resume(
        profile_id: str,
        _: Secured,
        document: Annotated[UploadFile, File()],
    ):
        active_settings = get_settings()
        content = await document.read(active_settings.max_resume_bytes + 1)
        parsed = parse_resume(content, document.filename, active_settings.max_resume_bytes)
        return get_repository().create_resume(
            profile_id,
            parsed.file_name,
            parsed.media_type,
            parsed.sha256,
            content,
            parsed.text,
            parsed.extractable,
        )

    @fastapi_app.get("/api/v1/resumes/{resume_id}")
    def get_resume(resume_id: str, _: Secured):
        return get_repository().get_resume(resume_id)

    @fastapi_app.post("/api/v1/resumes/{resume_id}/activate")
    def activate_resume(resume_id: str, _: Secured):
        return get_repository().activate_resume(resume_id)

    @fastapi_app.delete("/api/v1/resumes/{resume_id}", status_code=status.HTTP_204_NO_CONTENT)
    def delete_resume(
        resume_id: str,
        _: Secured,
        x_jobn_confirm: str = Header(default=""),
    ):
        require_confirmation(x_jobn_confirm, "delete-resume")
        get_repository().delete_resume(resume_id)
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @fastapi_app.post("/api/v1/resumes/{resume_id}/extract", response_model=list[FactResponse])
    async def extract_resume(resume_id: str, request: ExtractRequest, _: Secured):
        active_repository = get_repository()
        active_settings = get_settings()
        resume = active_repository.get_resume(resume_id)
        if not resume.extractable:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY, "resume contains no extractable text"
            )
        if request.use_ai:
            try:
                return await extract_with_ollama(
                    active_repository,
                    get_ollama(),
                    resume.profile_id,
                    resume.id,
                    resume.extracted_text,
                    active_settings.extraction_model,
                )
            except ExtractionError as exception:
                raise HTTPException(
                    status.HTTP_503_SERVICE_UNAVAILABLE, str(exception)
                ) from exception
        return store_deterministic_facts(
            active_repository, resume.profile_id, resume.id, resume.extracted_text
        )

    @fastapi_app.get("/api/v1/profiles/{profile_id}/facts")
    def list_facts(profile_id: str, _: Secured):
        return get_repository().list_facts(profile_id)

    @fastapi_app.post(
        "/api/v1/profiles/{profile_id}/facts",
        status_code=status.HTTP_201_CREATED,
    )
    def create_fact(profile_id: str, fact: FactCreate, _: Secured):
        return get_repository().create_fact(profile_id, fact)

    @fastapi_app.patch("/api/v1/facts/{fact_id}")
    def update_fact(fact_id: str, update: FactUpdate, _: Secured):
        return get_repository().update_fact(fact_id, update)

    @fastapi_app.post("/api/v1/facts/{fact_id}/confirm")
    def confirm_fact(fact_id: str, _: Secured):
        from .models import ReviewState

        return get_repository().set_fact_state(fact_id, ReviewState.confirmed)

    @fastapi_app.post("/api/v1/facts/{fact_id}/reject")
    def reject_fact(fact_id: str, _: Secured):
        from .models import ReviewState

        return get_repository().set_fact_state(fact_id, ReviewState.rejected)

    @fastapi_app.delete("/api/v1/facts/{fact_id}", status_code=status.HTTP_204_NO_CONTENT)
    def delete_fact(
        fact_id: str,
        _: Secured,
        x_jobn_confirm: str = Header(default=""),
    ):
        require_confirmation(x_jobn_confirm, "delete-fact")
        get_repository().delete_fact(fact_id)
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @fastapi_app.get("/api/v1/job-sources")
    def list_job_sources(_: Secured):
        return get_job_repository().list_sources()

    @fastapi_app.get("/api/v1/job-sources/curated")
    def list_curated_job_sources(_: Secured):
        return get_discovery().list_curated_sources()

    @fastapi_app.post("/api/v1/job-sources/starter-pack")
    async def activate_starter_pack_sources(
        _: Secured,
        payload: StarterPackSyncRequest | None = None,
    ):
        req = payload or StarterPackSyncRequest()
        return await get_discovery().activate_starter_pack(
            categories=req.categories,
            sync=req.sync,
        )

    @fastapi_app.get("/api/v1/job-providers")
    def job_providers(_: Secured):
        configured = bool(get_settings().superteam_api_key)
        return JobProviderStatus(superteam_configured=configured)

    @fastapi_app.post("/api/v1/job-sources", status_code=status.HTTP_201_CREATED)
    def create_job_source(
        source: JobSourceCreate,
        _: Secured,
        x_jobn_confirm: str = Header(default=""),
    ):
        if source.source_type in {SourceType.rss, SourceType.atom}:
            try:
                validate_public_feed_url(source.source_identifier)
            except FeedSafetyError as exc:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
        if source.sync_interval_minutes > 0:
            require_confirmation(x_jobn_confirm, "enable-scheduled-sync")
        try:
            return get_job_repository().create_source(source)
        except ValueError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc

    @fastapi_app.patch("/api/v1/job-sources/{source_id}")
    def update_job_source(
        source_id: str,
        update: JobSourceUpdate,
        _: Secured,
        x_jobn_confirm: str = Header(default=""),
    ):
        if update.sync_interval_minutes is not None and update.sync_interval_minutes > 0:
            require_confirmation(x_jobn_confirm, "enable-scheduled-sync")
        try:
            return get_job_repository().update_source(source_id, update)
        except ValueError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc

    @fastapi_app.delete("/api/v1/job-sources/{source_id}", status_code=status.HTTP_204_NO_CONTENT)
    def delete_job_source(source_id: str, _: Secured):
        get_job_repository().delete_source(source_id)
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @fastapi_app.post("/api/v1/job-sources/{source_id}/sync")
    async def sync_job_source(source_id: str, _: Secured):
        return await get_discovery().sync_source(source_id)

    @fastapi_app.post("/api/v1/jobs/discover")
    async def discover_jobs(_: Secured):
        return {"sources": await get_discovery().sync_enabled()}

    @fastapi_app.post("/api/v1/jobs/discover/firecrawl")
    async def discover_jobs_firecrawl(
        request: FirecrawlDiscoverRequest,
        _: Secured,
        x_jobn_confirm: str = Header(default=""),
    ):
        require_confirmation(x_jobn_confirm, "external-search")
        return await get_discovery().firecrawl(
            request.query, request.location, request.remote, request.limit
        )

    @fastapi_app.get("/api/v1/jobs")
    def list_jobs(
        _: Secured,
        text: Annotated[str | None, Query(max_length=300)] = None,
        company: Annotated[str | None, Query(max_length=200)] = None,
        location: Annotated[str | None, Query(max_length=200)] = None,
        country: Annotated[str | None, Query(max_length=100)] = None,
        workplace_type: Annotated[
            str | None, Query(pattern="^(remote|hybrid|onsite|unknown)$")
        ] = None,
        employment_type: Annotated[str | None, Query(max_length=100)] = None,
        source: Annotated[str | None, Query(max_length=30)] = None,
        category: Annotated[JobCategory | None, Query()] = None,
        profile_id: Annotated[str | None, Query(max_length=100)] = None,
        min_compensation: Annotated[float | None, Query(ge=0)] = None,
        freshness_days: Annotated[int | None, Query(ge=0, le=3650)] = None,
        job_status: Annotated[
            str | None, Query(alias="status", pattern="^(open|closed|unknown)$")
        ] = None,
        limit: Annotated[int | None, Query(ge=1, le=100)] = None,
        offset: Annotated[int | None, Query(ge=0)] = None,
    ):
        filters = {
            "text": text,
            "company": company,
            "location": location,
            "country": country,
            "workplace_type": workplace_type,
            "employment_type": employment_type,
            "source": source,
            "category": category,
            "min_compensation": min_compensation,
            "freshness_days": freshness_days,
            "status": job_status,
        }
        repository = get_job_repository()
        if limit is None and offset is None:
            return repository.list_jobs(**filters, profile_id=profile_id)
        page_limit = 50 if limit is None else limit
        page_offset = 0 if offset is None else offset
        items = repository.list_jobs(
            **filters, profile_id=profile_id, limit=page_limit, offset=page_offset
        )
        total = repository.count_jobs(**filters)
        return JobListPage(
            items=items,
            total=total,
            limit=page_limit,
            offset=page_offset,
            has_more=page_offset + len(items) < total,
        )

    @fastapi_app.get("/api/v1/jobs/{job_id}")
    def get_job(
        job_id: str,
        _: Secured,
        profile_id: Annotated[str | None, Query(max_length=100)] = None,
    ):
        return get_job_repository().get_job(job_id, profile_id=profile_id)

    @fastapi_app.get("/api/v1/job-sync-runs")
    def list_job_sync_runs(_: Secured):
        return get_job_repository().list_runs()

    return fastapi_app


def require_confirmation(value: str, expected: str) -> None:
    if not secrets.compare_digest(value, expected):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"explicit confirmation required: X-JOBN-Confirm: {expected}",
        )


def _error_response(status_code: int, code: str, message: str):
    return JSONResponse(
        status_code=status_code, content={"error": {"code": code, "message": message}}
    )


app = create_app()
