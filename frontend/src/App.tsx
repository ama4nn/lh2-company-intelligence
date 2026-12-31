import { Alert, Button, Card, Spinner, Toast, toast } from "@heroui/react";
import { BrainCircuit, Globe, Quote, Table2 } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useEffect, useRef, useState } from "react";
import { AddCompany } from "./AddCompany";
import { isActive, type Company, type State, type Status } from "./api";
import { DetailDrawer } from "./DetailDrawer";
import { FinishCard } from "./FinishCard";
import { Intro, useIntro } from "./Intro";
import { LiveCard } from "./LiveCard";
import { Results } from "./Results";
import { useStatus } from "./useStatus";
import { ago, needsAttention, outcome, VERDICTS } from "./words";

const ENDED: State[] = ["done", "needs_website", "failed", "pending"];
const spring = { type: "spring", stiffness: 260, damping: 30 } as const;
const appear = {
  initial: { opacity: 0, y: 24, scale: 0.98 }, animate: { opacity: 1, y: 0, scale: 1 },
  exit: { opacity: 0, scale: 0.98 }, transition: spring,
};

export function App() {
  const { status, offline, paused, message, starting, startRun, addCompany } = useStatus();
  const [open, setOpen] = useState<{ key: string; name: string } | null>(null);
  const [introOpen, setIntroOpen] = useIntro();
  const companies = status?.companies;
  const active = isActive(status?.run);
  // A row with only a name gets its domain as key once the website is found.
  const shown = open ? companies?.find((c) => c.key === open.key)
    ?? (open.key.startsWith("name:") ? companies?.find((c) => c.name === open.name) : undefined) : undefined;
  const [watched, clearWatched] = useFinished(status, setOpen);
  const finished = companies?.filter((c) => watched.has(c.key) && ENDED.includes(c.state)) ?? [];

  return (
    <>
      <Toast.Provider placement="bottom end" />
      <header className="sticky top-0 z-20 border-b border-separator bg-background/75 backdrop-blur-xl">
        <div className="mx-auto flex h-14 max-w-5xl items-center justify-between gap-4 px-5">
          <span className="font-semibold tracking-tight">LH2<span className="max-sm:sr-only"> Company Intelligence</span></span>
          <div className="flex items-center gap-2">
          <Button size="sm" variant="ghost" onPress={() => setIntroOpen(true)}>Architecture</Button>
          <Button size="sm" variant="secondary" onPress={startRun} isDisabled={!status || active || starting}>
            {active || starting ? <Spinner size="sm" color="current" /> : null}
            {active ? "Running" : starting ? "Starting" : "Run now"}
          </Button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-5xl space-y-6 px-5 pb-20">
        {/* Makes room for the live card, so that it is the first thing people see. */}
        <motion.section layout="position" transition={spring}
          className={active ? "pt-8 text-center" : "pt-14 pb-4 text-center sm:pt-20"}>
          <h1 className={`font-semibold ${active ? "text-2xl sm:text-3xl" : "text-4xl sm:text-5xl"}`}>
            Identify data partners and buyers for LH2</h1>
          {!active && <p className="mx-auto mt-4 max-w-2xl text-lg text-muted sm:text-xl">
            Add a company. The app reads its website, jobs and news, then gives you a verdict with proof.
          </p>}
        </motion.section>

        <AnimatePresence mode="popLayout" initial={false}>
          {status && active ? (
            <motion.div key="live" {...appear}><LiveCard status={status} /></motion.div>
          ) : finished.length > 0 ? (
            <motion.div key="finished" {...appear}>
              <FinishCard companies={finished} onOpen={setOpen} onClose={clearWatched} />
            </motion.div>
          ) : null}
        </AnimatePresence>

        <AddCompany left={status?.additions_left} onAdd={addCompany} onKnown={(key) => {
          const c = companies?.find((x) => x.key === key);
          if (c) setOpen(c);
        }} />

        {status?.sheet_problem && <Notice status="danger" title="The Google Sheet needs attention"
          text={`${status.sheet_problem}. Until this is fixed, the list may be out of date.`} />}
        {offline && <Notice status="warning" title="No connection to the app"
          text="Trying again by itself. A run that is going is not affected." />}

        <section className="space-y-4 pt-6">
          <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-1">
            <h2 className="text-2xl font-semibold sm:text-3xl">Results</h2>
            <p role="status" className="text-sm text-muted">
              {paused ? "Live updates are paused. Click anywhere to resume." : message || (status ? summary(status) : "Loading…")}
            </p>
          </div>
          {companies && companies.length > 0 && <Stats companies={companies} />}
          <Results companies={companies} onOpen={setOpen} />
        </section>

        <HowItWorks links={status?.links} />
      </main>
      <Intro isOpen={introOpen} onOpenChange={setIntroOpen} links={status?.links} />
      <DetailDrawer name={open?.name ?? null} company={shown} onClose={() => setOpen(null)} />
    </>
  );
}

/** Notices companies that finish while someone is watching. Returns those of the latest run. */
function useFinished(status: Status | null, open: (c: Company) => void) {
  const before = useRef<Map<string, State> | null>(null);
  const run = useRef(0);
  const [finished, setFinished] = useState<Set<string>>(new Set());
  useEffect(() => {
    if (!status) return;
    const active = isActive(status.run);
    const isNewRun = active && status.run!.id !== run.current;
    if (isNewRun) run.current = status.run!.id;
    const now = status.companies.filter((c) => ENDED.includes(c.state)
      // A quick one can go from "new" to its end between two updates.
      && ["in_progress", "queued", "new"].includes(before.current?.get(c.key) ?? ""));
    if (now.length || isNewRun) {
      setFinished((old) => new Set([...(isNewRun ? [] : old), ...now.map((c) => c.key)]));
    }
    // Only while the run goes on: after that, the finish card says it.
    if (active) {
      for (const c of now) {
        const tell = c.state === "done" ? toast.success : toast.warning;
        tell(`${c.name}: ${outcome(c).label}`, {
          description: c.verdict && c.state === "done" ? VERDICTS[c.verdict].action : c.note,
          actionProps: { children: "Open", onPress: () => open(c) },
        });
      }
    }
    before.current = new Map(status.companies.map((c) => [c.key, c.state]));
  }, [status]);
  return [finished, () => setFinished(new Set())] as const;
}

function summary({ run, companies }: Status) {
  if (isActive(run)) return "Results appear here as each company finishes.";
  const fresh = companies.filter((c) => c.state === "new").length;
  if (run?.status === "failed") return `The last run stopped early, ${ago(run.finished_at)}: ${run.error}. Nothing saved is lost. Press Run now to continue.`;
  if (fresh) return `${fresh} new ${fresh === 1 ? "company" : "companies"} in the Sheet. Press Run now to start.`;
  return run ? `Last run ${ago(run.finished_at)}` : "";
}

function Stats({ companies }: { companies: Company[] }) {
  const items = [
    ["Researched", companies.filter((c) => c.verdict).length],
    ["Strong fits", companies.filter((c) => c.state === "done" && c.verdict === "strong_fit").length],
    ["Need attention", companies.filter(needsAttention).length],
  ] as const;
  return (
    <div className="grid grid-cols-3 gap-3 sm:gap-4">
      {items.map(([label, value]) => (
        <Card key={label} className="gap-0 p-4 sm:p-6">
          <motion.span key={value} initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }}
            className="text-3xl font-semibold tabular-nums sm:text-4xl">{value}</motion.span>
          <span className="text-sm text-muted">{label}</span>
        </Card>
      ))}
    </div>
  );
}

const Notice = ({ status, title, text }: { status: "danger" | "warning"; title: string; text: string }) => (
  <Alert status={status} role="alert"><Alert.Indicator /><Alert.Content>
    <Alert.Title>{title}</Alert.Title><Alert.Description>{text}</Alert.Description></Alert.Content></Alert>
);

function HowItWorks({ links }: { links: Status["links"] | undefined }) {
  const steps = [
    [Globe, "Reads public pages", "A real browser opens the company's website. Job boards and news are checked too, and GitHub if the website links to it."],
    [BrainCircuit, "Scores the evidence", "An AI model rates ten questions about the company, and must quote its proof."],
    [Quote, "Checks every quote", "Code looks up each quote word for word. No real quote, no points."],
    [Table2, "Writes it back", "The verdict, reasons and next question go to the Google Sheet."],
  ] as const;
  const safe = [["Google Sheet", links?.sheet], ["Source code", links?.code], ["API", "/docs"]]
    .filter(([, url]) => url && /^(https:\/\/|\/)/.test(url));
  return (
    <section className="space-y-4 pt-14">
      <h2 className="text-2xl font-semibold sm:text-3xl">How it works</h2>
      <ol className="grid gap-3 sm:grid-cols-2 sm:gap-4 lg:grid-cols-4">
        {steps.map(([Icon, title, text]) => (
          <li key={title}><Card className="h-full gap-2 p-6">
            <Icon className="size-7 text-accent" strokeWidth={1.5} aria-hidden />
            <h3 className="mt-2 font-semibold">{title}</h3>
            <p className="text-sm leading-relaxed text-muted">{text}</p></Card></li>
        ))}
      </ol>
      <p className="flex flex-wrap gap-6 pt-2 text-sm">
        {safe.map(([label, url]) => <a key={label} href={url} className="text-accent hover:underline"
          target={url!.startsWith("/") ? undefined : "_blank"} rel="noopener noreferrer">{label}</a>)}
      </p>
    </section>
  );
}
