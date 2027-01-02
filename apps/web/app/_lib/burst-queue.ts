export type BurstSettingsInput = {
  min_match_score: number;
  daily_limit: number;
  excluded_companies: string[];
};

export type BurstSettings = BurstSettingsInput & {
  profile_id: string;
  updated_at: string | null;
};

export type BurstQueueItem = {
  job_id: string;
  match_id: string;
  title: string;
  company: string;
  location: string | null;
  score: number;
  eligibility_state: string;
  application_id: string | null;
  application_state: string | null;
};

export type BurstQueue = {
  profile_id: string;
  queue_date: string;
  min_match_score: number;
  daily_limit: number;
  submitted_today: number;
  remaining_today: number;
  limit_reached: boolean;
  submission_mode: "manual_only";
  items: BurstQueueItem[];
};

export function parseBoundedInt(value: string, min: number, max: number): number | null {
  if (!/^\d+$/.test(value.trim())) return null;
  const parsed = Number(value);
  return parsed >= min && parsed <= max ? parsed : null;
}

function cleanCompany(value: string): string {
  return value.trim().split(/\s+/).join(" ");
}

export function addCompany(companies: string[], value: string): string[] {
  const cleaned = cleanCompany(value);
  if (!cleaned) return companies;
  const key = cleaned.toLowerCase();
  return companies.some((item) => cleanCompany(item).toLowerCase() === key)
    ? companies
    : [...companies, cleaned];
}

export function removeCompany(companies: string[], value: string): string[] {
  return companies.filter((item) => item !== value);
}

export function formatMatchScore(score: number): string {
  // Truncate so a 74.9 never reads as 75.
  return String(Math.floor(score * 10 + 1e-9) / 10);
}
