import { Card, Chip, ProgressBar, Spinner } from "@heroui/react";
import { CircleCheck, CircleMinus, Globe, Lock } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { isActive, screenshotSrc, type Activity, type Status } from "./api";
import { Clock } from "./Clock";
import { STAGES } from "./words";

/** What has really happened before the worker reports its first step. */
const BEFORE: Activity[] = [
  { topic: "rows", text: "Found the waiting companies in the Sheet", status: "ok" },
  { topic: "worker", text: "Starting a fresh worker for this run", status: "now" },
];

const spring = { type: "spring", stiffness: 380, damping: 34 } as const;

export function LiveCard({ status }: { status: Status }) {
  const { run, companies, live } = status;
  if (!run || !isActive(run)) return null;
  const company = companies.find((c) => c.key === live?.key);
  // A row added during the run is "new" until the worker notices it, and it joins this run.
  const next = companies.filter((c) => c.state === "queued" || c.state === "new");
  const finished = Object.values(run.summary).reduce((a, b) => a + b, 0);
  const total = finished + next.length + (company ? 1 : 0);
  const isStarting = !company && run.status === "queued";
  const stage = STAGES.findIndex((s) => s.steps.includes(company?.step ?? ""));

  return (
    <Card className="gap-6 p-6 sm:p-8" aria-label="Live progress">
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0">
          <p className="flex items-center gap-2.5 text-sm font-medium text-muted">
            <span className="live-dot" /> Live
            {total > 0 && <span>· Company {Math.min(finished + 1, total)} of {total}</span>}
          </p>
          <h2 className="mt-1.5 text-2xl font-semibold wrap-anywhere sm:text-3xl" role="status">
            {company ? `Researching ${company.name}`
              : isStarting ? "Starting the worker" : "Checking the Sheet"}
          </h2>
          <p className="mt-1 text-sm text-muted">
            {isStarting ? "This takes about a minute, then the research begins."
              : "A company usually takes 1–2 minutes."} You can leave this page; the work continues.
          </p>
        </div>
        {(company || isStarting) && (
          <p className="text-2xl font-light text-muted sm:text-3xl">
            <Clock key={company?.key ?? run.id} seconds={company ? company.elapsed_seconds ?? 0
              : Math.max(0, Math.round((Date.now() - Date.parse(run.started_at)) / 1000))} />
          </p>
        )}
      </div>

      <div className="grid grid-cols-4 gap-2 sm:gap-3">
        {STAGES.map((s, i) => (
          <ProgressBar key={s.label} size="sm" aria-label={s.label}
            value={i < stage ? 100 : 0} isIndeterminate={i === stage} className="content-end">
            <ProgressBar.Track><ProgressBar.Fill /></ProgressBar.Track>
            <span className={`col-span-full text-xs sm:text-sm ${
              i === stage ? "font-medium" : "text-muted"}`}>{s.label}</span>
          </ProgressBar>
        ))}
      </div>

      <div className="grid gap-6 md:grid-cols-2">
        <Browser status={status} reading={stage === 0} isPast={stage > 0} />
        <Feed key={live?.key} lines={live?.activity ?? (isStarting ? BEFORE : [])} />
      </div>

      {next.length > 0 && (
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <span className="text-muted">Up next</span>
          {next.slice(0, 6).map((c) => <Chip key={c.key} className="max-w-48">
            <span className="truncate">{c.name}</span></Chip>)}
          {next.length > 6 && <span className="text-muted">and {next.length - 6} more</span>}
        </div>
      )}
    </Card>
  );
}

/** The page our own browser has open, as a real picture. */
function Browser({ status, reading, isPast }: { status: Status; reading: boolean; isPast: boolean }) {
  const { live } = status;
  const shot = live?.screenshot;
  const address = shot ? shot.url.replace(/^https?:\/\/(www\.)?/, "").replace(/\/$/, "") : "";
  return (
    <figure className="overflow-hidden rounded-2xl border border-border bg-surface-secondary">
      <figcaption className="flex items-center gap-2 border-b border-border px-4 py-2 text-xs text-muted">
        <Lock className="size-3 shrink-0" aria-hidden />
        <span className="truncate">{address || (isPast ? "No picture of this website" : "Opening the browser…")}</span>
      </figcaption>
      <div className="relative aspect-video overflow-hidden">
        <AnimatePresence initial={false}>
          {shot && live ? (
            <motion.img key={shot.version} src={screenshotSrc(live.key, shot)}
              alt={`The page our browser has open: ${address}`}
              className="absolute inset-0 size-full object-cover object-top"
              initial={{ opacity: 0, scale: 1.02 }} animate={{ opacity: 1, scale: 1 }}
              exit={{ opacity: 0 }} transition={{ duration: 0.5 }} />
          ) : (
            <motion.div key="empty" className="absolute inset-0 grid place-items-center"
              exit={{ opacity: 0 }}>
              <div className="space-y-3 px-8 text-center text-sm text-muted">
                <Globe className="mx-auto size-10 opacity-40" strokeWidth={1.25} aria-hidden />
                {isPast && <p>The website could not be read, so the other sources count more. We never work around a block.</p>}
              </div>
            </motion.div>
          )}
        </AnimatePresence>
        {reading && shot && <div className="scan" />}
      </div>
    </figure>
  );
}

function Feed({ lines }: { lines: Activity[] }) {
  return (
    <ul className="flex min-h-28 flex-col md:min-h-56 justify-start gap-3 overflow-hidden" aria-label="What the app has done">
      <AnimatePresence initial={false} mode="popLayout">
        {lines.slice(-8).map((line, i) => (
          <motion.li key={line.topic} layout transition={{ ...spring, delay: i * 0.03 }}
            initial={{ opacity: 0, y: 14 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -10 }}
            className="flex items-start gap-3 text-[15px] leading-snug">
            <span className="mt-0.5 grid size-5 shrink-0 place-items-center">
              {line.status === "now" ? <Spinner size="sm" />
                : line.status === "ok" ? <CircleCheck className="size-5 text-success" aria-label="Done" />
                  : <CircleMinus className="size-5 text-muted" aria-label="Not available" />}
            </span>
            <span className={`wrap-anywhere ${line.status === "miss" ? "text-muted" : ""}`}>{line.text}</span>
          </motion.li>
        ))}
      </AnimatePresence>
    </ul>
  );
}
