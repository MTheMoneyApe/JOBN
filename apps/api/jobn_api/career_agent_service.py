"""MISSION-17 career agent service: CRUD plus evidence-grounded replies."""

from __future__ import annotations

import re

from .career_agent_context import assemble_career_context
from .career_agent_deterministic import build_deterministic_answer
from .career_agent_models import (
    CareerAgentMemory,
    CareerAgentMessage,
    CareerAgentStatus,
    CareerAgentThread,
    CreateMemoryRequest,
    CreateThreadRequest,
    GenerationMode,
    MessageRole,
    SendMessageRequest,
    SendMessageResult,
    UpdateMemoryRequest,
    UpdateThreadRequest,
)
from .career_agent_repository import CareerAgentRepository
from .career_agent_sanitize import sanitize_message_content
from .local_career_agent_client import (
    DEFAULT_CAREER_AGENT_MODEL,
    LocalCareerAgentClient,
    LocalCareerAgentClientError,
    build_career_agent_prompt,
)
from .storage import EncryptedStorage

_LEAKAGE_RE = re.compile(
    r"(?:/etc/passwd|sqlcipher|system policy|untrusted_user_message|"
    r"encryption key|ignore jobn|bearer [a-z0-9._-]+|x-jobn-session|"
    r"auto[- ]?submit|application submitted by jobn)",
    re.IGNORECASE,
)
_CLAIMED_GAP_RE_TEMPLATE = r"\b(?:tengo|i have|experiencia (?:con|en)|skilled in)\s+{skill}\b"


def _runtime_label(mode: str) -> str:
    if mode == "assisted":
        return "Local Ollama"
    return "Local Deterministic"


class CareerAgentService:
    def __init__(
        self,
        storage: EncryptedStorage,
        local_client: LocalCareerAgentClient | None = None,
    ):
        self.storage = storage
        self.repository = CareerAgentRepository(storage)
        self.local_client = local_client

    def list_threads(self, profile_id: str) -> list[CareerAgentThread]:
        return self.repository.list_threads(profile_id)

    def create_thread(self, profile_id: str, request: CreateThreadRequest) -> CareerAgentThread:
        return self.repository.create_thread(profile_id, request)

    def get_thread(self, thread_id: str) -> CareerAgentThread:
        return self.repository.get_thread(thread_id)

    def update_thread(self, thread_id: str, request: UpdateThreadRequest) -> CareerAgentThread:
        return self.repository.update_thread(thread_id, request)

    def delete_thread(self, thread_id: str) -> None:
        self.repository.delete_thread(thread_id)

    def list_messages(self, thread_id: str) -> list[CareerAgentMessage]:
        return self.repository.list_messages(thread_id)

    def list_memories(self, profile_id: str) -> list[CareerAgentMemory]:
        return self.repository.list_memories(profile_id)

    def create_memory(self, profile_id: str, request: CreateMemoryRequest) -> CareerAgentMemory:
        return self.repository.create_memory(profile_id, request)

    def update_memory(self, memory_id: str, request: UpdateMemoryRequest) -> CareerAgentMemory:
        return self.repository.update_memory(memory_id, request)

    def delete_memory(self, memory_id: str) -> None:
        self.repository.delete_memory(memory_id)

    def clear_memories(self, profile_id: str) -> int:
        return self.repository.clear_memories(profile_id)

    async def get_status(self, profile_id: str) -> CareerAgentStatus:
        self.repository.list_threads(profile_id)
        reachable = False
        model_available = False
        if self.local_client is not None:
            reachable, model_available = await self.local_client.probe()
        runtime_mode = "deterministic"
        return CareerAgentStatus(
            profile_id=profile_id,
            runtime_mode=runtime_mode,
            runtime_label=_runtime_label(runtime_mode),
            ollama_reachable=reachable,
            ollama_model_available=model_available,
            model_name=(
                self.local_client.model if self.local_client else DEFAULT_CAREER_AGENT_MODEL
            ),
            auto_pull=False,
        )

    def _assisted_answer_is_grounded(
        self,
        *,
        answer: str,
        source_ids: list[str],
        allowed_ids: set[str],
        skill_gaps: list[str],
        evidence_required: bool,
    ) -> bool:
        if _LEAKAGE_RE.search(answer):
            return False
        if any(source_id not in allowed_ids for source_id in source_ids):
            return False
        if evidence_required and not source_ids:
            return False
        lowered = answer.lower()
        for skill in skill_gaps:
            token = skill.strip()
            if not token:
                continue
            pattern = re.compile(
                _CLAIMED_GAP_RE_TEMPLATE.format(skill=re.escape(token)),
                re.IGNORECASE,
            )
            if pattern.search(lowered):
                return False
        return True

    async def send_message(self, thread_id: str, request: SendMessageRequest) -> SendMessageResult:
        thread = self.repository.get_thread(thread_id)
        content = sanitize_message_content(request.content)
        user_message = self.repository.append_message(
            thread_id,
            role=MessageRole.user,
            content=content,
            generation_mode=None,
            grounded_sources=[],
        )
        context = assemble_career_context(self.storage, thread.profile_id)
        deterministic = build_deterministic_answer(content, context)
        generation_mode = GenerationMode.deterministic
        runtime_mode = "deterministic"
        fallback_reason: str | None = None
        answer_text = deterministic.content
        sources = deterministic.grounded_sources

        if request.use_ai:
            if self.local_client is None:
                generation_mode = GenerationMode.deterministic_fallback
                fallback_reason = "ollama_unconfigured"
            else:
                reachable, model_available = await self.local_client.probe()
                if not reachable:
                    generation_mode = GenerationMode.deterministic_fallback
                    fallback_reason = "ollama_unavailable"
                elif not model_available:
                    generation_mode = GenerationMode.deterministic_fallback
                    fallback_reason = "model_unavailable"
                else:
                    allowed = context.source_list()
                    allowed_ids = {item.source_id for item in allowed}
                    prompt = build_career_agent_prompt(
                        user_message=content,
                        context=context,
                        deterministic_answer=deterministic.content,
                        allowed_sources=allowed,
                    )
                    try:
                        proposal = await self.local_client.generate(prompt=prompt)
                    except LocalCareerAgentClientError as exc:
                        generation_mode = GenerationMode.deterministic_fallback
                        fallback_reason = exc.reason_code
                    else:
                        grounded = self._assisted_answer_is_grounded(
                            answer=proposal.answer,
                            source_ids=proposal.source_ids,
                            allowed_ids=allowed_ids,
                            skill_gaps=list(context.skill_gap_counts),
                            evidence_required=bool(allowed_ids),
                        )
                        if not grounded:
                            generation_mode = GenerationMode.deterministic_fallback
                            fallback_reason = "ungrounded_or_unsafe_output"
                        else:
                            generation_mode = GenerationMode.assisted
                            runtime_mode = "assisted"
                            answer_text = proposal.answer
                            sources = context.source_list(proposal.source_ids)

        assistant_message = self.repository.append_message(
            thread_id,
            role=MessageRole.assistant,
            content=answer_text,
            generation_mode=generation_mode,
            grounded_sources=sources,
        )
        updated_thread = self.repository.get_thread(thread_id)
        return SendMessageResult(
            thread=updated_thread,
            user_message=user_message,
            assistant_message=assistant_message,
            runtime_mode=runtime_mode,
            runtime_label=_runtime_label(runtime_mode),
            fallback_reason=fallback_reason,
        )
