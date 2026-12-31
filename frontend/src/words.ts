import type { Company, Route, State, Verdict } from "./api";

type Color = "success" | "warning" | "danger" | "default" | "accent";

export const VERDICTS: Record<Verdict, { label: string; action: string; color: Color }> = {
  strong_fit: { label: "Strong fit", action: "Worth contacting", color: "success" },
  partial_fit: { label: "Possible fit", action: "Worth a closer look", color: "warning" },
  not_fit: { label: "Not a fit", action: "Skip it for now", color: "danger" },
  insufficient_evidence: {
    label: "Not enough information", action: "Needs research by a person", color: "default" },
};
export const ROUTES: Record<Route, string> = {
  data_partner: "Could license its data to LH2",
  buyer: "Could buy data or evaluations from LH2",
  both: "Could license its data and buy from LH2",
  none: "No clear way to work together yet",
};
export const STATES: Record<Exclude<State, "done">, { label: string; color: Color }> = {
  in_progress: { label: "In progress", color: "accent" },
  queued: { label: "Up next", color: "default" },
  new: { label: "New", color: "accent" },
  waiting: { label: "Waiting for the next run", color: "default" },
  pending: { label: "Not finished yet", color: "warning" },
  needs_website: { label: "Needs a website", color: "warning" },
  failed: { label: "Failed", color: "danger" },
};
/** How a company stands now: its verdict, or why there is none yet. */
export const outcome = (c: Company) =>
  c.state === "done" && c.verdict ? VERDICTS[c.verdict] : STATES[c.state as Exclude<State, "done">];

export const STAGES = [
  { label: "Website", steps: ["finding_website", "reading_website"] },
  { label: "Jobs, news, GitHub", steps: ["checking_sources"] },
  { label: "AI scoring", steps: ["judging"] },
  { label: "Saving", steps: ["saving"] },
];
export const CRITERIA: Record<string, string> = {
  private_data: "Has private data", vertical_match: "Matches LH2's areas",
  depth: "Scale and history", licensability: "Could license it", timing: "Reason to reach out now",
  builds_ai: "Builds its own AI", vertical_need: "AI in LH2's areas",
  ai_scale: "Size of the AI effort", buys_outside: "Buys data or experts",
};
export const SIDES: Record<string, string> = { data_partner: "As a data partner", buyer: "As a buyer" };
export const SIGNALS: Record<string, string> = {
  website: "Website", jobs: "Job boards", news: "News", github: "GitHub",
};
export const SIGNAL_STATUS: Record<string, string> = {
  ok: "Read", empty: "Nothing found", blocked: "Blocked by the site", error: "Unavailable",
};
export const CONFIDENCE_PARTS: Record<string, string> = {
  coverage: "Questions with proof", sources: "Sources that worked",
  quotes: "Quotes that were real", margin: "Distance from the next verdict",
};
export const percent = (n: number | null) => (n === null ? "–" : `${Math.round(n * 100)}%`);
export const needsAttention = (c: Company) => ["needs_website", "failed", "pending"].includes(c.state);

export function ago(time: string | null) {
  if (!time) return "";
  const minutes = Math.floor((Date.now() - new Date(time).getTime()) / 60000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  return minutes < 1440 ? `${Math.floor(minutes / 60)} h ago` : `${Math.floor(minutes / 1440)} d ago`;
}
