export type Verdict = "strong_fit" | "partial_fit" | "not_fit" | "insufficient_evidence";
export type Route = "data_partner" | "buyer" | "both" | "none";
export type State =
  | "in_progress" | "queued" | "new" | "needs_website" | "failed" | "pending" | "waiting" | "done";

export interface Company {
  key: string; name: string; state: State; note: string; step: string | null;
  elapsed_seconds: number | null; verdict: Verdict | null; route: Route | null;
  score: number | null; confidence: number | null; updated_at: string | null;
  sheet_verdict: string | null;
}
export interface Run {
  id: number; status: "queued" | "running" | "completed" | "failed";
  started_at: string; finished_at: string | null; error: string | null;
  summary: Record<string, number>;
}
export interface Screenshot { url: string; version: number }
export interface Activity { topic: string; text: string; status: "now" | "ok" | "miss" }
export interface Status {
  run: Run | null; companies: Company[]; sheet_problem: string | null;
  live: { key: string; activity: Activity[]; screenshot: Screenshot | null } | null;
  additions_left: number; links: { sheet: string; code: string };
}
export interface Criterion {
  name: string; score: number; reason: string; meaning: string;
  citations: { quote: string; url: string }[];
}
export interface Detail {
  name: string; domain: string; website_source: string | null; verdict: Verdict; route: Route;
  score: number; confidence: number | null; cap_reason: string | null; reasoning: string;
  follow_up_question: string; best_side: string | null; screenshot: Screenshot | null;
  confidence_details: { label: string; parts: Record<string, number>; limits: string[] } | null;
  sides: Record<string, { level: string; total: number; criteria: Criterion[] }>;
  signals: { kind: string; status: string; error: string | null; snippets: number }[];
}

export class ApiError extends Error {
  retryAfter = 0;
}

export async function api<T>(path: string, body?: unknown, method = body ? "POST" : "GET"): Promise<T> {
  const response = await fetch(path, {
    method,
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  const reply = await response.json().catch(() => ({})); // a proxy may answer with a web page
  if (!response.ok) {
    const text = typeof reply.detail === "string"
      ? reply.detail : "The app did not answer properly. Please try again";
    const error = new ApiError(text);
    error.retryAfter = Number(response.headers.get("Retry-After")) || 0;
    throw error;
  }
  return reply as T;
}

export const isActive = (run: Run | null | undefined) =>
  run?.status === "queued" || run?.status === "running";
export const screenshotSrc = (key: string, shot: Screenshot) =>
  `/screenshots/${encodeURIComponent(key)}?v=${shot.version}`;
