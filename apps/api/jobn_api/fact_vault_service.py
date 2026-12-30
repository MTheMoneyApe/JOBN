"""SQLCipher-backed Fact Vault, checkbox traffic-light rules, and deterministic daily quests."""

from __future__ import annotations

import fnmatch
import json
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from .repository import NotFoundError
from .storage import EncryptedStorage


class FactStatus(StrEnum):
    confirmed = "confirmed"
    needs_review = "needs_review"


class FactSource(StrEnum):
    cv = "cv"
    quest = "quest"
    user_edit = "user_edit"


class CheckboxPolicy(StrEnum):
    auto_fill = "auto_fill"
    ask_first = "ask_first"
    never_auto = "never_auto"


class QuestType(StrEnum):
    evidence_metric = "evidence_metric"
    checkbox_pref = "checkbox_pref"
    salary_bounds = "salary_bounds"
    objection_drill = "objection_drill"
    availability_notice = "availability_notice"


class QuestStatus(StrEnum):
    pending = "pending"
    completed = "completed"
    skipped = "skipped"


class QuestInputKind(StrEnum):
    text = "text"
    boolean = "boolean"
    select = "select"


class ProfileFactPublic(BaseModel):
    id: str
    profile_id: str
    fact_key: str
    fact_value: str
    status: FactStatus
    source: FactSource
    category: str
    created_at: str
    updated_at: str


class UpsertFactRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    fact_value: str = Field(min_length=1, max_length=2000)
    status: FactStatus = FactStatus.confirmed
    source: FactSource = FactSource.user_edit
    category: str = Field(default="general", min_length=1, max_length=64)


class CheckboxRulePublic(BaseModel):
    id: str
    profile_id: str
    field_pattern: str
    policy: CheckboxPolicy
    default_value: str | None = None
    fact_key: str | None = None
    label: str | None = None
    created_at: str
    updated_at: str


class UpsertCheckboxRuleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    policy: CheckboxPolicy
    default_value: str | None = Field(default=None, max_length=64)
    fact_key: str | None = Field(default=None, max_length=128)
    label: str | None = Field(default=None, max_length=200)


class DailyQuestPublic(BaseModel):
    id: str
    profile_id: str
    quest_date: str
    quest_type: QuestType
    fact_key: str
    title_es: str
    title_en: str
    prompt_es: str
    prompt_en: str
    input_kind: QuestInputKind
    xp_reward: int
    status: QuestStatus
    answer_value: str | None = None
    completed_at: str | None = None
    created_at: str
    updated_at: str


class QuestStatsPublic(BaseModel):
    profile_id: str
    total_xp: int
    streak_days: int
    completed_count: int
    last_completed_date: str | None = None
    updated_at: str


class TodayQuestsResponse(BaseModel):
    quest_date: str
    stats: QuestStatsPublic
    quests: list[DailyQuestPublic]


class CompleteQuestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    answer_value: str = Field(min_length=1, max_length=2000)
    checkbox_policy: CheckboxPolicy | None = None


class CompleteQuestResponse(BaseModel):
    quest: DailyQuestPublic
    fact: ProfileFactPublic
    stats: QuestStatsPublic


@dataclass(frozen=True)
class CheckboxEvaluation:
    policy: CheckboxPolicy
    suggested_value: str | None
    matched_pattern: str | None
    reason: str


_KEY_RE = re.compile(r"\A[a-z0-9][a-z0-9_.*:-]{0,127}\Z")
_METRIC_RE = re.compile(
    r"\b\d+(?:\.\d+)?\s*(?:%|k\b|m\b|\+|x\b|users|clients|deals|projects)",
    re.IGNORECASE,
)

# Safe default checkbox rules seeded per profile.
# Sensitive/consequential controls NEVER start as auto_fill.
DEFAULT_CHECKBOX_RULES: tuple[tuple[str, CheckboxPolicy, str | None, str], ...] = (
    ("visa_sponsorship", CheckboxPolicy.ask_first, "visa_sponsorship", "Visa sponsorship"),
    ("work_auth_*", CheckboxPolicy.ask_first, "work_auth_status", "Work authorization"),
    ("legal_declaration", CheckboxPolicy.never_auto, "legal_declaration", "Legal declaration / attestation"),
    ("relocation", CheckboxPolicy.ask_first, "willing_to_relocate", "Willingness to relocate"),
    ("terms_and_privacy", CheckboxPolicy.never_auto, None, "Terms, privacy & consent"),
    ("remote_only", CheckboxPolicy.ask_first, "remote_preference", "Remote work preference"),
)

_SEMANTIC_PATTERN_HINTS: dict[str, tuple[str, ...]] = {
    "visa_sponsorship": ("visa", "sponsor", "sponsorship", "visado", "patrocinio"),
    "work_auth_*": (
        "work auth",
        "authorized to work",
        "legally authorized",
        "work permit",
        "permiso de trabajo",
        "autorizado para trabajar",
    ),
    "legal_declaration": (
        "certify",
        "declare",
        "declaration",
        "attest",
        "acknowledge",
        "under penalty",
        "background check",
        "criminal",
        "felony",
        "declaro",
        "certifico",
    ),
    "relocation": ("relocat", "reubic", "traslad"),
    "terms_and_privacy": ("privacy", "terms", "gdpr", "consent", "privacidad", "términos"),
    "remote_only": ("remote", "remoto", "teletrabajo"),
}

_NEVER_AUTO_FALLBACK_HINTS: tuple[str, ...] = (
    "eeo",
    "equal employment",
    "gender",
    "race",
    "ethnicity",
    "veteran",
    "disability",
    "discapacidad",
    "certify",
    "declare",
    "attest",
    "under penalty",
    "felony",
    "criminal",
    "privacy policy",
    "terms of service",
)

_ASK_FIRST_FALLBACK_HINTS: tuple[str, ...] = (
    "visa",
    "sponsor",
    "authorized to work",
    "work permit",
    "relocat",
    "salary",
    "compensation",
)


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _today_iso(today: date | None = None) -> str:
    return (today or datetime.now(UTC).date()).isoformat()


def _normalize_key(raw: str, *, field_name: str) -> str:
    cleaned = (raw or "").strip().lower()
    if not _KEY_RE.fullmatch(cleaned):
        raise ValueError(f"Invalid {field_name}: must be lowercase alphanumeric/underscore/wildcard.")
    return cleaned


class FactVaultService:
    def __init__(self, storage: EncryptedStorage) -> None:
        self.storage = storage

    def _conn(self):
        return self.storage.connection

    def _require_profile_row(self, profile_id: str) -> dict:
        row = self._conn().execute(
            "SELECT profile_uuid, data_json FROM profiles WHERE profile_uuid=?",
            (profile_id,),
        ).fetchone()
        if row is None:
            raise NotFoundError(f"Profile '{profile_id}' not found.")
        return {"profile_id": row["profile_uuid"], "data": json.loads(row["data_json"])}

    # ------------------------------------------------------------------
    # Profile Facts CRUD
    # ------------------------------------------------------------------

    def list_facts(self, profile_id: str) -> list[ProfileFactPublic]:
        self._require_profile_row(profile_id)
        rows = self._conn().execute(
            "SELECT * FROM profile_facts WHERE profile_id=? ORDER BY updated_at DESC, fact_key ASC",
            (profile_id,),
        ).fetchall()
        return [self._fact_public(row) for row in rows]

    def upsert_fact(
        self,
        profile_id: str,
        fact_key: str,
        request: UpsertFactRequest,
    ) -> ProfileFactPublic:
        self._require_profile_row(profile_id)
        key = _normalize_key(fact_key, field_name="fact_key")
        now = _now_iso()
        conn = self._conn()
        existing = conn.execute(
            "SELECT id FROM profile_facts WHERE profile_id=? AND fact_key=?",
            (profile_id, key),
        ).fetchone()
        if existing is None:
            fact_id = str(uuid.uuid4())
            conn.execute(
                "INSERT INTO profile_facts("
                "id,profile_id,fact_key,fact_value,status,source,category,created_at,updated_at"
                ") VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    fact_id,
                    profile_id,
                    key,
                    request.fact_value,
                    request.status.value,
                    request.source.value,
                    request.category,
                    now,
                    now,
                ),
            )
        else:
            conn.execute(
                "UPDATE profile_facts SET fact_value=?, status=?, source=?, category=?, updated_at=? "
                "WHERE profile_id=? AND fact_key=?",
                (
                    request.fact_value,
                    request.status.value,
                    request.source.value,
                    request.category,
                    now,
                    profile_id,
                    key,
                ),
            )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM profile_facts WHERE profile_id=? AND fact_key=?",
            (profile_id, key),
        ).fetchone()
        return self._fact_public(row)

    def _get_confirmed_fact_value(self, profile_id: str, fact_key: str) -> str | None:
        row = self._conn().execute(
            "SELECT fact_value FROM profile_facts "
            "WHERE profile_id=? AND fact_key=? AND status='confirmed'",
            (profile_id, fact_key),
        ).fetchone()
        return str(row["fact_value"]) if row is not None else None

    # ------------------------------------------------------------------
    # Checkbox Traffic-Light Rules
    # ------------------------------------------------------------------

    def _ensure_default_checkbox_rules(self, profile_id: str) -> None:
        conn = self._conn()
        now = _now_iso()
        inserted = False
        for pattern, policy, fact_key, label in DEFAULT_CHECKBOX_RULES:
            cursor = conn.execute(
                "INSERT OR IGNORE INTO checkbox_rules("
                "id,profile_id,field_pattern,policy,default_value,fact_key,label,created_at,updated_at"
                ") VALUES(?,?,?,?,?,?,?,?,?)",
                (str(uuid.uuid4()), profile_id, pattern, policy.value, None, fact_key, label, now, now),
            )
            if cursor.rowcount > 0:
                inserted = True
        if inserted:
            conn.commit()

    def list_checkbox_rules(self, profile_id: str) -> list[CheckboxRulePublic]:
        self._require_profile_row(profile_id)
        self._ensure_default_checkbox_rules(profile_id)
        rows = self._conn().execute(
            "SELECT * FROM checkbox_rules WHERE profile_id=? ORDER BY field_pattern ASC",
            (profile_id,),
        ).fetchall()
        return [self._rule_public(row) for row in rows]

    def upsert_checkbox_rule(
        self,
        profile_id: str,
        field_pattern: str,
        request: UpsertCheckboxRuleRequest,
    ) -> CheckboxRulePublic:
        self._require_profile_row(profile_id)
        self._ensure_default_checkbox_rules(profile_id)
        pattern = _normalize_key(field_pattern, field_name="field_pattern")
        fact_key = (
            _normalize_key(request.fact_key, field_name="fact_key")
            if request.fact_key
            else None
        )
        now = _now_iso()
        conn = self._conn()
        existing = conn.execute(
            "SELECT id, fact_key, label FROM checkbox_rules WHERE profile_id=? AND field_pattern=?",
            (profile_id, pattern),
        ).fetchone()
        if existing is None:
            conn.execute(
                "INSERT INTO checkbox_rules("
                "id,profile_id,field_pattern,policy,default_value,fact_key,label,created_at,updated_at"
                ") VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    str(uuid.uuid4()),
                    profile_id,
                    pattern,
                    request.policy.value,
                    request.default_value,
                    fact_key,
                    request.label,
                    now,
                    now,
                ),
            )
        else:
            conn.execute(
                "UPDATE checkbox_rules SET policy=?, default_value=?, fact_key=?, label=?, updated_at=? "
                "WHERE profile_id=? AND field_pattern=?",
                (
                    request.policy.value,
                    request.default_value,
                    fact_key if fact_key is not None else existing["fact_key"],
                    request.label if request.label is not None else existing["label"],
                    now,
                    profile_id,
                    pattern,
                ),
            )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM checkbox_rules WHERE profile_id=? AND field_pattern=?",
            (profile_id, pattern),
        ).fetchone()
        return self._rule_public(row)

    def evaluate_checkbox_field(
        self,
        profile_id: str,
        *,
        label: str,
        name: str | None = None,
    ) -> CheckboxEvaluation:
        """Cross a checkbox/boolean form control against checkbox_rules + profile_facts."""
        self._require_profile_row(profile_id)
        rules = self.list_checkbox_rules(profile_id)
        haystack = f"{label or ''} {name or ''}".casefold().strip()
        normalized_name = (name or "").strip().lower()
        normalized_label_slug = re.sub(r"[^a-z0-9]+", "_", (label or "").casefold()).strip("_")

        matched_rule: CheckboxRulePublic | None = None
        for rule in rules:
            pat = rule.field_pattern.lower()
            if (
                (normalized_name and fnmatch.fnmatchcase(normalized_name, pat))
                or (normalized_label_slug and fnmatch.fnmatchcase(normalized_label_slug, pat))
                or (pat.replace("*", "").strip("_") and pat.replace("*", "").strip("_") in haystack)
            ):
                matched_rule = rule
                break
            hints = _SEMANTIC_PATTERN_HINTS.get(pat, ())
            if any(hint in haystack for hint in hints):
                matched_rule = rule
                break

        if matched_rule is None:
            if any(hint in haystack for hint in _NEVER_AUTO_FALLBACK_HINTS):
                return CheckboxEvaluation(
                    policy=CheckboxPolicy.never_auto,
                    suggested_value=None,
                    matched_pattern=None,
                    reason="Sensitive declaration or legal checkbox. Always answer manually.",
                )
            if any(hint in haystack for hint in _ASK_FIRST_FALLBACK_HINTS):
                return CheckboxEvaluation(
                    policy=CheckboxPolicy.ask_first,
                    suggested_value=None,
                    matched_pattern=None,
                    reason="Consequential checkbox requires your explicit confirmation.",
                )
            return CheckboxEvaluation(
                policy=CheckboxPolicy.ask_first,
                suggested_value=None,
                matched_pattern=None,
                reason="No auto-fill rule configured for this checkbox; ask first.",
            )

        if matched_rule.policy is CheckboxPolicy.never_auto:
            return CheckboxEvaluation(
                policy=CheckboxPolicy.never_auto,
                suggested_value=None,
                matched_pattern=matched_rule.field_pattern,
                reason=f"Rule '{matched_rule.field_pattern}' is set to never_auto.",
            )

        if matched_rule.policy is CheckboxPolicy.ask_first:
            return CheckboxEvaluation(
                policy=CheckboxPolicy.ask_first,
                suggested_value=None,
                matched_pattern=matched_rule.field_pattern,
                reason=f"Rule '{matched_rule.field_pattern}' requires asking before filling.",
            )

        # policy == auto_fill: resolve value ONLY from confirmed profile_facts or rule.default_value
        suggested: str | None = None
        if matched_rule.fact_key:
            suggested = self._get_confirmed_fact_value(profile_id, matched_rule.fact_key)
        if suggested is None and matched_rule.default_value:
            suggested = matched_rule.default_value

        return CheckboxEvaluation(
            policy=CheckboxPolicy.auto_fill,
            suggested_value=suggested,
            matched_pattern=matched_rule.field_pattern,
            reason=(
                f"Auto-fill rule '{matched_rule.field_pattern}' matched with verified fact."
                if suggested is not None
                else f"Auto-fill rule '{matched_rule.field_pattern}' matched, but no verified value is saved yet."
            ),
        )

    # ------------------------------------------------------------------
    # Deterministic Daily Quests (up to 3/day) + XP / Streak
    # ------------------------------------------------------------------

    def _ensure_stats(self, profile_id: str) -> QuestStatsPublic:
        conn = self._conn()
        row = conn.execute(
            "SELECT * FROM profile_quest_stats WHERE profile_id=?",
            (profile_id,),
        ).fetchone()
        if row is None:
            now = _now_iso()
            conn.execute(
                "INSERT INTO profile_quest_stats("
                "profile_id,total_xp,streak_days,completed_count,last_completed_date,updated_at"
                ") VALUES(?,0,0,0,NULL,?)",
                (profile_id, now),
            )
            conn.commit()
            row = conn.execute(
                "SELECT * FROM profile_quest_stats WHERE profile_id=?",
                (profile_id,),
            ).fetchone()
        return self._stats_public(row)

    def get_today_quests(
        self,
        profile_id: str,
        *,
        today: date | None = None,
    ) -> TodayQuestsResponse:
        profile = self._require_profile_row(profile_id)
        self._ensure_default_checkbox_rules(profile_id)
        quest_date = _today_iso(today)
        conn = self._conn()
        existing = conn.execute(
            "SELECT * FROM daily_quests WHERE profile_id=? AND quest_date=? ORDER BY created_at ASC",
            (profile_id, quest_date),
        ).fetchall()
        if not existing:
            candidates = self._build_deterministic_quests(profile_id, profile["data"])
            now = _now_iso()
            for item in candidates[:3]:
                conn.execute(
                    "INSERT OR IGNORE INTO daily_quests("
                    "id,profile_id,quest_date,quest_type,fact_key,title_es,title_en,"
                    "prompt_es,prompt_en,input_kind,xp_reward,status,answer_value,"
                    "completed_at,created_at,updated_at"
                    ") VALUES(?,?,?,?,?,?,?,?,?,?,?,'pending',NULL,NULL,?,?)",
                    (
                        str(uuid.uuid4()),
                        profile_id,
                        quest_date,
                        item["quest_type"].value,
                        item["fact_key"],
                        item["title_es"],
                        item["title_en"],
                        item["prompt_es"],
                        item["prompt_en"],
                        item["input_kind"].value,
                        item["xp_reward"],
                        now,
                        now,
                    ),
                )
            conn.commit()
            existing = conn.execute(
                "SELECT * FROM daily_quests WHERE profile_id=? AND quest_date=? ORDER BY created_at ASC",
                (profile_id, quest_date),
            ).fetchall()

        stats = self._ensure_stats(profile_id)
        return TodayQuestsResponse(
            quest_date=quest_date,
            stats=stats,
            quests=[self._quest_public(row) for row in existing],
        )

    def _build_deterministic_quests(self, profile_id: str, profile_data: dict) -> list[dict]:
        conn = self._conn()
        known_facts = {
            row["fact_key"]
            for row in conn.execute(
                "SELECT fact_key FROM profile_facts WHERE profile_id=? AND status='confirmed'",
                (profile_id,),
            ).fetchall()
        }
        pref_row = conn.execute(
            "SELECT data_json FROM preferences WHERE profile_id=? LIMIT 1",
            (profile_id,),
        ).fetchone()
        prefs = json.loads(pref_row["data_json"]) if pref_row else {}

        match_rows = conn.execute(
            "SELECT skill_gaps_json FROM job_matches WHERE profile_id=? ORDER BY score DESC LIMIT 5",
            (profile_id,),
        ).fetchall()
        top_gap: str | None = None
        for mrow in match_rows:
            try:
                gaps = json.loads(mrow["skill_gaps_json"] or "[]")
            except json.JSONDecodeError:
                gaps = []
            if gaps and isinstance(gaps[0], str) and gaps[0].strip():
                top_gap = gaps[0].strip()
                break

        work_items = profile_data.get("work_experience") or []
        unquantified_role: str | None = None
        for entry in work_items:
            if not isinstance(entry, dict):
                continue
            desc = str(entry.get("description") or "")
            if not _METRIC_RE.search(desc):
                title = str(entry.get("title") or entry.get("employer") or "").strip()
                if title:
                    unquantified_role = title
                    break

        quests: list[dict] = []

        if "notice_period" not in known_facts and not prefs.get("notice_period"):
            quests.append(
                {
                    "quest_type": QuestType.availability_notice,
                    "fact_key": "notice_period",
                    "title_es": "Confirma tu preaviso o disponibilidad",
                    "title_en": "Confirm your notice period",
                    "prompt_es": "¿En cuánto tiempo podrías incorporarte? (ej. Inmediata, 15 días, 1 mes)",
                    "prompt_en": "How soon could you start? (e.g. Immediate, 2 weeks, 30 days)",
                    "input_kind": QuestInputKind.text,
                    "xp_reward": 20,
                }
            )

        if "salary_expectation" not in known_facts and not prefs.get("salary_min"):
            quests.append(
                {
                    "quest_type": QuestType.salary_bounds,
                    "fact_key": "salary_expectation",
                    "title_es": "Define tu rango salarial objetivo",
                    "title_en": "Set your target salary range",
                    "prompt_es": "Indica tu rango salarial deseado con moneda (ej. 45.000–55.000 EUR/año).",
                    "prompt_en": "Share your target compensation range with currency (e.g. $90k–$110k/yr).",
                    "input_kind": QuestInputKind.text,
                    "xp_reward": 20,
                }
            )

        if "visa_sponsorship" not in known_facts:
            quests.append(
                {
                    "quest_type": QuestType.checkbox_pref,
                    "fact_key": "visa_sponsorship",
                    "title_es": "Preferencia sobre patrocinio de visado",
                    "title_en": "Visa sponsorship preference",
                    "prompt_es": "¿Necesitas patrocinio de visado para trabajar en tus mercados objetivo?",
                    "prompt_en": "Do you require visa sponsorship in your target work markets?",
                    "input_kind": QuestInputKind.boolean,
                    "xp_reward": 20,
                }
            )

        if "top_verified_metric" not in known_facts:
            role_hint_es = f" en {unquantified_role}" if unquantified_role else ""
            role_hint_en = f" at {unquantified_role}" if unquantified_role else ""
            quests.append(
                {
                    "quest_type": QuestType.evidence_metric,
                    "fact_key": "top_verified_metric",
                    "title_es": "Añade una métrica real verificable",
                    "title_en": "Add one verifiable impact metric",
                    "prompt_es": (
                        f"Escribe un logro medible y real{role_hint_es} que quieras guardar como evidencia "
                        "(sin inventar cifras)."
                    ),
                    "prompt_en": (
                        f"Record one real, measurable outcome{role_hint_en} to store as verified evidence "
                        "(never invent numbers)."
                    ),
                    "input_kind": QuestInputKind.text,
                    "xp_reward": 20,
                }
            )

        if "top_skill_gap_story" not in known_facts:
            gap_es = f" sobre {top_gap}" if top_gap else ""
            gap_en = f" around {top_gap}" if top_gap else ""
            quests.append(
                {
                    "quest_type": QuestType.objection_drill,
                    "fact_key": "top_skill_gap_story",
                    "title_es": "Prepara respuesta a una brecha detectada",
                    "title_en": "Prepare an answer for a detected gap",
                    "prompt_es": (
                        f"¿Cómo explicarías con honestidad tu experiencia real o aprendizaje{gap_es}?"
                    ),
                    "prompt_en": (
                        f"How would you honestly explain your real experience or learning plan{gap_en}?"
                    ),
                    "input_kind": QuestInputKind.text,
                    "xp_reward": 20,
                }
            )

        return quests

    def complete_quest(
        self,
        profile_id: str,
        quest_id: str,
        request: CompleteQuestRequest,
        *,
        today: date | None = None,
    ) -> CompleteQuestResponse:
        self._require_profile_row(profile_id)
        conn = self._conn()
        row = conn.execute(
            "SELECT * FROM daily_quests WHERE id=? AND profile_id=?",
            (quest_id, profile_id),
        ).fetchone()
        if row is None:
            raise NotFoundError(f"Quest '{quest_id}' not found for profile '{profile_id}'.")

        already_completed = row["status"] == QuestStatus.completed.value
        now = _now_iso()
        today_str = _today_iso(today)

        # Save confirmed fact into profile_facts
        fact = self.upsert_fact(
            profile_id,
            row["fact_key"],
            UpsertFactRequest(
                fact_value=request.answer_value,
                status=FactStatus.confirmed,
                source=FactSource.quest,
                category=row["quest_type"],
            ),
        )

        # If this is a checkbox preference quest, sync default_value on the rule
        # without ever escalating sensitive rules to auto_fill unless explicitly requested.
        if row["quest_type"] == QuestType.checkbox_pref.value:
            self._ensure_default_checkbox_rules(profile_id)
            rule_row = conn.execute(
                "SELECT field_pattern, policy FROM checkbox_rules "
                "WHERE profile_id=? AND (fact_key=? OR field_pattern=?)",
                (profile_id, row["fact_key"], row["fact_key"]),
            ).fetchone()
            target_pattern = rule_row["field_pattern"] if rule_row else row["fact_key"]
            next_policy = (
                request.checkbox_policy
                if request.checkbox_policy is not None
                else CheckboxPolicy(rule_row["policy"]) if rule_row else CheckboxPolicy.ask_first
            )
            self.upsert_checkbox_rule(
                profile_id,
                target_pattern,
                UpsertCheckboxRuleRequest(
                    policy=next_policy,
                    default_value=request.answer_value,
                    fact_key=row["fact_key"],
                ),
            )

        conn.execute(
            "UPDATE daily_quests SET status=?, answer_value=?, completed_at=?, updated_at=? "
            "WHERE id=? AND profile_id=?",
            (
                QuestStatus.completed.value,
                request.answer_value,
                row["completed_at"] or now,
                now,
                quest_id,
                profile_id,
            ),
        )

        stats = self._ensure_stats(profile_id)
        if not already_completed:
            new_xp = stats.total_xp + int(row["xp_reward"])
            new_completed = stats.completed_count + 1
            yesterday_str = ((today or datetime.now(UTC).date()) - timedelta(days=1)).isoformat()
            if stats.last_completed_date == today_str:
                new_streak = max(1, stats.streak_days)
            elif stats.last_completed_date == yesterday_str:
                new_streak = stats.streak_days + 1
            else:
                new_streak = 1
            conn.execute(
                "UPDATE profile_quest_stats SET total_xp=?, streak_days=?, completed_count=?, "
                "last_completed_date=?, updated_at=? WHERE profile_id=?",
                (new_xp, new_streak, new_completed, today_str, now, profile_id),
            )
        conn.commit()

        updated_quest = conn.execute(
            "SELECT * FROM daily_quests WHERE id=? AND profile_id=?",
            (quest_id, profile_id),
        ).fetchone()
        updated_stats = self._ensure_stats(profile_id)
        return CompleteQuestResponse(
            quest=self._quest_public(updated_quest),
            fact=fact,
            stats=updated_stats,
        )

    def skip_quest(self, profile_id: str, quest_id: str) -> DailyQuestPublic:
        self._require_profile_row(profile_id)
        conn = self._conn()
        row = conn.execute(
            "SELECT * FROM daily_quests WHERE id=? AND profile_id=?",
            (quest_id, profile_id),
        ).fetchone()
        if row is None:
            raise NotFoundError(f"Quest '{quest_id}' not found for profile '{profile_id}'.")
        now = _now_iso()
        conn.execute(
            "UPDATE daily_quests SET status=?, updated_at=? WHERE id=? AND profile_id=?",
            (QuestStatus.skipped.value, now, quest_id, profile_id),
        )
        conn.commit()
        updated = conn.execute(
            "SELECT * FROM daily_quests WHERE id=? AND profile_id=?",
            (quest_id, profile_id),
        ).fetchone()
        return self._quest_public(updated)

    # ------------------------------------------------------------------
    # Row Mappers
    # ------------------------------------------------------------------

    @staticmethod
    def _fact_public(row) -> ProfileFactPublic:
        return ProfileFactPublic(
            id=row["id"],
            profile_id=row["profile_id"],
            fact_key=row["fact_key"],
            fact_value=row["fact_value"],
            status=FactStatus(row["status"]),
            source=FactSource(row["source"]),
            category=row["category"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    @staticmethod
    def _rule_public(row) -> CheckboxRulePublic:
        return CheckboxRulePublic(
            id=row["id"],
            profile_id=row["profile_id"],
            field_pattern=row["field_pattern"],
            policy=CheckboxPolicy(row["policy"]),
            default_value=row["default_value"],
            fact_key=row["fact_key"],
            label=row["label"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    @staticmethod
    def _quest_public(row) -> DailyQuestPublic:
        return DailyQuestPublic(
            id=row["id"],
            profile_id=row["profile_id"],
            quest_date=row["quest_date"],
            quest_type=QuestType(row["quest_type"]),
            fact_key=row["fact_key"],
            title_es=row["title_es"],
            title_en=row["title_en"],
            prompt_es=row["prompt_es"],
            prompt_en=row["prompt_en"],
            input_kind=QuestInputKind(row["input_kind"]),
            xp_reward=int(row["xp_reward"]),
            status=QuestStatus(row["status"]),
            answer_value=row["answer_value"],
            completed_at=row["completed_at"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    @staticmethod
    def _stats_public(row) -> QuestStatsPublic:
        return QuestStatsPublic(
            profile_id=row["profile_id"],
            total_xp=int(row["total_xp"]),
            streak_days=int(row["streak_days"]),
            completed_count=int(row["completed_count"]),
            last_completed_date=row["last_completed_date"],
            updated_at=row["updated_at"],
        )
