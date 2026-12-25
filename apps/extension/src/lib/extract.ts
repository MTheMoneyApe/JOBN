import { toPlainText } from "./sanitize.ts";

export interface JsonLdJob {
  title?: string;
  company?: string;
  location?: string;
  description?: string;
  url?: string;
}

export interface PageSnapshot {
  url: string;
  documentTitle: string;
  hostname: string;
  h1: string[];
  ogTitle?: string;
  ogSiteName?: string;
  metaDescription?: string;
  jsonLd: unknown[];
  mainText: string;
}

export interface ExtractedJob {
  title: string;
  company: string;
  location: string;
  url: string;
  description: string;
  sourceHint: string;
}

function asRecord(value: unknown): Record<string, unknown> | null {
  return value !== null && typeof value === "object" ? (value as Record<string, unknown>) : null;
}

function readString(value: unknown): string {
  if (typeof value === "string") {
    return toPlainText(value, 500);
  }
  const record = asRecord(value);
  if (record && typeof record.name === "string") {
    return toPlainText(record.name, 500);
  }
  return "";
}

function flattenJsonLd(nodes: unknown[]): Record<string, unknown>[] {
  const out: Record<string, unknown>[] = [];
  for (const node of nodes) {
    if (Array.isArray(node)) {
      out.push(...flattenJsonLd(node));
      continue;
    }
    const record = asRecord(node);
    if (!record) {
      continue;
    }
    out.push(record);
    if (Array.isArray(record["@graph"])) {
      out.push(...flattenJsonLd(record["@graph"]));
    }
  }
  return out;
}

export function readJsonLdJob(nodes: unknown[]): JsonLdJob {
  for (const record of flattenJsonLd(nodes)) {
    const typeValue = record["@type"];
    const types = Array.isArray(typeValue) ? typeValue : [typeValue];
    if (!types.some((item) => String(item).toLowerCase() === "jobposting")) {
      continue;
    }
    const location = record.jobLocation;
    let locationText = "";
    if (Array.isArray(location) && location[0]) {
      locationText = readString(asRecord(location[0])?.address ?? location[0]);
    } else if (location) {
      const address = asRecord(location)?.address ?? location;
      const addressRecord = asRecord(address);
      locationText = addressRecord
        ? toPlainText(
            [addressRecord.addressLocality, addressRecord.addressRegion, addressRecord.addressCountry]
              .filter((part) => typeof part === "string")
              .join(", "),
            200,
          )
        : readString(address);
    }
    return {
      title: readString(record.title),
      company: readString(record.hiringOrganization),
      location: locationText,
      description: toPlainText(
        typeof record.description === "string" ? record.description : "",
        50_000,
      ),
      url: typeof record.url === "string" ? record.url : "",
    };
  }
  return {};
}

function hostHint(hostname: string): string {
  const host = hostname.toLowerCase();
  if (host.includes("linkedin.")) return "linkedin";
  if (host.includes("indeed.")) return "indeed";
  if (host.includes("wellfound.") || host.includes("angel.co")) return "wellfound";
  if (host.includes("greenhouse.")) return "greenhouse";
  if (host.includes("lever.co")) return "lever";
  if (host.includes("ashbyhq.")) return "ashby";
  return "generic";
}

function companyFromTitle(title: string): string {
  const separators = [" | ", " - ", " — ", " · "];
  for (const separator of separators) {
    if (title.includes(separator)) {
      const parts = title.split(separator).map((part) => part.trim()).filter(Boolean);
      if (parts.length >= 2) {
        return parts[parts.length - 1] ?? "";
      }
    }
  }
  return "";
}

export function extractJobFromSnapshot(snapshot: PageSnapshot): ExtractedJob {
  const jsonLd = readJsonLdJob(snapshot.jsonLd);
  const title =
    jsonLd.title ||
    toPlainText(snapshot.h1[0] ?? "", 300) ||
    toPlainText(snapshot.ogTitle ?? "", 300) ||
    toPlainText(snapshot.documentTitle, 300);
  const company =
    jsonLd.company ||
    toPlainText(snapshot.ogSiteName ?? "", 200) ||
    companyFromTitle(snapshot.documentTitle) ||
    snapshot.hostname.replace(/^www\./, "");
  const location = jsonLd.location || "";
  const description =
    jsonLd.description ||
    toPlainText(snapshot.mainText, 50_000) ||
    toPlainText(snapshot.metaDescription ?? "", 5_000);
  return {
    title,
    company,
    location,
    url: snapshot.url,
    description,
    sourceHint: hostHint(snapshot.hostname),
  };
}
