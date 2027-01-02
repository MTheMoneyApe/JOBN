"use client";

import Link from "next/link";
import { FormEvent, useCallback, useEffect, useState } from "react";

import {
  allowedPolicies,
  checkboxRuleBody,
  defaultValueToOption,
  effectivePolicy,
  isSensitivePattern,
  MAX_PATTERN_LENGTH,
  optionToDefaultValue,
  validateCustomPattern,
  type CheckboxPolicy,
} from "../_lib/checkbox-rules";
import {
  classifyFactsError,
  factStateLabelKey,
  filterFacts,
  formatFactValue,
  pickResumeForExtraction,
  valueDraftFromFact,
  valueFromDraft,
  type FactFilter,
  type ResumeFact,
} from "../_lib/facts-vault";
import { bootstrapLocalSession, localFetch } from "../_lib/local-api";
import { type MessageKey } from "../_lib/i18n";
import { unlockStorage } from "../_lib/storage-security";
import { useI18n } from "./app-preferences-provider";
import { StorageUnlockPanel } from "./storage-unlock-panel";

type CheckboxRule = {
  id: string;
  profile_id: string;
  field_pattern: string;
  policy: CheckboxPolicy;
  default_value: boolean | null;
  updated_at: string;
};

type DailyQuest = {
  id: string;
  profile_id: string;
  quest_date: string;
  quest_type: string;
  prompt_i18n_key: string;
  payload: Record<string, string>;
  status: "pending" | "completed" | "skipped";
  xp_reward: number;
  completed_at: string | null;
};

type QuestsToday = {
  quest_date: string;
  quests: DailyQuest[];
  xp_total: number;
  streak_days: number;
};

function questPromptKey(questType: string): MessageKey {
  if (questType === "confirm_pending_facts") return "profile.quest.confirm_pending_facts";
  if (questType === "checkbox_pref") return "profile.quest.checkbox_pref";
  if (questType === "salary_bounds") return "profile.quest.salary_bounds";
  if (questType === "availability_notice") return "profile.quest.availability_notice";
  return "profile.quest.evidence_metric";
}

function policyLabelKey(policy: CheckboxPolicy): MessageKey {
  if (policy === "auto_fill") return "profile.checkboxPolicyAuto";
  if (policy === "never_auto") return "profile.checkboxPolicyNever";
  return "profile.checkboxPolicyAsk";
}

type WorkExperience = {
  employer: string;
  title: string;
  start_date?: string | null;
  end_date?: string | null;
  location?: string | null;
  description?: string | null;
};

type Education = {
  institution: string;
  credential?: string | null;
  field_of_study?: string | null;
  start_date?: string | null;
  end_date?: string | null;
};

type Language = {
  name: string;
  proficiency: "basic" | "conversational" | "professional" | "native";
};

type Profile = {
  id: string;
  name: string;
  email: string;
  phone?: string | null;
  location?: string | null;
  headline?: string | null;
  summary?: string | null;
  work_experience: WorkExperience[];
  education: Education[];
  technical_skills: string[];
  nontechnical_skills: string[];
  languages: Language[];
  professional_links: string[];
  updated_at?: string;
};

type Resume = {
  id: string;
  file_name: string;
  extracted_text: string;
  extractable: boolean;
  is_active: boolean;
};

type Preferences = {
  desired_roles: string[];
  industries: string[];
  countries: string[];
  cities: string[];
  workplace_modes: string[];
  employment_types: string[];
  working_hours?: string | null;
  experience_level?: string | null;
  minimum_salary?: number | null;
  currency?: string | null;
  languages: string[];
  availability?: string | null;
  conventional_jobs: boolean;
  web3_jobs: boolean;
  freelance: boolean;
  excluded_employers: string[];
  excluded_industries: string[];
  mandatory_requirements: string[];
};

type SystemStatus = {
  storage: {
    encrypted: boolean;
    unlocked: boolean;
    mode?: string;
    passphrase_configured?: boolean;
  };
};

type OpenJobSummary = {
  id: string;
};

function messageFrom(value: unknown, fallback: string): string {
  if (typeof value === "object" && value) {
    const data = value as { detail?: unknown; error?: { message?: unknown } };
    if (typeof data.error?.message === "string") return data.error.message;
    if (typeof data.detail === "string") return data.detail;
  }
  return fallback;
}

function splitList(value: string): string[] {
  return value
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean);
}

function splitLinks(value: string): string[] {
  return value
    .split(/[\n,]+/)
    .map((item) => item.trim())
    .filter(Boolean);
}

function splitLines(value: string): string[] {
  return value
    .split(/\r?\n/)
    .map((item) => item.trim())
    .filter(Boolean);
}

function buildPreferencesPayload(
  form: FormData,
  current: Preferences | null,
): Preferences {
  const minimumSalaryRaw = String(form.get("minimum_salary") ?? "").trim();
  const parsedSalary = minimumSalaryRaw ? Number(minimumSalaryRaw) : null;
  return {
    desired_roles: splitList(String(form.get("desired_roles") ?? "")),
    industries: current?.industries ?? [],
    countries: splitList(String(form.get("countries") ?? "")),
    cities: splitList(String(form.get("cities") ?? "")),
    workplace_modes: form.getAll("workplace_modes").map(String),
    employment_types: current?.employment_types ?? [],
    working_hours: current?.working_hours ?? null,
    experience_level: current?.experience_level ?? null,
    minimum_salary:
      parsedSalary !== null && !Number.isNaN(parsedSalary) ? parsedSalary : null,
    currency: String(form.get("currency") ?? "").trim().toUpperCase() || null,
    languages: current?.languages ?? [],
    availability: current?.availability ?? null,
    conventional_jobs: current?.conventional_jobs ?? true,
    web3_jobs: current?.web3_jobs ?? false,
    freelance: current?.freelance ?? false,
    excluded_employers: splitList(String(form.get("excluded_employers") ?? "")),
    excluded_industries: current?.excluded_industries ?? [],
    mandatory_requirements: current?.mandatory_requirements ?? [],
  };
}

export function ProfileEditorPanel() {
  const { t } = useI18n();

  const [token, setToken] = useState("");
  const [system, setSystem] = useState<SystemStatus | null>(null);
  const [profile, setProfile] = useState<Profile | null>(null);
  const [workExperience, setWorkExperience] = useState<WorkExperience[]>([]);
  const [resumes, setResumes] = useState<Resume[]>([]);
  const [facts, setFacts] = useState<ResumeFact[]>([]);
  const [factFilter, setFactFilter] = useState<FactFilter>("all");
  const [editingFactId, setEditingFactId] = useState<string | null>(null);
  const [editDraft, setEditDraft] = useState<Record<string, string>>({});
  const [preferences, setPreferences] = useState<Preferences | null>(null);
  const [checkboxRules, setCheckboxRules] = useState<CheckboxRule[]>([]);
  const [newRulePattern, setNewRulePattern] = useState("");
  const [newRulePolicy, setNewRulePolicy] = useState<CheckboxPolicy>("ask_first");
  const [newRuleDefault, setNewRuleDefault] = useState<boolean | null>(null);
  const [ruleFeedback, setRuleFeedback] = useState({ text: "", failed: false });
  const [questsToday, setQuestsToday] = useState<QuestsToday | null>(null);
  const [questAnswers, setQuestAnswers] = useState<Record<string, string>>({});
  const [questPolicies, setQuestPolicies] = useState<Record<string, CheckboxPolicy>>({});
  const [openJobCount, setOpenJobCount] = useState(0);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [unlockError, setUnlockError] = useState("");

  const request = useCallback(
    async <T,>(
      path: string,
      init: RequestInit = {},
      sessionOverride?: string,
    ): Promise<T> => {
      const activeSession = sessionOverride ?? token;
      const headers = new Headers(init.headers);
      if (activeSession) headers.set("X-JOBN-Session", activeSession);
      if (init.body && !(init.body instanceof FormData)) {
        headers.set("Content-Type", "application/json");
      }
      const response = await localFetch(path, { ...init, headers });
      if (!response.ok) {
        let payload: unknown = null;
        try {
          payload = await response.json();
        } catch {
          /* HTTP status remains explicit. */
        }
        const raw = messageFrom(payload, t("profile.unexpectedError"));
        throw new Error(`${raw} (HTTP ${response.status})`);
      }
      if (response.status === 204) return undefined as T;
      return response.json() as Promise<T>;
    },
    [token, t],
  );

  const loadProfileDetails = useCallback(
    async (profileId: string, sessionOverride?: string) => {
      const [loadedResumes, loadedPreferences, loadedJobs, loadedFacts, loadedRules, loadedQuests] =
        await Promise.all([
          request<Resume[]>(
            `/api/v1/profiles/${profileId}/resumes`,
            {},
            sessionOverride,
          ),
          request<Preferences>(
            `/api/v1/profiles/${profileId}/preferences`,
            {},
            sessionOverride,
          ),
          request<OpenJobSummary[]>(
            "/api/v1/jobs?status=open",
            {},
            sessionOverride,
          ),
          request<ResumeFact[]>(
            `/api/v1/profiles/${profileId}/facts`,
            {},
            sessionOverride,
          ),
          request<CheckboxRule[]>(
            `/api/v1/profiles/${profileId}/checkbox-rules`,
            {},
            sessionOverride,
          ),
          request<QuestsToday>(
            `/api/v1/profiles/${profileId}/quests/today`,
            {},
            sessionOverride,
          ),
        ]);
      setResumes(loadedResumes);
      setPreferences(loadedPreferences);
      setOpenJobCount(Array.isArray(loadedJobs) ? loadedJobs.length : 0);
      setFacts(Array.isArray(loadedFacts) ? loadedFacts : []);
      setCheckboxRules(Array.isArray(loadedRules) ? loadedRules : []);
      setQuestsToday(loadedQuests);
    },
    [request],
  );

  const loadWorkspace = useCallback(
    async (sessionOverride?: string) => {
      const sessionToken = sessionOverride ?? (await bootstrapLocalSession());
      setToken(sessionToken);
      const status = await request<SystemStatus>("/api/status", {}, sessionToken);
      setSystem(status);
      if (!status.storage.unlocked) {
        setProfile(null);
        setWorkExperience([]);
        setResumes([]);
        setFacts([]);
        setCheckboxRules([]);
        setQuestsToday(null);
        setPreferences(null);
        setOpenJobCount(0);
        return;
      }
      const profiles = await request<Profile[]>(
        "/api/v1/profiles",
        {},
        sessionToken,
      );
      if (profiles[0]) {
        setProfile(profiles[0]);
        setWorkExperience(profiles[0].work_experience ?? []);
        await loadProfileDetails(profiles[0].id, sessionToken);
      } else {
        setProfile(null);
        setWorkExperience([]);
        setResumes([]);
        setFacts([]);
        setCheckboxRules([]);
        setQuestsToday(null);
        setPreferences(null);
        setOpenJobCount(0);
      }
    },
    [request, loadProfileDetails],
  );

  useEffect(() => {
    let active = true;
    void (async () => {
      try {
        await loadWorkspace();
      } catch (reason) {
        if (active) {
          setError(
            reason instanceof Error
              ? reason.message
              : t("profile.backendUnavailable"),
          );
        }
      } finally {
        if (active) setLoading(false);
      }
    })();
    return () => {
      active = false;
    };
    // Initial bootstrap only.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await action();
    } catch (reason) {
      setError(
        reason instanceof Error ? reason.message : t("profile.unexpectedError"),
      );
    } finally {
      setBusy(false);
    }
  }

  async function handleUnlock(passphrase?: string) {
    setBusy(true);
    setUnlockError("");
    setError("");
    setNotice("");
    try {
      const activeSession = token || (await bootstrapLocalSession());
      await unlockStorage(activeSession, passphrase);
      await loadWorkspace(activeSession);
      setNotice(t("profile.noticeUnlocked"));
    } catch (reason) {
      setUnlockError(
        reason instanceof Error ? reason.message : t("profile.unexpectedError"),
      );
    } finally {
      setBusy(false);
    }
  }

  function updateExperience(index: number, patch: Partial<WorkExperience>) {
    setWorkExperience((current) =>
      current.map((item, idx) => (idx === index ? { ...item, ...patch } : item)),
    );
  }

  function addExperience() {
    setWorkExperience((current) => [
      ...current,
      {
        title: "",
        employer: "",
        start_date: null,
        end_date: null,
        location: null,
        description: null,
      },
    ]);
  }

  function removeExperience(index: number) {
    setWorkExperience((current) => current.filter((_, idx) => idx !== index));
  }

  async function saveProfile(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!profile) return;
    const form = new FormData(event.currentTarget);
    const sanitizedExperience = workExperience
      .map((item) => ({
        title: item.title.trim(),
        employer: item.employer.trim(),
        start_date: item.start_date?.trim() || null,
        end_date: item.end_date?.trim() || null,
        location: item.location?.trim() || null,
        description: item.description?.trim() || null,
      }))
      .filter((item) => item.title.length > 0 && item.employer.length > 0);

    await run(async () => {
      const updated = await request<Profile>(`/api/v1/profiles/${profile.id}`, {
        method: "PATCH",
        body: JSON.stringify({
          name: String(form.get("name") ?? ""),
          email: String(form.get("email") ?? ""),
          phone: String(form.get("phone") ?? "") || null,
          location: String(form.get("location") ?? "") || null,
          headline: String(form.get("headline") ?? "") || null,
          summary: String(form.get("summary") ?? "") || null,
          work_experience: sanitizedExperience,
          technical_skills: splitLines(
            String(form.get("technical_skills") ?? ""),
          ),
          nontechnical_skills: splitLines(
            String(form.get("nontechnical_skills") ?? ""),
          ),
          professional_links: splitLinks(
            String(form.get("professional_links") ?? ""),
          ),
        }),
      });
      setProfile(updated);
      setWorkExperience(updated.work_experience ?? []);
      await loadProfileDetails(updated.id);
      setNotice(t("profile.noticeProfileSaved"));
    });
  }

  async function savePreferences(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!profile) return;
    const form = new FormData(event.currentTarget);
    const payload = buildPreferencesPayload(form, preferences);

    await run(async () => {
      const saved = await request<Preferences>(
        `/api/v1/profiles/${profile.id}/preferences`,
        {
          method: "PUT",
          body: JSON.stringify(payload),
        },
      );
      setPreferences(saved);
      let matchesRecalculated = false;
      if (openJobCount > 0) {
        try {
          await request(`/api/v1/profiles/${profile.id}/matches/refresh`, {
            method: "POST",
          });
          matchesRecalculated = true;
        } catch {
          /* Matching refresh failure should not block saving preferences. */
        }
      }
      await loadProfileDetails(profile.id);
      setNotice(
        matchesRecalculated
          ? t("profile.noticePrefsSavedRefreshed")
          : t("profile.noticePrefsSaved"),
      );
    });
  }

  async function refreshMatchesNow() {
    if (!profile) return;
    await run(async () => {
      await request(`/api/v1/profiles/${profile.id}/matches/refresh`, {
        method: "POST",
      });
      setNotice(t("profile.noticeMatchesRefreshed"));
    });
  }

  async function importAdditionalResume(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!profile) return;
    const formElement = event.currentTarget;
    const form = new FormData(formElement);
    const file = form.get("document");
    if (!(file instanceof File) || file.size === 0) {
      setError(t("profile.resumeInvalidFile"));
      return;
    }
    await run(async () => {
      const body = new FormData();
      body.set("document", file);
      const imported = await request<Resume>(`/api/v1/profiles/${profile.id}/resumes/import`, {
        method: "POST",
        body,
      });
      let noticeKey: "profile.noticeResumeImported" | "profile.noticeResumeImportedExtracted" | "profile.noticeResumeImportedNoFacts" =
        "profile.noticeResumeImported";
      if (imported.extractable) {
        try {
          await request(`/api/v1/resumes/${imported.id}/extract`, {
            method: "POST",
            body: JSON.stringify({ use_ai: false }),
          });
          noticeKey = "profile.noticeResumeImportedExtracted";
        } catch (reason) {
          await loadProfileDetails(profile.id);
          formElement.reset();
          throw reason instanceof Error
            ? new Error(factsErrorMessage(reason.message))
            : new Error(t("profile.factsExtractError"));
        }
      } else {
        noticeKey = "profile.noticeResumeImportedNoFacts";
      }
      await loadProfileDetails(profile.id);
      formElement.reset();
      setNotice(t(noticeKey));
    });
  }

  function factsErrorMessage(message: string): string {
    const kind = classifyFactsError(message);
    if (kind === "locked") return t("profile.factsLocked");
    if (kind === "unextractable") return t("profile.factsNoExtractable");
    return message || t("profile.factsExtractError");
  }

  async function reextractFacts() {
    if (!profile) return;
    const resume = pickResumeForExtraction(resumes);
    if (!resume) {
      setError(resumes.length === 0 ? t("profile.factsNoResume") : t("profile.factsNoExtractable"));
      return;
    }
    await run(async () => {
      try {
        const extracted = await request<ResumeFact[]>(`/api/v1/resumes/${resume.id}/extract`, {
          method: "POST",
          body: JSON.stringify({ use_ai: false }),
        });
        await loadProfileDetails(profile.id);
        setNotice(
          t("profile.noticeFactsExtracted", {
            count: Array.isArray(extracted) ? extracted.length : 0,
          }),
        );
      } catch (reason) {
        throw reason instanceof Error
          ? new Error(factsErrorMessage(reason.message))
          : new Error(t("profile.factsExtractError"));
      }
    });
  }

  async function confirmFact(fact: ResumeFact) {
    if (!profile) return;
    await run(async () => {
      const updated = await request<ResumeFact>(`/api/v1/facts/${fact.id}/confirm`, {
        method: "POST",
      });
      setFacts((current) => current.map((item) => (item.id === updated.id ? updated : item)));
      setNotice(t("profile.noticeFactConfirmed"));
    });
  }

  async function rejectFact(fact: ResumeFact) {
    if (!profile) return;
    await run(async () => {
      const updated = await request<ResumeFact>(`/api/v1/facts/${fact.id}/reject`, {
        method: "POST",
      });
      setFacts((current) => current.map((item) => (item.id === updated.id ? updated : item)));
      setNotice(t("profile.noticeFactRejected"));
    });
  }

  async function returnFactToPending(fact: ResumeFact) {
    if (!profile) return;
    await run(async () => {
      const updated = await request<ResumeFact>(`/api/v1/facts/${fact.id}`, {
        method: "PATCH",
        body: JSON.stringify({ value: fact.value }),
      });
      setFacts((current) => current.map((item) => (item.id === updated.id ? updated : item)));
      setEditingFactId(null);
      setNotice(t("profile.noticeFactUpdated"));
    });
  }

  async function saveFactEdit(fact: ResumeFact) {
    if (!profile) return;
    await run(async () => {
      const updated = await request<ResumeFact>(`/api/v1/facts/${fact.id}`, {
        method: "PATCH",
        body: JSON.stringify({ value: valueFromDraft(editDraft) }),
      });
      setFacts((current) => current.map((item) => (item.id === updated.id ? updated : item)));
      setEditingFactId(null);
      setNotice(t("profile.noticeFactUpdated"));
    });
  }

  async function addManualFact(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!profile) return;
    const formElement = event.currentTarget;
    const form = new FormData(formElement);
    const factType = String(form.get("fact_type") ?? "").trim();
    const factValue = String(form.get("fact_value") ?? "").trim();
    if (!factType || !factValue) return;
    await run(async () => {
      const created = await request<ResumeFact>(`/api/v1/profiles/${profile.id}/facts`, {
        method: "POST",
        body: JSON.stringify({
          fact_type: factType,
          value: { text: factValue },
        }),
      });
      setFacts((current) => [...current, created]);
      formElement.reset();
      setNotice(t("profile.noticeFactCreated"));
    });
  }

  async function completeQuest(quest: DailyQuest) {
    if (!profile) return;
    await run(async () => {
      const body =
        quest.quest_type === "checkbox_pref"
          ? {
              ...checkboxRuleBody(
                quest.payload.field_pattern ?? "",
                questPolicies[quest.id] ?? "ask_first",
                checkboxRules.find(
                  (rule) => rule.field_pattern === quest.payload.field_pattern,
                )?.default_value ?? null,
              ),
            }
          : {
              answer: questAnswers[quest.id] ?? "",
              fact_id: quest.payload.fact_id,
            };
      const updated = await request<QuestsToday>(
        `/api/v1/profiles/${profile.id}/quests/${quest.id}/complete`,
        { method: "POST", body: JSON.stringify(body) },
      );
      setQuestsToday(updated);
      const [loadedFacts, loadedRules] = await Promise.all([
        request<ResumeFact[]>(`/api/v1/profiles/${profile.id}/facts`),
        request<CheckboxRule[]>(`/api/v1/profiles/${profile.id}/checkbox-rules`),
      ]);
      setFacts(loadedFacts);
      setCheckboxRules(loadedRules);
      setNotice(t("profile.noticeQuestCompleted"));
    });
  }

  async function skipQuest(quest: DailyQuest) {
    if (!profile) return;
    await run(async () => {
      const updated = await request<QuestsToday>(
        `/api/v1/profiles/${profile.id}/quests/${quest.id}/skip`,
        { method: "POST" },
      );
      setQuestsToday(updated);
      setNotice(t("profile.noticeQuestSkipped"));
    });
  }

  async function putCheckboxRule(
    pattern: string,
    policy: CheckboxPolicy,
    defaultValue: boolean | null,
    successKey: MessageKey,
  ): Promise<boolean> {
    if (!profile) return false;
    let saved = false;
    setRuleFeedback({ text: "", failed: false });
    await run(async () => {
      try {
        const updated = await request<CheckboxRule>(
          `/api/v1/profiles/${profile.id}/checkbox-rules/${encodeURIComponent(pattern)}`,
          {
            method: "PUT",
            body: JSON.stringify(checkboxRuleBody(pattern, policy, defaultValue)),
          },
        );
        setCheckboxRules((current) =>
          current.some((item) => item.id === updated.id)
            ? current.map((item) => (item.id === updated.id ? updated : item))
            : [...current, updated].sort((x, y) =>
                x.field_pattern < y.field_pattern ? -1 : 1,
              ),
        );
        setRuleFeedback({ text: t(successKey), failed: false });
        saved = true;
      } catch (reason) {
        setRuleFeedback({
          text: reason instanceof Error ? reason.message : t("profile.unexpectedError"),
          failed: true,
        });
      }
    });
    return saved;
  }

  async function addCheckboxRule(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const problem = validateCustomPattern(
      newRulePattern,
      checkboxRules.map((rule) => rule.field_pattern),
    );
    if (problem) {
      setRuleFeedback({
        text: t(
          problem === "duplicate"
            ? "profile.checkboxPatternDuplicate"
            : "profile.checkboxPatternInvalid",
        ),
        failed: true,
      });
      return;
    }
    const saved = await putCheckboxRule(
      newRulePattern.trim(),
      newRulePolicy,
      newRuleDefault,
      "profile.noticeCheckboxAdded",
    );
    if (saved) {
      setNewRulePattern("");
      setNewRulePolicy("ask_first");
      setNewRuleDefault(null);
    }
  }

  function policyOptions(pattern: string) {
    return allowedPolicies(pattern).map((policy) => (
      <option key={policy} value={policy}>
        {t(policyLabelKey(policy))}
      </option>
    ));
  }

  const defaultValueOptions = (
    <>
      <option value="">{t("profile.checkboxDefaultNone")}</option>
      <option value="true">{t("profile.checkboxDefaultYes")}</option>
      <option value="false">{t("profile.checkboxDefaultNo")}</option>
    </>
  );

  async function exportProfile() {
    if (!profile) return;
    await run(async () => {
      const data = await request<Record<string, unknown>>(
        `/api/v1/profiles/${profile.id}/export`,
      );
      const url = URL.createObjectURL(
        new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }),
      );
      const link = document.createElement("a");
      link.href = url;
      link.download = "jobn-profile-export.json";
      link.click();
      URL.revokeObjectURL(url);
      setNotice(t("profile.noticeExported"));
    });
  }

  async function deleteProfile() {
    if (!profile || !window.confirm(t("profile.deleteConfirm"))) return;
    await run(async () => {
      await request(`/api/v1/profiles/${profile.id}`, {
        method: "DELETE",
        headers: { "X-JOBN-Confirm": "delete-profile" },
      });
      setProfile(null);
      setResumes([]);
      setFacts([]);
      setCheckboxRules([]);
      setQuestsToday(null);
      setPreferences(null);
      setNotice(t("profile.noticeDeleted"));
    });
  }

  const storageLocked = system ? !system.storage.unlocked : false;

  return (
    <>
      <div className="announcer" role="status" aria-live="polite">
        {notice}
      </div>

      {error ? (
        <div className="error-banner" role="alert">
          <strong>{t("profile.errorPrefix")}</strong> {error}
        </div>
      ) : null}

      {busy ? (
        <progress
          className="busy-progress"
          aria-label={t("profile.busyProgress")}
        />
      ) : null}

      {loading ? (
        <section className="panel" aria-labelledby="profile-loading-title">
          <h2 id="profile-loading-title">{t("profile.loadingTitle")}</h2>
          <p>{t("profile.loadingBody")}</p>
          <progress aria-label={t("profile.loadingProgress")} />
        </section>
      ) : null}

      {!loading && storageLocked ? (
        <StorageUnlockPanel
          status={{
            encrypted: true,
            unlocked: false,
            mode: system?.storage.mode ?? "auto_key",
            passphrase_configured: Boolean(
              system?.storage.passphrase_configured,
            ),
          }}
          busy={busy}
          error={unlockError}
          onUnlock={handleUnlock}
        />
      ) : null}

      {!loading && system && !storageLocked && !profile ? (
        <section className="work-card" aria-labelledby="profile-empty-title">
          <h2 id="profile-empty-title">{t("profile.emptyTitle")}</h2>
          <p className="lede">{t("profile.emptyBody")}</p>
          <div className="actions">
            <Link className="primary" href="/">
              {t("profile.startOnboarding")}
            </Link>
          </div>
        </section>
      ) : null}

      {!loading && system && !storageLocked && profile ? (
        <>
          <section className="panel" aria-labelledby="profile-core-heading">
            <h2 id="profile-core-heading">{t("profile.basicInfoHeading")}</h2>
            <p>{t("profile.basicInfoIntro")}</p>

            <form
              key={profile.updated_at ?? profile.id}
              onSubmit={saveProfile}
            >
              <div className="field-grid">
                <div className="field">
                  <label htmlFor="profile-page-name">
                    {t("profile.fieldName")}
                  </label>
                  <input
                    id="profile-page-name"
                    name="name"
                    required
                    defaultValue={profile.name}
                  />
                </div>
                <div className="field">
                  <label htmlFor="profile-page-email">
                    {t("profile.fieldEmail")}
                  </label>
                  <input
                    id="profile-page-email"
                    name="email"
                    type="email"
                    required
                    defaultValue={profile.email}
                  />
                </div>
                <div className="field">
                  <label htmlFor="profile-page-phone">
                    {t("profile.fieldPhone")}
                  </label>
                  <input
                    id="profile-page-phone"
                    name="phone"
                    defaultValue={profile.phone ?? ""}
                  />
                </div>
                <div className="field">
                  <label htmlFor="profile-page-location">
                    {t("profile.fieldLocation")}
                  </label>
                  <input
                    id="profile-page-location"
                    name="location"
                    defaultValue={profile.location ?? ""}
                  />
                </div>
              </div>

              <div className="field">
                <label htmlFor="profile-page-headline">
                  {t("profile.fieldHeadline")}
                </label>
                <input
                  id="profile-page-headline"
                  name="headline"
                  defaultValue={profile.headline ?? ""}
                />
              </div>

              <div className="field">
                <label htmlFor="profile-page-summary">
                  {t("profile.fieldSummary")}
                </label>
                <textarea
                  id="profile-page-summary"
                  name="summary"
                  rows={4}
                  defaultValue={profile.summary ?? ""}
                />
              </div>

              <section aria-labelledby="profile-experience-heading">
                <div className="experience-card-head">
                  <h3 id="profile-experience-heading">
                    {t("profile.experienceHeading")}
                  </h3>
                  <button
                    type="button"
                    onClick={addExperience}
                    disabled={busy}
                  >
                    {t("profile.experienceAdd")}
                  </button>
                </div>

                {workExperience.length === 0 ? (
                  <p className="empty">{t("profile.experienceEmpty")}</p>
                ) : (
                  <div className="item-list">
                    {workExperience.map((item, index) => (
                      <article
                        className="experience-card"
                        key={`profile-work-${index}`}
                      >
                        <div className="experience-card-head">
                          <strong>
                            {t("profile.experienceItemLabel", {
                              index: index + 1,
                            })}
                          </strong>
                          <button
                            type="button"
                            onClick={() => removeExperience(index)}
                            disabled={busy}
                          >
                            {t("profile.experienceRemove")}
                          </button>
                        </div>
                        <div className="field">
                          <label htmlFor={`profile-work-title-${index}`}>
                            {t("onboarding.workRole")}
                          </label>
                          <input
                            id={`profile-work-title-${index}`}
                            value={item.title}
                            onChange={(event) =>
                              updateExperience(index, {
                                title: event.target.value,
                              })
                            }
                          />
                        </div>
                        <div className="field">
                          <label htmlFor={`profile-work-employer-${index}`}>
                            {t("onboarding.workEmployer")}
                          </label>
                          <input
                            id={`profile-work-employer-${index}`}
                            value={item.employer}
                            onChange={(event) =>
                              updateExperience(index, {
                                employer: event.target.value,
                              })
                            }
                          />
                        </div>
                        <div className="field">
                          <label htmlFor={`profile-work-start-${index}`}>
                            {t("onboarding.workStart")}
                          </label>
                          <input
                            id={`profile-work-start-${index}`}
                            value={item.start_date ?? ""}
                            onChange={(event) =>
                              updateExperience(index, {
                                start_date: event.target.value || null,
                              })
                            }
                          />
                        </div>
                        <div className="field">
                          <label htmlFor={`profile-work-end-${index}`}>
                            {t("onboarding.workEnd")}
                          </label>
                          <input
                            id={`profile-work-end-${index}`}
                            value={item.end_date ?? ""}
                            onChange={(event) =>
                              updateExperience(index, {
                                end_date: event.target.value || null,
                              })
                            }
                          />
                        </div>
                        <div className="field experience-field-full">
                          <label htmlFor={`profile-work-location-${index}`}>
                            {t("onboarding.workLocation")}
                          </label>
                          <input
                            id={`profile-work-location-${index}`}
                            value={item.location ?? ""}
                            onChange={(event) =>
                              updateExperience(index, {
                                location: event.target.value || null,
                              })
                            }
                          />
                        </div>
                        <div className="field experience-field-full">
                          <label htmlFor={`profile-work-description-${index}`}>
                            {t("onboarding.workDescription")}
                          </label>
                          <textarea
                            id={`profile-work-description-${index}`}
                            rows={5}
                            value={item.description ?? ""}
                            onChange={(event) =>
                              updateExperience(index, {
                                description: event.target.value || null,
                              })
                            }
                          />
                        </div>
                      </article>
                    ))}
                  </div>
                )}
              </section>

              <div className="field">
                <label htmlFor="profile-page-tech-skills">
                  {t("profile.fieldTechnicalSkills")}
                </label>
                <textarea
                  id="profile-page-tech-skills"
                  name="technical_skills"
                  rows={6}
                  defaultValue={profile.technical_skills.join("\n")}
                />
              </div>

              <div className="field">
                <label htmlFor="profile-page-other-skills">
                  {t("profile.fieldNontechnicalSkills")}
                </label>
                <textarea
                  id="profile-page-other-skills"
                  name="nontechnical_skills"
                  rows={4}
                  defaultValue={profile.nontechnical_skills.join("\n")}
                />
              </div>

              <div className="field">
                <label htmlFor="profile-page-links">
                  {t("profile.fieldLinks")}
                </label>
                <textarea
                  id="profile-page-links"
                  name="professional_links"
                  rows={3}
                  defaultValue={profile.professional_links.join("\n")}
                />
              </div>

              <div className="actions">
                <button className="primary" type="submit" disabled={busy}>
                  {t("profile.saveProfile")}
                </button>
              </div>
            </form>
          </section>

          <section className="panel" aria-labelledby="profile-prefs-heading">
            <h2 id="profile-prefs-heading">
              {t("profile.preferencesHeading")}
            </h2>
            <p>{t("profile.preferencesIntro")}</p>

            <form
              key={
                preferences
                  ? JSON.stringify(preferences)
                  : "profile-page-prefs-loading"
              }
              onSubmit={savePreferences}
            >
              <div className="field">
                <label htmlFor="profile-page-roles">
                  {t("profile.prefRoles")}
                </label>
                <input
                  id="profile-page-roles"
                  name="desired_roles"
                  defaultValue={preferences?.desired_roles.join(", ") ?? ""}
                />
              </div>

              <div className="field-grid">
                <div className="field">
                  <label htmlFor="profile-page-countries">
                    {t("profile.prefCountries")}
                  </label>
                  <input
                    id="profile-page-countries"
                    name="countries"
                    defaultValue={preferences?.countries.join(", ") ?? ""}
                  />
                </div>
                <div className="field">
                  <label htmlFor="profile-page-cities">
                    {t("profile.prefCities")}
                  </label>
                  <input
                    id="profile-page-cities"
                    name="cities"
                    defaultValue={preferences?.cities.join(", ") ?? ""}
                  />
                </div>
                <div className="field">
                  <label htmlFor="profile-page-min-salary">
                    {t("profile.prefMinSalary")}
                  </label>
                  <input
                    id="profile-page-min-salary"
                    name="minimum_salary"
                    type="number"
                    min="0"
                    defaultValue={preferences?.minimum_salary ?? ""}
                  />
                </div>
                <div className="field">
                  <label htmlFor="profile-page-currency">
                    {t("profile.prefCurrency")}
                  </label>
                  <input
                    id="profile-page-currency"
                    name="currency"
                    maxLength={3}
                    placeholder="EUR"
                    defaultValue={preferences?.currency ?? ""}
                  />
                </div>
              </div>

              <fieldset>
                <legend>{t("profile.prefWorkplaceLegend")}</legend>
                <div className="checks">
                  <label>
                    <input
                      type="checkbox"
                      name="workplace_modes"
                      value="remote"
                      defaultChecked={
                        preferences?.workplace_modes.includes("remote") ?? false
                      }
                    />{" "}
                    {t("profile.modeRemote")}
                  </label>
                  <label>
                    <input
                      type="checkbox"
                      name="workplace_modes"
                      value="hybrid"
                      defaultChecked={
                        preferences?.workplace_modes.includes("hybrid") ?? false
                      }
                    />{" "}
                    {t("profile.modeHybrid")}
                  </label>
                  <label>
                    <input
                      type="checkbox"
                      name="workplace_modes"
                      value="onsite"
                      defaultChecked={
                        preferences?.workplace_modes.includes("onsite") ?? false
                      }
                    />{" "}
                    {t("profile.modeOnsite")}
                  </label>
                </div>
              </fieldset>

              <div className="field">
                <label htmlFor="profile-page-excluded">
                  {t("profile.prefExcludedEmployers")}
                </label>
                <input
                  id="profile-page-excluded"
                  name="excluded_employers"
                  defaultValue={
                    preferences?.excluded_employers.join(", ") ?? ""
                  }
                />
              </div>

              <div className="actions">
                <button className="primary" type="submit" disabled={busy}>
                  {t("profile.savePreferences")}
                </button>
                <button
                  type="button"
                  onClick={() => void refreshMatchesNow()}
                  disabled={busy}
                >
                  {t("profile.refreshMatches")}
                </button>
              </div>
            </form>
          </section>

          <section className="panel" aria-labelledby="profile-resumes-heading">
            <h2 id="profile-resumes-heading">{t("profile.resumesHeading")}</h2>

            <div className="item-list">
              <article className="item">
                <div>
                  <h3>{t("profile.experienceSummaryTitle")}</h3>
                  <p>
                    {t("profile.experienceSummaryCount", {
                      count: profile.work_experience.length,
                    })}
                  </p>
                </div>
              </article>

              <article className="item">
                <div>
                  <h3>{t("profile.resumesHeading")}</h3>
                  <p>
                    {t("profile.resumesCount", { count: resumes.length })}
                  </p>
                </div>
              </article>
            </div>

            {resumes.length === 0 ? (
              <p className="empty">{t("profile.resumesEmpty")}</p>
            ) : (
              <div className="item-list">
                {resumes.map((resume) => (
                  <article className="item resume-item" key={resume.id}>
                    <div>
                      <h3 className="path-code">{resume.file_name}</h3>
                      {resume.is_active ? (
                        <span className="badge confirmed">
                          {t("profile.resumeActiveBadge")}
                        </span>
                      ) : null}
                      {resume.extracted_text ? (
                        <details>
                          <summary>{t("profile.resumePreviewSummary")}</summary>
                          <pre>{resume.extracted_text}</pre>
                        </details>
                      ) : null}
                    </div>
                  </article>
                ))}
              </div>
            )}

            <form onSubmit={importAdditionalResume}>
              <div className="file-field">
                <label htmlFor="profile-page-resume-file">
                  {t("profile.resumeFileLabel")}
                </label>
                <input
                  id="profile-page-resume-file"
                  name="document"
                  type="file"
                  required
                  accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                />
              </div>
              <button type="submit" disabled={busy}>
                {t("profile.importResume")}
              </button>
            </form>
          </section>

          <section className="panel" aria-labelledby="profile-facts-heading">
            <h2 id="profile-facts-heading">{t("profile.factsHeading")}</h2>
            <p>{t("profile.factsIntro")}</p>
            <p className="privacy-note">{t("profile.factsConfirmedOnly")}</p>
            <p>{t("profile.factsCount", { count: facts.length })}</p>
            <div className="actions">
              <button type="button" onClick={() => void reextractFacts()} disabled={busy}>
                {t("profile.factsReextract")}
              </button>
            </div>
            <fieldset>
              <legend>{t("profile.factsFilterLegend")}</legend>
              <div className="checks">
                {(
                  [
                    ["all", "profile.factsFilterAll"],
                    ["pending", "profile.factsFilterPending"],
                    ["confirmed", "profile.factsFilterConfirmed"],
                    ["rejected", "profile.factsFilterRejected"],
                  ] as const
                ).map(([value, labelKey]) => (
                  <label key={value}>
                    <input
                      type="radio"
                      name="fact-filter"
                      value={value}
                      checked={factFilter === value}
                      onChange={() => setFactFilter(value)}
                    />{" "}
                    {t(labelKey)}
                  </label>
                ))}
              </div>
            </fieldset>
            {facts.length === 0 ? (
              <p className="empty">{t("profile.factsEmpty")}</p>
            ) : filterFacts(facts, factFilter).length === 0 ? (
              <p className="empty">{t("profile.factsEmptyFiltered")}</p>
            ) : (
              <div className="item-list">
                {filterFacts(facts, factFilter).map((fact) => (
                  <article className="fact" key={fact.id}>
                    <header>
                      <h3>
                        {t("profile.factsTypeLabel")}: {fact.fact_type}
                      </h3>
                      <span
                        className={
                          fact.review_state === "confirmed"
                            ? "badge confirmed"
                            : fact.review_state === "rejected"
                              ? "badge rejected"
                              : "badge"
                        }
                      >
                        {t(factStateLabelKey(fact.review_state))}
                      </span>
                    </header>
                    <p className="fact-value">
                      {t("profile.factsValueLabel")}: {formatFactValue(fact.value)}
                    </p>
                    {fact.source_excerpt ? (
                      <p className="meta">
                        {t("profile.factsExcerptLabel")}: {fact.source_excerpt}
                      </p>
                    ) : null}
                    {editingFactId === fact.id ? (
                      <div className="fact-edit">
                        {Object.keys(editDraft).map((key) => (
                          <div className="field" key={key}>
                            <label htmlFor={`fact-edit-${fact.id}-${key}`}>{key}</label>
                            <input
                              id={`fact-edit-${fact.id}-${key}`}
                              value={editDraft[key] ?? ""}
                              onChange={(event) =>
                                setEditDraft((current) => ({
                                  ...current,
                                  [key]: event.target.value,
                                }))
                              }
                            />
                          </div>
                        ))}
                        <div className="actions">
                          <button
                            className="primary"
                            type="button"
                            disabled={busy}
                            onClick={() => void saveFactEdit(fact)}
                          >
                            {t("profile.factsSaveEdit")}
                          </button>
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => setEditingFactId(null)}
                          >
                            {t("profile.factsCancelEdit")}
                          </button>
                        </div>
                      </div>
                    ) : (
                      <div className="actions">
                        <button
                          className="primary"
                          type="button"
                          disabled={busy || fact.review_state === "confirmed"}
                          onClick={() => void confirmFact(fact)}
                        >
                          {t("profile.factsConfirm")}
                        </button>
                        <button
                          type="button"
                          disabled={busy || fact.review_state === "rejected"}
                          onClick={() => void rejectFact(fact)}
                        >
                          {t("profile.factsReject")}
                        </button>
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => {
                            setEditingFactId(fact.id);
                            setEditDraft(valueDraftFromFact(fact.value));
                          }}
                        >
                          {t("profile.factsEdit")}
                        </button>
                        {fact.review_state !== "pending" ? (
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => void returnFactToPending(fact)}
                          >
                            {t("profile.factsReturnPending")}
                          </button>
                        ) : null}
                      </div>
                    )}
                  </article>
                ))}
              </div>
            )}
            <form onSubmit={addManualFact}>
              <h3>{t("profile.factsManualHeading")}</h3>
              <div className="field-grid">
                <div className="field">
                  <label htmlFor="profile-fact-type">{t("profile.factsManualType")}</label>
                  <input id="profile-fact-type" name="fact_type" required maxLength={100} />
                </div>
                <div className="field">
                  <label htmlFor="profile-fact-value">{t("profile.factsManualValue")}</label>
                  <input id="profile-fact-value" name="fact_value" required maxLength={2000} />
                </div>
              </div>
              <button type="submit" disabled={busy}>
                {t("profile.factsManualAdd")}
              </button>
            </form>
          </section>

          <section className="panel" aria-labelledby="profile-quests-heading">
            <h2 id="profile-quests-heading">{t("profile.questsHeading")}</h2>
            <p>{t("profile.questsIntro")}</p>
            <p>
              {t("profile.questsStreak", { count: questsToday?.streak_days ?? 0 })}
              {" · "}
              {t("profile.questsXp", { count: questsToday?.xp_total ?? 0 })}
            </p>
            {(questsToday?.quests ?? []).filter((quest) => quest.status === "pending").length ===
            0 ? (
              <p>{t("profile.questsEmpty")}</p>
            ) : (
              <ul>
                {(questsToday?.quests ?? [])
                  .filter((quest) => quest.status === "pending")
                  .map((quest) => (
                    <li className="fact" key={quest.id}>
                      <p>{t(questPromptKey(quest.quest_type))}</p>
                      {quest.quest_type === "checkbox_pref" ? (
                        <label>
                          {quest.payload.field_pattern}{" "}
                          <select
                            value={questPolicies[quest.id] ?? "ask_first"}
                            onChange={(event) =>
                              setQuestPolicies((current) => ({
                                ...current,
                                [quest.id]: event.target.value as CheckboxPolicy,
                              }))
                            }
                          >
                            {policyOptions(quest.payload.field_pattern ?? "")}
                          </select>
                        </label>
                      ) : (
                        <label>
                          {t("profile.questsAnswerLabel")}
                          <input
                            value={questAnswers[quest.id] ?? ""}
                            onChange={(event) =>
                              setQuestAnswers((current) => ({
                                ...current,
                                [quest.id]: event.target.value,
                              }))
                            }
                            maxLength={2000}
                          />
                        </label>
                      )}
                      <div className="actions">
                        <button
                          type="button"
                          onClick={() => void completeQuest(quest)}
                          disabled={busy}
                        >
                          {t("profile.questsComplete")}
                        </button>
                        <button
                          type="button"
                          onClick={() => void skipQuest(quest)}
                          disabled={busy}
                        >
                          {t("profile.questsSkip")}
                        </button>
                      </div>
                    </li>
                  ))}
              </ul>
            )}
            <h3>{t("profile.checkboxHeading")}</h3>
            <p>{t("profile.checkboxIntro")}</p>
            <p className="external-warning">{t("profile.checkboxSensitiveWarning")}</p>
            <ul className="item-list plain-list">
              {checkboxRules.map((rule) => {
                const policy = effectivePolicy(rule.field_pattern, rule.policy);
                return (
                  <li className="item" key={rule.id}>
                    <div>
                      <span className="actions">
                        <strong>{rule.field_pattern}</strong>
                        <span className="badge">{t(policyLabelKey(policy))}</span>
                        {isSensitivePattern(rule.field_pattern) ? (
                          <span className="badge">{t("profile.checkboxSensitiveBadge")}</span>
                        ) : null}
                      </span>
                      {policy === "auto_fill" && rule.default_value === null ? (
                        <p>{t("profile.checkboxAutoNeedsValue")}</p>
                      ) : null}
                      {policy === "never_auto" && rule.default_value !== null ? (
                        <p>{t("profile.checkboxNeverHint")}</p>
                      ) : null}
                    </div>
                    <div className="actions compact-controls">
                      <label>
                        {t("profile.checkboxSave")}
                        <select
                          aria-label={`${t("profile.checkboxSave")}: ${rule.field_pattern}`}
                          value={policy}
                          onChange={(event) =>
                            void putCheckboxRule(
                              rule.field_pattern,
                              event.target.value as CheckboxPolicy,
                              rule.default_value,
                              "profile.noticeCheckboxSaved",
                            )
                          }
                          disabled={busy}
                        >
                          {policyOptions(rule.field_pattern)}
                        </select>
                      </label>
                      <label>
                        {t("profile.checkboxDefaultLabel")}
                        <select
                          aria-label={`${t("profile.checkboxDefaultLabel")}: ${rule.field_pattern}`}
                          value={defaultValueToOption(rule.default_value)}
                          onChange={(event) => {
                            const next = optionToDefaultValue(event.target.value);
                            void putCheckboxRule(
                              rule.field_pattern,
                              policy,
                              next,
                              next === null
                                ? "profile.noticeCheckboxCleared"
                                : "profile.noticeCheckboxSaved",
                            );
                          }}
                          disabled={busy}
                        >
                          {defaultValueOptions}
                        </select>
                      </label>
                      {rule.default_value !== null ? (
                        <button
                          type="button"
                          disabled={busy}
                          aria-label={`${t("profile.checkboxDefaultClear")}: ${rule.field_pattern}`}
                          onClick={() =>
                            void putCheckboxRule(
                              rule.field_pattern,
                              policy,
                              null,
                              "profile.noticeCheckboxCleared",
                            )
                          }
                        >
                          {t("profile.checkboxDefaultClear")}
                        </button>
                      ) : null}
                    </div>
                  </li>
                );
              })}
            </ul>
            <form className="compact-form" onSubmit={addCheckboxRule}>
              <h4>{t("profile.checkboxAddHeading")}</h4>
              <div className="actions compact-controls">
                <label>
                  {t("profile.checkboxPatternLabel")}
                  <input
                    value={newRulePattern}
                    onChange={(event) => setNewRulePattern(event.target.value)}
                    aria-describedby="checkbox-pattern-hint"
                    required
                    maxLength={MAX_PATTERN_LENGTH}
                  />
                </label>
                <label>
                  {t("profile.checkboxSave")}
                  <select
                    value={effectivePolicy(newRulePattern, newRulePolicy)}
                    onChange={(event) => setNewRulePolicy(event.target.value as CheckboxPolicy)}
                  >
                    {policyOptions(newRulePattern)}
                  </select>
                </label>
                <label>
                  {t("profile.checkboxDefaultLabel")}
                  <select
                    value={defaultValueToOption(newRuleDefault)}
                    onChange={(event) => setNewRuleDefault(optionToDefaultValue(event.target.value))}
                  >
                    {defaultValueOptions}
                  </select>
                </label>
                <button type="submit" disabled={busy}>
                  {t("profile.checkboxAdd")}
                </button>
              </div>
              <p className="hint" id="checkbox-pattern-hint">
                {t("profile.checkboxPatternHint")}
              </p>
              {isSensitivePattern(newRulePattern) ? (
                <p className="external-warning">{t("profile.checkboxCustomSensitive")}</p>
              ) : null}
            </form>
            <div
              className={ruleFeedback.failed ? "error-banner" : "announcer"}
              role={ruleFeedback.failed ? "alert" : "status"}
            >
              {ruleFeedback.text}
            </div>
          </section>

          <section className="panel" aria-labelledby="profile-privacy-heading">
            <h2 id="profile-privacy-heading">{t("profile.privacyHeading")}</h2>
            <p>{t("profile.privacyIntro")}</p>
            <div className="privacy-actions">
              <div className="actions">
                <button
                  type="button"
                  onClick={() => void exportProfile()}
                  disabled={busy}
                >
                  {t("profile.exportData")}
                </button>
                <button
                  className="danger-subtle"
                  type="button"
                  onClick={() => void deleteProfile()}
                  disabled={busy}
                >
                  {t("profile.deleteProfile")}
                </button>
              </div>
            </div>
          </section>
        </>
      ) : null}
    </>
  );
}
