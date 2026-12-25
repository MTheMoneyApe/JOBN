"""Encrypted SQLCipher repository for MISSION-17 career agent threads, messages, and memories."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any

from pydantic import ValidationError

from .career_agent_models import (
    DEFAULT_THREAD_TITLE,
    CareerAgentMemory,
    CareerAgentMessage,
    CareerAgentThread,
    CreateMemoryRequest,
    CreateThreadRequest,
    GenerationMode,
    GroundedSource,
    MemoryCategory,
    MessageRole,
    UpdateMemoryRequest,
    UpdateThreadRequest,
)
from .career_agent_sanitize import (
    CareerAgentValidationError,
    sanitize_memory_key,
    sanitize_memory_source,
    sanitize_memory_value,
    sanitize_message_content,
    sanitize_thread_title,
)
from .repository import NotFoundError
from .storage import EncryptedStorage


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


class CareerAgentNotFoundError(NotFoundError):
    pass


class CareerAgentThreadNotFoundError(CareerAgentNotFoundError):
    pass


class CareerAgentMemoryNotFoundError(CareerAgentNotFoundError):
    pass


class CareerAgentConflictError(CareerAgentValidationError):
    pass


def _parse_grounded_sources(raw: str | None) -> list[GroundedSource]:
    if not raw:
        return []
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return []
    if not isinstance(payload, list):
        return []
    sources: list[GroundedSource] = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        try:
            sources.append(GroundedSource.model_validate(item))
        except ValidationError:
            continue
    return sources


class CareerAgentRepository:
    def __init__(self, storage: EncryptedStorage):
        self.storage = storage

    def _require_profile(self, conn: Any, profile_id: str) -> None:
        row = conn.execute(
            "SELECT profile_uuid FROM profiles WHERE profile_uuid=?",
            (profile_id,),
        ).fetchone()
        if not row:
            raise NotFoundError(f"Profile {profile_id} not found")

    def _require_thread(self, conn: Any, thread_id: str) -> Any:
        row = conn.execute(
            "SELECT * FROM career_agent_threads WHERE id=?",
            (thread_id,),
        ).fetchone()
        if not row:
            raise CareerAgentThreadNotFoundError(f"Thread {thread_id} not found")
        return row

    def _thread_from_row(self, row: Any, *, message_count: int = 0) -> CareerAgentThread:
        return CareerAgentThread(
            id=row["id"],
            profile_id=row["profile_id"],
            title=row["title"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            message_count=message_count,
        )

    def _message_from_row(self, row: Any) -> CareerAgentMessage:
        mode = row["generation_mode"]
        return CareerAgentMessage(
            id=row["id"],
            thread_id=row["thread_id"],
            role=MessageRole(row["role"]),
            content=row["content"],
            generation_mode=GenerationMode(mode) if mode else None,
            grounded_sources=_parse_grounded_sources(row["grounded_sources_json"]),
            created_at=row["created_at"],
        )

    def _memory_from_row(self, row: Any) -> CareerAgentMemory:
        return CareerAgentMemory(
            id=row["id"],
            profile_id=row["profile_id"],
            category=MemoryCategory(row["category"]),
            key=row["key"],
            value=row["value"],
            source=row["source"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def list_threads(self, profile_id: str) -> list[CareerAgentThread]:
        with self.storage.transaction() as conn:
            self._require_profile(conn, profile_id)
            rows = conn.execute(
                "SELECT t.*, ("
                "SELECT COUNT(*) FROM career_agent_messages m WHERE m.thread_id=t.id"
                ") AS message_count FROM career_agent_threads t "
                "WHERE t.profile_id=? ORDER BY t.updated_at DESC, t.rowid DESC",
                (profile_id,),
            ).fetchall()
        return [
            self._thread_from_row(row, message_count=int(row["message_count"]))
            for row in rows
        ]

    def create_thread(self, profile_id: str, request: CreateThreadRequest) -> CareerAgentThread:
        timestamp = _now_iso()
        thread_id = str(uuid.uuid4())
        title = (
            sanitize_thread_title(request.title)
            if request.title
            else DEFAULT_THREAD_TITLE
        )
        with self.storage.transaction() as conn:
            self._require_profile(conn, profile_id)
            conn.execute(
                "INSERT INTO career_agent_threads(id, profile_id, title, created_at, updated_at) "
                "VALUES(?,?,?,?,?)",
                (thread_id, profile_id, title, timestamp, timestamp),
            )
            stored = conn.execute(
                "SELECT * FROM career_agent_threads WHERE id=?", (thread_id,)
            ).fetchone()
        return self._thread_from_row(stored, message_count=0)

    def get_thread(self, thread_id: str) -> CareerAgentThread:
        with self.storage.transaction() as conn:
            row = self._require_thread(conn, thread_id)
            count = conn.execute(
                "SELECT COUNT(*) AS n FROM career_agent_messages WHERE thread_id=?",
                (thread_id,),
            ).fetchone()["n"]
        return self._thread_from_row(row, message_count=int(count))

    def update_thread(self, thread_id: str, request: UpdateThreadRequest) -> CareerAgentThread:
        timestamp = _now_iso()
        title = sanitize_thread_title(request.title)
        with self.storage.transaction() as conn:
            self._require_thread(conn, thread_id)
            conn.execute(
                "UPDATE career_agent_threads SET title=?, updated_at=? WHERE id=?",
                (title, timestamp, thread_id),
            )
            stored = conn.execute(
                "SELECT * FROM career_agent_threads WHERE id=?", (thread_id,)
            ).fetchone()
            count = conn.execute(
                "SELECT COUNT(*) AS n FROM career_agent_messages WHERE thread_id=?",
                (thread_id,),
            ).fetchone()["n"]
        return self._thread_from_row(stored, message_count=int(count))

    def delete_thread(self, thread_id: str) -> None:
        with self.storage.transaction() as conn:
            self._require_thread(conn, thread_id)
            conn.execute("DELETE FROM career_agent_threads WHERE id=?", (thread_id,))

    def list_messages(self, thread_id: str) -> list[CareerAgentMessage]:
        with self.storage.transaction() as conn:
            self._require_thread(conn, thread_id)
            rows = conn.execute(
                "SELECT * FROM career_agent_messages WHERE thread_id=? "
                "ORDER BY created_at ASC, rowid ASC",
                (thread_id,),
            ).fetchall()
        return [self._message_from_row(row) for row in rows]

    def append_message(
        self,
        thread_id: str,
        *,
        role: MessageRole,
        content: str,
        generation_mode: GenerationMode | None = None,
        grounded_sources: list[GroundedSource] | None = None,
    ) -> CareerAgentMessage:
        timestamp = _now_iso()
        message_id = str(uuid.uuid4())
        cleaned = sanitize_message_content(content)
        sources = grounded_sources or []
        payload = json.dumps(
            [item.model_dump(mode="json") for item in sources],
            ensure_ascii=False,
            separators=(",", ":"),
        )
        with self.storage.transaction() as conn:
            self._require_thread(conn, thread_id)
            conn.execute(
                "INSERT INTO career_agent_messages("
                "id, thread_id, role, content, generation_mode, grounded_sources_json, created_at"
                ") VALUES(?,?,?,?,?,?,?)",
                (
                    message_id,
                    thread_id,
                    role.value,
                    cleaned,
                    generation_mode.value if generation_mode else None,
                    payload,
                    timestamp,
                ),
            )
            conn.execute(
                "UPDATE career_agent_threads SET updated_at=? WHERE id=?",
                (timestamp, thread_id),
            )
            stored = conn.execute(
                "SELECT * FROM career_agent_messages WHERE id=?", (message_id,)
            ).fetchone()
        return self._message_from_row(stored)

    def list_memories(self, profile_id: str) -> list[CareerAgentMemory]:
        with self.storage.transaction() as conn:
            self._require_profile(conn, profile_id)
            rows = conn.execute(
                "SELECT * FROM career_agent_memories WHERE profile_id=? "
                "ORDER BY category ASC, key ASC, rowid ASC",
                (profile_id,),
            ).fetchall()
        return [self._memory_from_row(row) for row in rows]

    def create_memory(self, profile_id: str, request: CreateMemoryRequest) -> CareerAgentMemory:
        timestamp = _now_iso()
        memory_id = str(uuid.uuid4())
        category = request.category.value
        key = sanitize_memory_key(request.key)
        value = sanitize_memory_value(request.value)
        source = sanitize_memory_source(request.source)
        with self.storage.transaction() as conn:
            self._require_profile(conn, profile_id)
            existing = conn.execute(
                "SELECT id FROM career_agent_memories "
                "WHERE profile_id=? AND category=? AND key=?",
                (profile_id, category, key),
            ).fetchone()
            if existing:
                raise CareerAgentConflictError(
                    "A career memory with this category and key already exists."
                )
            conn.execute(
                "INSERT INTO career_agent_memories("
                "id, profile_id, category, key, value, source, created_at, updated_at"
                ") VALUES(?,?,?,?,?,?,?,?)",
                (memory_id, profile_id, category, key, value, source, timestamp, timestamp),
            )
            stored = conn.execute(
                "SELECT * FROM career_agent_memories WHERE id=?", (memory_id,)
            ).fetchone()
        return self._memory_from_row(stored)

    def get_memory(self, memory_id: str) -> CareerAgentMemory:
        with self.storage.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM career_agent_memories WHERE id=?", (memory_id,)
            ).fetchone()
            if not row:
                raise CareerAgentMemoryNotFoundError(f"Memory {memory_id} not found")
        return self._memory_from_row(row)

    def update_memory(self, memory_id: str, request: UpdateMemoryRequest) -> CareerAgentMemory:
        timestamp = _now_iso()
        with self.storage.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM career_agent_memories WHERE id=?", (memory_id,)
            ).fetchone()
            if not row:
                raise CareerAgentMemoryNotFoundError(f"Memory {memory_id} not found")
            category = request.category.value if request.category else row["category"]
            key = sanitize_memory_key(request.key) if request.key is not None else row["key"]
            value = (
                sanitize_memory_value(request.value) if request.value is not None else row["value"]
            )
            source = (
                sanitize_memory_source(request.source)
                if request.source is not None
                else row["source"]
            )
            conflict = conn.execute(
                "SELECT id FROM career_agent_memories "
                "WHERE profile_id=? AND category=? AND key=? AND id!=?",
                (row["profile_id"], category, key, memory_id),
            ).fetchone()
            if conflict:
                raise CareerAgentConflictError(
                    "A career memory with this category and key already exists."
                )
            conn.execute(
                "UPDATE career_agent_memories SET category=?, key=?, value=?, source=?, "
                "updated_at=? WHERE id=?",
                (category, key, value, source, timestamp, memory_id),
            )
            stored = conn.execute(
                "SELECT * FROM career_agent_memories WHERE id=?", (memory_id,)
            ).fetchone()
        return self._memory_from_row(stored)

    def delete_memory(self, memory_id: str) -> None:
        with self.storage.transaction() as conn:
            row = conn.execute(
                "SELECT id FROM career_agent_memories WHERE id=?", (memory_id,)
            ).fetchone()
            if not row:
                raise CareerAgentMemoryNotFoundError(f"Memory {memory_id} not found")
            conn.execute("DELETE FROM career_agent_memories WHERE id=?", (memory_id,))

    def clear_memories(self, profile_id: str) -> int:
        with self.storage.transaction() as conn:
            self._require_profile(conn, profile_id)
            count = conn.execute(
                "SELECT COUNT(*) AS n FROM career_agent_memories WHERE profile_id=?",
                (profile_id,),
            ).fetchone()["n"]
            conn.execute(
                "DELETE FROM career_agent_memories WHERE profile_id=?", (profile_id,)
            )
        return int(count)
