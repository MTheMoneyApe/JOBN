"""Domain models for MISSION-17 Personal AI Career Agent."""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class MessageRole(StrEnum):
    user = "user"
    assistant = "assistant"
    system = "system"


class GenerationMode(StrEnum):
    deterministic = "deterministic"
    assisted = "assisted"
    deterministic_fallback = "deterministic_fallback"


class MemoryCategory(StrEnum):
    goal = "goal"
    preference = "preference"
    constraint = "constraint"
    interview = "interview"
    note = "note"
    other = "other"


class GroundedSourceKind(StrEnum):
    profile = "profile"
    fact = "fact"
    skill = "skill"
    job = "job"
    match = "match"
    document = "document"
    application = "application"
    follow_up = "follow_up"
    interview = "interview"
    note = "note"
    memory = "memory"


MAX_THREAD_TITLE_LENGTH = 160
MAX_MESSAGE_LENGTH = 4000
MAX_MEMORY_KEY_LENGTH = 120
MAX_MEMORY_VALUE_LENGTH = 4000
MAX_MEMORY_SOURCE_LENGTH = 80
MAX_GROUNDED_SOURCES = 24
DEFAULT_THREAD_TITLE = "Nueva conversación"

PRIVACY_NOTICE = (
    "Los hilos, mensajes y la memoria de carrera viven cifrados en SQLCipher "
    "en este equipo (127.0.0.1). JOBN no envía estos datos a ningún servicio cloud."
)
HUMAN_BOUNDARY_NOTICE = (
    "JOBN solo usa evidencia local confirmada. Nunca inventa habilidades, experiencia, "
    "métricas u ofertas, y nunca envía candidaturas ni correos. Tú decides cada acción."
)


class GroundedSource(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    source_id: str = Field(min_length=1, max_length=160)
    kind: GroundedSourceKind
    label: str = Field(min_length=1, max_length=240)
    href: str | None = Field(default=None, max_length=160)
    excerpt: str | None = Field(default=None, max_length=400)


class CareerAgentThread(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    id: str
    profile_id: str
    title: str
    created_at: str
    updated_at: str
    message_count: int = 0


class CareerAgentMessage(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    id: str
    thread_id: str
    role: MessageRole
    content: str
    generation_mode: GenerationMode | None = None
    grounded_sources: list[GroundedSource] = Field(default_factory=list)
    created_at: str


class CareerAgentMemory(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    id: str
    profile_id: str
    category: MemoryCategory
    key: str
    value: str
    source: str
    created_at: str
    updated_at: str


class CareerAgentStatus(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    profile_id: str
    runtime_mode: str
    runtime_label: str
    ollama_reachable: bool
    ollama_model_available: bool
    model_name: str
    auto_pull: bool = False
    privacy_notice: str = PRIVACY_NOTICE
    human_boundary_notice: str = HUMAN_BOUNDARY_NOTICE


class CreateThreadRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    title: str | None = Field(default=None, max_length=MAX_THREAD_TITLE_LENGTH)


class UpdateThreadRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    title: str = Field(min_length=1, max_length=MAX_THREAD_TITLE_LENGTH)


class SendMessageRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    content: str = Field(min_length=1, max_length=MAX_MESSAGE_LENGTH)
    use_ai: bool = False


class SendMessageResult(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    thread: CareerAgentThread
    user_message: CareerAgentMessage
    assistant_message: CareerAgentMessage
    runtime_mode: str
    runtime_label: str
    fallback_reason: str | None = None
    human_boundary_notice: str = HUMAN_BOUNDARY_NOTICE


class CreateMemoryRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    category: MemoryCategory
    key: str = Field(min_length=1, max_length=MAX_MEMORY_KEY_LENGTH)
    value: str = Field(min_length=1, max_length=MAX_MEMORY_VALUE_LENGTH)
    source: str = Field(default="user", min_length=1, max_length=MAX_MEMORY_SOURCE_LENGTH)


class UpdateMemoryRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    category: MemoryCategory | None = None
    key: str | None = Field(default=None, min_length=1, max_length=MAX_MEMORY_KEY_LENGTH)
    value: str | None = Field(default=None, min_length=1, max_length=MAX_MEMORY_VALUE_LENGTH)
    source: str | None = Field(default=None, min_length=1, max_length=MAX_MEMORY_SOURCE_LENGTH)
