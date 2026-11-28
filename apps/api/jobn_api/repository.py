import json
import uuid
from datetime import UTC, datetime
from typing import Any

from .models import (
    FactCreate,
    FactResponse,
    FactUpdate,
    Preferences,
    PreferencesResponse,
    ProfileCreate,
    ProfileResponse,
    ProfileUpdate,
    ResumeResponse,
    ReviewState,
)
from .storage import EncryptedStorage


class NotFoundError(LookupError):
    pass


class DuplicateResumeError(ValueError):
    pass


def utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _json(data: Any) -> str:
    if hasattr(data, "model_dump"):
        data = data.model_dump(mode="json")
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


class Repository:
    def __init__(self, storage: EncryptedStorage):
        self.storage = storage

    def create_profile(self, profile: ProfileCreate) -> ProfileResponse:
        profile_id, now = str(uuid.uuid4()), utc_now()
        data = profile.model_dump(mode="json")
        encoded = _json(data)
        with self.storage.transaction() as connection:
            connection.execute(
                "INSERT INTO profiles(payload, profile_uuid, data_json, created_at, updated_at) "
                "VALUES(?,?,?,?,?)",
                (encoded.encode(), profile_id, encoded, now, now),
            )
            self._replace_skills(connection, profile_id, data, now)
        return ProfileResponse(id=profile_id, created_at=now, updated_at=now, **data)

    def list_profiles(self) -> list[ProfileResponse]:
        with self.storage.transaction() as connection:
            rows = connection.execute(
                "SELECT profile_uuid, data_json, created_at, updated_at FROM profiles "
                "WHERE profile_uuid IS NOT NULL ORDER BY created_at"
            ).fetchall()
        return [self._profile(row) for row in rows]

    def get_profile(self, profile_id: str) -> ProfileResponse:
        with self.storage.transaction() as connection:
            row = connection.execute(
                "SELECT profile_uuid, data_json, created_at, updated_at FROM profiles "
                "WHERE profile_uuid=?",
                (profile_id,),
            ).fetchone()
        if row is None:
            raise NotFoundError("Profile not found")
        return self._profile(row)

    def update_profile(self, profile_id: str, update: ProfileUpdate) -> ProfileResponse:
        current = self.get_profile(profile_id)
        data = current.model_dump(mode="json", exclude={"id", "created_at", "updated_at"})
        data.update(update.model_dump(mode="json", exclude_unset=True))
        validated = ProfileCreate.model_validate(data)
        now, encoded = utc_now(), _json(validated)
        with self.storage.transaction() as connection:
            cursor = connection.execute(
                "UPDATE profiles SET payload=?, data_json=?, updated_at=? WHERE profile_uuid=?",
                (encoded.encode(), encoded, now, profile_id),
            )
            if cursor.rowcount != 1:
                raise NotFoundError("Profile not found")
            self._replace_skills(connection, profile_id, validated.model_dump(mode="json"), now)
        return ProfileResponse(
            id=profile_id,
            created_at=current.created_at,
            updated_at=now,
            **validated.model_dump(mode="json"),
        )

    def delete_profile(self, profile_id: str) -> None:
        with self.storage.transaction() as connection:
            cursor = connection.execute("DELETE FROM profiles WHERE profile_uuid=?", (profile_id,))
            if cursor.rowcount != 1:
                raise NotFoundError("Profile not found")

    def get_preferences(self, profile_id: str) -> PreferencesResponse:
        self.get_profile(profile_id)
        with self.storage.transaction() as connection:
            row = connection.execute(
                "SELECT data_json, created_at, updated_at FROM preferences WHERE profile_id=?",
                (profile_id,),
            ).fetchone()
        if row is None:
            now = utc_now()
            return PreferencesResponse(profile_id=profile_id, created_at=now, updated_at=now)
        return PreferencesResponse(
            profile_id=profile_id,
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            **json.loads(row["data_json"]),
        )

    def put_preferences(self, profile_id: str, preferences: Preferences) -> PreferencesResponse:
        self.get_profile(profile_id)
        now, encoded = utc_now(), _json(preferences)
        with self.storage.transaction() as connection:
            existing = connection.execute(
                "SELECT created_at FROM preferences WHERE profile_id=?", (profile_id,)
            ).fetchone()
            created_at = existing["created_at"] if existing else now
            connection.execute(
                "INSERT INTO preferences(profile_id,data_json,created_at,updated_at) VALUES(?,?,?,?) "
                "ON CONFLICT(profile_id) DO UPDATE SET data_json=excluded.data_json, "
                "updated_at=excluded.updated_at",
                (profile_id, encoded, created_at, now),
            )
        return PreferencesResponse(
            profile_id=profile_id,
            created_at=created_at,
            updated_at=now,
            **preferences.model_dump(mode="json"),
        )

    def create_resume(
        self,
        profile_id: str,
        file_name: str,
        media_type: str,
        sha256: str,
        original: bytes,
        extracted_text: str,
        extractable: bool,
    ) -> ResumeResponse:
        self.get_profile(profile_id)
        resume_id, now = str(uuid.uuid4()), utc_now()
        with self.storage.transaction() as connection:
            duplicate = connection.execute(
                "SELECT id FROM master_resumes WHERE profile_id=? AND sha256=?",
                (profile_id, sha256),
            ).fetchone()
            if duplicate:
                raise DuplicateResumeError("This resume was already imported")
            active = not connection.execute(
                "SELECT 1 FROM master_resumes WHERE profile_id=? LIMIT 1", (profile_id,)
            ).fetchone()
            connection.execute(
                "INSERT INTO master_resumes(id,profile_id,file_name,media_type,sha256,original,"
                "extracted_text,extractable,is_active,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (
                    resume_id,
                    profile_id,
                    file_name,
                    media_type,
                    sha256,
                    original,
                    extracted_text,
                    int(extractable),
                    int(active),
                    now,
                    now,
                ),
            )
        return self.get_resume(resume_id)

    def list_resumes(self, profile_id: str) -> list[ResumeResponse]:
        self.get_profile(profile_id)
        with self.storage.transaction() as connection:
            rows = connection.execute(
                "SELECT id,profile_id,file_name,media_type,sha256,extracted_text,extractable,"
                "is_active,created_at,updated_at FROM master_resumes WHERE profile_id=? "
                "ORDER BY created_at DESC",
                (profile_id,),
            ).fetchall()
        return [self._resume(row) for row in rows]

    def get_resume(self, resume_id: str) -> ResumeResponse:
        with self.storage.transaction() as connection:
            row = connection.execute(
                "SELECT id,profile_id,file_name,media_type,sha256,extracted_text,extractable,"
                "is_active,created_at,updated_at FROM master_resumes WHERE id=?",
                (resume_id,),
            ).fetchone()
        if row is None:
            raise NotFoundError("Resume not found")
        return self._resume(row)

    def activate_resume(self, resume_id: str) -> ResumeResponse:
        resume = self.get_resume(resume_id)
        now = utc_now()
        with self.storage.transaction() as connection:
            connection.execute(
                "UPDATE master_resumes SET is_active=0,updated_at=? WHERE profile_id=?",
                (now, resume.profile_id),
            )
            connection.execute(
                "UPDATE master_resumes SET is_active=1,updated_at=? WHERE id=?", (now, resume_id)
            )
        return self.get_resume(resume_id)

    def delete_resume(self, resume_id: str) -> None:
        with self.storage.transaction() as connection:
            cursor = connection.execute("DELETE FROM master_resumes WHERE id=?", (resume_id,))
            if cursor.rowcount != 1:
                raise NotFoundError("Resume not found")

    def create_fact(
        self,
        profile_id: str,
        fact: FactCreate,
        *,
        extraction_method: str = "manual",
        source_resume_id: str | None = None,
        source_content_hash: str | None = None,
    ) -> FactResponse:
        self.get_profile(profile_id)
        fact_id, now = str(uuid.uuid4()), utc_now()
        with self.storage.transaction() as connection:
            connection.execute(
                "INSERT INTO resume_facts(id,profile_id,fact_type,value_json,source_resume_id,"
                "source_excerpt,source_locator,source_content_hash,extraction_method,review_state,"
                "created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    fact_id,
                    profile_id,
                    fact.fact_type,
                    _json(fact.value),
                    source_resume_id,
                    fact.source_excerpt,
                    fact.source_locator,
                    source_content_hash,
                    extraction_method,
                    ReviewState.pending,
                    now,
                    now,
                ),
            )
        return self.get_fact(fact_id)

    def list_facts(self, profile_id: str) -> list[FactResponse]:
        self.get_profile(profile_id)
        with self.storage.transaction() as connection:
            rows = connection.execute(
                "SELECT * FROM resume_facts WHERE profile_id=? ORDER BY created_at", (profile_id,)
            ).fetchall()
        return [self._fact(row) for row in rows]

    def get_fact(self, fact_id: str) -> FactResponse:
        with self.storage.transaction() as connection:
            row = connection.execute("SELECT * FROM resume_facts WHERE id=?", (fact_id,)).fetchone()
        if row is None:
            raise NotFoundError("Professional fact not found")
        return self._fact(row)

    def update_fact(self, fact_id: str, update: FactUpdate) -> FactResponse:
        current = self.get_fact(fact_id)
        changes = update.model_dump(exclude_unset=True)
        value = changes.get("value") if changes.get("value") is not None else current.value
        excerpt = changes.get("source_excerpt", current.source_excerpt)
        locator = changes.get("source_locator", current.source_locator)
        now = utc_now()
        with self.storage.transaction() as connection:
            connection.execute(
                "UPDATE resume_facts SET value_json=?,source_excerpt=?,source_locator=?,"
                "review_state='pending',updated_at=? WHERE id=?",
                (_json(value), excerpt, locator, now, fact_id),
            )
        return self.get_fact(fact_id)

    def set_fact_state(self, fact_id: str, state: ReviewState) -> FactResponse:
        self.get_fact(fact_id)
        with self.storage.transaction() as connection:
            connection.execute(
                "UPDATE resume_facts SET review_state=?,updated_at=? WHERE id=?",
                (state, utc_now(), fact_id),
            )
        return self.get_fact(fact_id)

    def delete_fact(self, fact_id: str) -> None:
        with self.storage.transaction() as connection:
            cursor = connection.execute("DELETE FROM resume_facts WHERE id=?", (fact_id,))
            if cursor.rowcount != 1:
                raise NotFoundError("Professional fact not found")

    def export_profile(self, profile_id: str) -> dict[str, Any]:
        return {
            "warning": "This export contains plaintext personal data. Store and share it carefully.",
            "profile": self.get_profile(profile_id).model_dump(mode="json"),
            "preferences": self.get_preferences(profile_id).model_dump(mode="json"),
            "resumes": [item.model_dump(mode="json") for item in self.list_resumes(profile_id)],
            "facts": [item.model_dump(mode="json") for item in self.list_facts(profile_id)],
        }

    @staticmethod
    def _replace_skills(connection, profile_id: str, data: dict[str, Any], now: str) -> None:
        connection.execute("DELETE FROM profile_skills WHERE profile_id=?", (profile_id,))
        for kind, field in (
            ("technical", "technical_skills"),
            ("nontechnical", "nontechnical_skills"),
        ):
            for name in data.get(field, []):
                connection.execute(
                    "INSERT INTO profile_skills(id,profile_id,name,kind,created_at) VALUES(?,?,?,?,?)",
                    (str(uuid.uuid4()), profile_id, name, kind, now),
                )

    @staticmethod
    def _profile(row) -> ProfileResponse:
        return ProfileResponse(
            id=row["profile_uuid"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            **json.loads(row["data_json"]),
        )

    @staticmethod
    def _resume(row) -> ResumeResponse:
        return ResumeResponse(
            id=row["id"],
            profile_id=row["profile_id"],
            file_name=row["file_name"],
            media_type=row["media_type"],
            sha256=row["sha256"],
            extracted_text=row["extracted_text"],
            extractable=bool(row["extractable"]),
            is_active=bool(row["is_active"]),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    @staticmethod
    def _fact(row) -> FactResponse:
        return FactResponse(
            id=row["id"],
            profile_id=row["profile_id"],
            fact_type=row["fact_type"],
            value=json.loads(row["value_json"]),
            source_resume_id=row["source_resume_id"],
            source_excerpt=row["source_excerpt"],
            source_locator=row["source_locator"],
            source_content_hash=row["source_content_hash"],
            extraction_method=row["extraction_method"],
            review_state=row["review_state"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )
