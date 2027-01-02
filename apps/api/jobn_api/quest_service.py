"""Deterministic daily quests and checkbox rules. No Ollama dependency."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from .models import FactCreate, FactUpdate, Preferences, ReviewState
from .repository import NotFoundError, Repository
from .storage import EncryptedStorage

CheckboxPolicy = Literal["auto_fill", "ask_first", "never_auto"]
QuestStatus = Literal["pending", "completed", "skipped"]

SAFE_DEFAULT_RULES: dict[str, CheckboxPolicy] = {
    "visa_sponsorship": "ask_first",
    "work_auth": "ask_first",
    "relocation": "ask_first",
    "legal_declaration": "never_auto",
    "diversity_consent": "never_auto",
}
SENSITIVE_PATTERNS = frozenset(SAFE_DEFAULT_RULES)
QUEST_XP = 20
MAX_DAILY_QUESTS = 3
PROMPT_KEYS = {
    "confirm_pending_facts": "profile.quest.confirm_pending_facts",
    "checkbox_pref": "profile.quest.checkbox_pref",
    "salary_bounds": "profile.quest.salary_bounds",
    "availability_notice": "profile.quest.availability_notice",
    "evidence_metric": "profile.quest.evidence_metric",
}


class QuestError(ValueError):
    pass


class QuestConflictError(ValueError):
    pass


class CheckboxRuleResponse(BaseModel):
    id: str
    profile_id: str
    field_pattern: str
    policy: CheckboxPolicy
    default_value: bool | None
    updated_at: datetime


class CheckboxRuleUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    policy: CheckboxPolicy
    default_value: bool | None = None
    confirm_auto_fill: bool = False


class DailyQuestResponse(BaseModel):
    id: str
    profile_id: str
    quest_date: str
    quest_type: str
    prompt_i18n_key: str
    payload: dict[str, Any]
    status: QuestStatus
    xp_reward: int
    completed_at: datetime | None


class QuestsTodayResponse(BaseModel):
    quest_date: str
    quests: list[DailyQuestResponse]
    xp_total: int
    streak_days: int


class QuestCompleteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answer: str | None = Field(default=None, max_length=2000)
    fact_id: str | None = Field(default=None, max_length=80)
    policy: CheckboxPolicy | None = None
    default_value: bool | None = None
    confirm_auto_fill: bool = False


def utc_now() -> str:
    return datetime.now(UTC).isoformat()


def today_utc() -> str:
    return datetime.now(UTC).date().isoformat()


def _bool_or_none(value: Any) -> bool | None:
    if value is None:
        return None
    return bool(value)


class QuestService:
    def __init__(self, storage: EncryptedStorage, repository: Repository):
        self.storage = storage
        self.repository = repository

    def list_checkbox_rules(self, profile_id: str) -> list[CheckboxRuleResponse]:
        self.repository.get_profile(profile_id)
        self._ensure_defaults(profile_id)
        with self.storage.transaction() as connection:
            rows = connection.execute(
                "SELECT * FROM checkbox_rules WHERE profile_id=? ORDER BY field_pattern",
                (profile_id,),
            ).fetchall()
        return [self._rule(row) for row in rows]

    def put_checkbox_rule(
        self, profile_id: str, field_pattern: str, update: CheckboxRuleUpdate
    ) -> CheckboxRuleResponse:
        self.repository.get_profile(profile_id)
        pattern = field_pattern.strip()
        if not pattern or len(pattern) > 100:
            raise QuestError("Checkbox field pattern is invalid")
        self._assert_safe_policy(pattern, update.policy, update.confirm_auto_fill)
        self._ensure_defaults(profile_id)
        now = utc_now()
        stored_default = None if update.default_value is None else int(update.default_value)
        with self.storage.transaction() as connection:
            existing = connection.execute(
                "SELECT id FROM checkbox_rules WHERE profile_id=? AND field_pattern=?",
                (profile_id, pattern),
            ).fetchone()
            rule_id = existing["id"] if existing else str(uuid.uuid4())
            connection.execute(
                "INSERT INTO checkbox_rules(id,profile_id,field_pattern,policy,default_value,"
                "updated_at) VALUES(?,?,?,?,?,?) "
                "ON CONFLICT(profile_id, field_pattern) DO UPDATE SET "
                "policy=excluded.policy, default_value=excluded.default_value, "
                "updated_at=excluded.updated_at",
                (rule_id, profile_id, pattern, update.policy, stored_default, now),
            )
            row = connection.execute(
                "SELECT * FROM checkbox_rules WHERE profile_id=? AND field_pattern=?",
                (profile_id, pattern),
            ).fetchone()
        return self._rule(row)

    def quests_today(self, profile_id: str) -> QuestsTodayResponse:
        self.repository.get_profile(profile_id)
        self._ensure_defaults(profile_id)
        self._ensure_stats(profile_id)
        quest_date = today_utc()
        self._ensure_today_quests(profile_id, quest_date)
        with self.storage.transaction() as connection:
            rows = connection.execute(
                "SELECT * FROM daily_quests WHERE profile_id=? AND quest_date=? "
                "ORDER BY quest_type",
                (profile_id, quest_date),
            ).fetchall()
            stats = connection.execute(
                "SELECT xp_total, streak_days FROM profile_quest_stats WHERE profile_id=?",
                (profile_id,),
            ).fetchone()
        return QuestsTodayResponse(
            quest_date=quest_date,
            quests=[self._quest(row) for row in rows],
            xp_total=int(stats["xp_total"]),
            streak_days=int(stats["streak_days"]),
        )

    def complete_quest(
        self, profile_id: str, quest_id: str, request: QuestCompleteRequest
    ) -> QuestsTodayResponse:
        quest = self._get_quest(profile_id, quest_id)
        if quest.status != "pending":
            raise QuestConflictError("Quest is no longer pending")
        self._apply_completion(profile_id, quest, request)
        now = utc_now()
        with self.storage.transaction() as connection:
            connection.execute(
                "UPDATE daily_quests SET status='completed', completed_at=? "
                "WHERE id=? AND profile_id=? AND status='pending'",
                (now, quest_id, profile_id),
            )
            self._award_xp(connection, profile_id, quest.xp_reward, quest.quest_date)
        return self.quests_today(profile_id)

    def skip_quest(self, profile_id: str, quest_id: str) -> QuestsTodayResponse:
        quest = self._get_quest(profile_id, quest_id)
        if quest.status != "pending":
            raise QuestConflictError("Quest is no longer pending")
        with self.storage.transaction() as connection:
            connection.execute(
                "UPDATE daily_quests SET status='skipped' "
                "WHERE id=? AND profile_id=? AND status='pending'",
                (quest_id, profile_id),
            )
        return self.quests_today(profile_id)

    def _apply_completion(
        self, profile_id: str, quest: DailyQuestResponse, request: QuestCompleteRequest
    ) -> None:
        if quest.quest_type == "confirm_pending_facts":
            self._complete_pending_fact(profile_id, quest, request)
            return
        if quest.quest_type == "checkbox_pref":
            self._complete_checkbox_pref(profile_id, quest, request)
            return
        answer = (request.answer or "").strip()
        if not answer:
            raise QuestError("Quest completion requires an answer")
        fact_type = {
            "salary_bounds": "salary_bounds",
            "availability_notice": "availability_notice",
            "evidence_metric": "evidence_metric",
        }.get(quest.quest_type)
        if fact_type is None:
            raise QuestError("Unsupported quest type")
        created = self.repository.create_fact(
            profile_id,
            FactCreate(fact_type=fact_type, value={"text": answer}, source_excerpt=answer),
            extraction_method="quest",
        )
        self.repository.set_fact_state(created.id, ReviewState.confirmed)
        if quest.quest_type == "salary_bounds":
            self._store_salary(profile_id, answer)
        elif quest.quest_type == "availability_notice":
            self._store_availability(profile_id, answer)

    def _complete_pending_fact(
        self, profile_id: str, quest: DailyQuestResponse, request: QuestCompleteRequest
    ) -> None:
        fact_id = request.fact_id or quest.payload.get("fact_id")
        if fact_id:
            fact = self.repository.get_fact(str(fact_id))
            if fact.profile_id != profile_id:
                raise NotFoundError("Professional fact not found")
            if request.answer:
                self.repository.update_fact(
                    fact.id,
                    FactUpdate(value={"text": request.answer.strip()}),
                )
            self.repository.set_fact_state(fact.id, ReviewState.confirmed)
            return
        answer = (request.answer or "").strip()
        if not answer:
            raise QuestError("Quest completion requires a fact or an answer")
        created = self.repository.create_fact(
            profile_id,
            FactCreate(fact_type="quest_confirmed", value={"text": answer}, source_excerpt=answer),
            extraction_method="quest",
        )
        self.repository.set_fact_state(created.id, ReviewState.confirmed)

    def _complete_checkbox_pref(
        self, profile_id: str, quest: DailyQuestResponse, request: QuestCompleteRequest
    ) -> None:
        pattern = str(quest.payload.get("field_pattern") or "")
        if not pattern:
            raise QuestError("Checkbox quest is missing a field pattern")
        policy = request.policy
        if policy is None:
            raise QuestError("Checkbox quest completion requires a policy")
        self.put_checkbox_rule(
            profile_id,
            pattern,
            CheckboxRuleUpdate(
                policy=policy,
                default_value=request.default_value,
                confirm_auto_fill=request.confirm_auto_fill,
            ),
        )

    def _store_salary(self, profile_id: str, answer: str) -> None:
        digits = "".join(ch for ch in answer if ch.isdigit())
        if not digits:
            return
        current = self.repository.get_preferences(profile_id)
        data = current.model_dump(exclude={"profile_id", "created_at", "updated_at"})
        data["minimum_salary"] = min(int(digits), 1_000_000_000)
        self.repository.put_preferences(profile_id, Preferences(**data))

    def _store_availability(self, profile_id: str, answer: str) -> None:
        current = self.repository.get_preferences(profile_id)
        data = current.model_dump(exclude={"profile_id", "created_at", "updated_at"})
        data["availability"] = answer[:200]
        self.repository.put_preferences(profile_id, Preferences(**data))

    def _ensure_defaults(self, profile_id: str) -> None:
        now = utc_now()
        with self.storage.transaction() as connection:
            for pattern, policy in SAFE_DEFAULT_RULES.items():
                connection.execute(
                    "INSERT OR IGNORE INTO checkbox_rules("
                    "id,profile_id,field_pattern,policy,default_value,updated_at) "
                    "VALUES(?,?,?,?,NULL,?)",
                    (str(uuid.uuid4()), profile_id, pattern, policy, now),
                )

    def _ensure_stats(self, profile_id: str) -> None:
        with self.storage.transaction() as connection:
            connection.execute(
                "INSERT OR IGNORE INTO profile_quest_stats("
                "profile_id,xp_total,streak_days,last_quest_date) VALUES(?,0,0,NULL)",
                (profile_id,),
            )

    def _ensure_today_quests(self, profile_id: str, quest_date: str) -> None:
        with self.storage.transaction() as connection:
            existing = connection.execute(
                "SELECT COUNT(*) AS n FROM daily_quests WHERE profile_id=? AND quest_date=?",
                (profile_id, quest_date),
            ).fetchone()["n"]
        if existing:
            return
        for quest_type, payload in self._select_quests(profile_id):
            with self.storage.transaction() as connection:
                connection.execute(
                    "INSERT OR IGNORE INTO daily_quests("
                    "id,profile_id,quest_date,quest_type,prompt_i18n_key,payload_json,"
                    "status,xp_reward,completed_at) VALUES(?,?,?,?,?,?, 'pending', ?, NULL)",
                    (
                        str(uuid.uuid4()),
                        profile_id,
                        quest_date,
                        quest_type,
                        PROMPT_KEYS[quest_type],
                        json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
                        QUEST_XP,
                    ),
                )

    def _select_quests(self, profile_id: str) -> list[tuple[str, dict[str, Any]]]:
        selected: list[tuple[str, dict[str, Any]]] = []
        facts = self.repository.list_facts(profile_id)
        pending = [fact for fact in facts if fact.review_state == ReviewState.pending]
        if pending:
            fact = pending[0]
            selected.append(
                (
                    "confirm_pending_facts",
                    {"fact_id": fact.id, "fact_type": fact.fact_type},
                )
            )
        rules = {rule.field_pattern: rule for rule in self.list_checkbox_rules(profile_id)}
        for pattern, default_policy in SAFE_DEFAULT_RULES.items():
            rule = rules.get(pattern)
            if rule and rule.policy == default_policy and rule.default_value is None:
                selected.append(("checkbox_pref", {"field_pattern": pattern}))
                break
        preferences = self.repository.get_preferences(profile_id)
        if preferences.minimum_salary is None:
            selected.append(("salary_bounds", {}))
        if preferences.availability is None:
            selected.append(("availability_notice", {}))
        confirmed_types = {
            fact.fact_type for fact in facts if fact.review_state == ReviewState.confirmed
        }
        if "evidence_metric" not in confirmed_types:
            selected.append(("evidence_metric", {}))
        if not selected:
            selected.append(("checkbox_pref", {"field_pattern": "visa_sponsorship"}))
        return selected[:MAX_DAILY_QUESTS]

    def _get_quest(self, profile_id: str, quest_id: str) -> DailyQuestResponse:
        self.repository.get_profile(profile_id)
        with self.storage.transaction() as connection:
            row = connection.execute(
                "SELECT * FROM daily_quests WHERE id=? AND profile_id=?",
                (quest_id, profile_id),
            ).fetchone()
        if row is None:
            raise NotFoundError("Daily quest not found")
        return self._quest(row)

    def _award_xp(self, connection: Any, profile_id: str, xp_reward: int, quest_date: str) -> None:
        stats = connection.execute(
            "SELECT xp_total, streak_days, last_quest_date FROM profile_quest_stats "
            "WHERE profile_id=?",
            (profile_id,),
        ).fetchone()
        last = stats["last_quest_date"]
        streak = int(stats["streak_days"])
        if last == quest_date:
            next_streak = streak
        elif last == (date.fromisoformat(quest_date) - timedelta(days=1)).isoformat():
            next_streak = streak + 1
        else:
            next_streak = 1
        connection.execute(
            "UPDATE profile_quest_stats SET xp_total=?, streak_days=?, last_quest_date=? "
            "WHERE profile_id=?",
            (int(stats["xp_total"]) + xp_reward, next_streak, quest_date, profile_id),
        )

    def _assert_safe_policy(
        self, field_pattern: str, policy: CheckboxPolicy, confirm_auto_fill: bool
    ) -> None:
        if field_pattern in SENSITIVE_PATTERNS and policy == "auto_fill" and not confirm_auto_fill:
            raise QuestError(
                "Sensitive checkbox rules cannot use auto_fill without explicit confirmation"
            )

    def _rule(self, row: Any) -> CheckboxRuleResponse:
        return CheckboxRuleResponse(
            id=row["id"],
            profile_id=row["profile_id"],
            field_pattern=row["field_pattern"],
            policy=row["policy"],
            default_value=_bool_or_none(row["default_value"]),
            updated_at=row["updated_at"],
        )

    def _quest(self, row: Any) -> DailyQuestResponse:
        return DailyQuestResponse(
            id=row["id"],
            profile_id=row["profile_id"],
            quest_date=row["quest_date"],
            quest_type=row["quest_type"],
            prompt_i18n_key=row["prompt_i18n_key"],
            payload=json.loads(row["payload_json"]),
            status=row["status"],
            xp_reward=int(row["xp_reward"]),
            completed_at=row["completed_at"],
        )
